"""
The Central agent: what the news says, what your Discord room says, and where
the two part.

Every pass it collects headlines from each connected source, works out which
tickers they are about and how they lean, does the same for the room, compares
both sides and writes a short read. It only ever counts real text. Thin evidence
gives a small score, and below a minimum the two sides are not compared.
"""
import hashlib
import json
import math
import re
import threading
import time
from collections import Counter, defaultdict

from engine import config
from engine.trading import clock, lexicon, store
from engine.trading import finnhub_client as finnhub
from engine.trading import news_aggregator as news
from engine.trading import webull_client as webull

HOUR = 3600
FIRST_PASS_AFTER, FULL_PASS_AFTER, ASK_AGAIN_AFTER = 2, 5, 30       # seconds
SOURCE_DEADLINE = 75                               # seconds one pass waits for its sources

POOL_HOURS, POOL_SIZE, SHOWN = 48, 600, 60
NEWS_HOURS, ROOM_HOURS = 24, 24
NEWS_HALF_LIFE, ROOM_HALF_LIFE = 6 * HOUR, 4 * HOUR
HISTORY_DAYS, HISTORY_HOURS, HISTORY_POINTS = 14, 72, 150
MAX_TICKERS = 40

LEAN = 0.1                 # a headline closer to zero than this is flat
FLAT_WEIGHT = 0.35         # flat headlines dilute the score, but less than they would fill it
TICKER_SHARE, AUTHOR_SHARE = 0.20, 0.25            # the most one ticker or one person can decide
MARKET_PRIOR, TICKER_PRIOR = 4, 2                  # imaginary neutral voices that hold thin evidence down
APART, SIGN = 0.25, 0.08

K_POOL, K_STATE = "central:headlines", "central:state"

_lock = threading.Lock()
_wake = threading.Event()
_thread: threading.Thread | None = None
_turn: dict = {"n": 0}
_clock = {"running": False, "asked_at": 0.0, "next_at": None}
_state: dict = {
    "generated_at": None, "running": False, "next_at": None, "interval_min": config.CENTRAL_INTERVAL_MIN,
    "status": "starting", "message": "The first pass is running. Headlines appear here when it finishes.",
    "sources": [], "news": {"score": None, "n": 0, "label": "No data", "bull": 0, "bear": 0, "flat": 0},
    "room": {"connected": False, "score": None, "n": 0, "authors": 0, "label": "No data", "bull": 0, "bear": 0,
             "messages": 0, "window_hours": ROOM_HOURS, "message": ""},
    "compare": {"state": "not_enough", "gap": None, "text": ""}, "fear_greed": None,
    "tickers": [], "headlines": [], "history": [], "read": None,
}


# ── Sources ───────────────────────────────────────────────────────────────────

class _Off(Exception):
    """A source that is not connected. The text says what would connect it."""


def _watched() -> list[str]:
    from engine.trading import watchlist
    return watchlist.active_symbols()


def _slice(n: int, talked: list[str]) -> list[str]:
    """
    The next few symbols to ask about. What the room talks about goes first, since
    only those can be compared. The rest of the watchlist takes turns.
    """
    first = talked[: n // 2]
    rest = [s for s in dict.fromkeys(["SPY", "QQQ", *_watched()]) if s not in first]
    size = min(n - len(first), len(rest))
    start = _turn["n"] * size % max(1, len(rest))
    return first + (rest + rest)[start:start + size]


def _tag(symbol: str, title: str, summary: str) -> list[str]:
    """
    A provider files broad stories under many companies. Keep its symbol unless we
    know the company's name and the story does not mention it.
    """
    return [symbol] if symbol not in lexicon.NAMED or symbol in lexicon.tickers_in(f"{title}. {summary}", [symbol]) else []


def _webull(talked: list[str]) -> list[dict]:
    if not webull.is_configured():
        raise _Off("Add your Webull key to read its news.")
    began, out = time.time(), []
    for symbol in _slice(12, talked):
        rows = webull.get_stock_news(symbol)
        trouble = "" if rows else webull.failed_since(began)
        if trouble:
            if out:
                break
            raise news.SourceError(trouble)
        out += [{**x, "source": news.source_name(x["source"], "Webull")} for x in rows]
    return out


def _finnhub_rows(rows, symbol: str = "") -> list[dict]:
    return [{
        "headline": x.get("headline") or "", "summary": (x.get("summary") or "")[:280], "url": x.get("url") or "",
        "source": news.source_name(x.get("source")), "ts": x.get("datetime") or 0,
        "tickers": _tag(symbol, x.get("headline") or "", x.get("summary") or "") if symbol else [],
    } for x in rows]


def _finnhub(talked: list[str]) -> list[dict]:
    if not finnhub.is_configured():
        raise _Off("Add a free Finnhub key for market and company news.")
    rows = finnhub.get_market_news("general")
    out = _finnhub_rows(rows or [])
    answered = rows is not None
    for symbol in _slice(8, talked):
        rows = finnhub.get_company_news(symbol, days=2)
        answered = answered or rows is not None
        out += _finnhub_rows((rows or [])[:20], symbol)
    if not answered:
        raise news.SourceError("Finnhub did not answer. Check the key and the internet connection.")
    return out


def _yahoo(talked: list[str]) -> list[dict]:
    return news.fetch_rss("Yahoo Finance", config.YAHOO_SYMBOL_FEED + ",".join(_slice(16, talked)).replace(".", "-"))


def _x(_talked) -> list[dict]:
    if not news.x_configured():
        raise _Off("Optional. Add an X token to read the accounts in the list.")
    # Most posts are not about markets. Keep the ones that name a ticker or a direction.
    return [p for p in news.fetch_x() if lexicon.tickers_in(p["headline"], ()) or lexicon.headline_score(p["headline"])[1]]


def _sources(quick: bool = False) -> list[tuple]:
    """[(id, name, fetch)]. The quick set needs one request each, so a first start has something to show in seconds."""
    feeds = [("rss:" + re.sub(r"\W+", "-", name.lower()), name, lambda _t, a=(name, url): news.fetch_rss(*a))
             for name, url in config.RSS_FEEDS]
    feeds.append(("yahoo", "Yahoo Finance", _yahoo))
    return feeds if quick else [("webull", "Webull", _webull), ("finnhub", "Finnhub", _finnhub), *feeds, ("x", "X", _x)]


def _collect(talked: list[str], quick: bool = False) -> tuple[list[dict], list[dict]]:
    """Ask every source at once. One that fails or hangs is reported and never stops the others."""
    jobs = _sources(quick)
    results: dict = {}

    def ask(sid, fn):
        try:
            rows = fn(talked)
            results[sid] = ("ok" if rows else "empty", "", rows)
        except _Off as e:
            results[sid] = ("off", str(e), [])
        except news.SourceError as e:
            results[sid] = ("error", str(e), [])
        except Exception as e:
            print(f"[central] {sid}: {type(e).__name__}: {e}")
            results[sid] = ("error", "This source sent something unexpected.", [])

    threads = [threading.Thread(target=ask, args=(sid, fn), daemon=True) for sid, _, fn in jobs]
    for t in threads:
        t.start()
    deadline = time.monotonic() + SOURCE_DEADLINE
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))
    rows, report = [], []
    for sid, name, _ in jobs:
        state, message, found = results.get(sid, ("error", f"{name} took too long to answer.", []))
        rows += found
        report.append({"id": sid, "name": name, "state": state, "count": len(found), "message": message})
    return rows, report


# ── The pool of headlines ─────────────────────────────────────────────────────

_STOP = frozenset("a an the of to in on for and as at by with from after amid is are its it be will this that".split())


def _words(title: str) -> frozenset:
    title = re.sub(r"\s+[|\-\u2013\u2014]\s+[A-Z][\w .&']{2,30}$", "", title)       # "... - Reuters"
    return frozenset(w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in _STOP)


def _same_story(a: frozenset, b: frozenset) -> bool:
    """Two outlets, one story. Different figures make it an update, not a repeat."""
    if a == b:
        return True
    figures = lambda words: {w for w in words if w[0].isdigit()}
    return min(len(a), len(b)) >= 5 and figures(a) == figures(b) and len(a & b) / len(a | b) >= 0.7


def _merge(pool: list[dict], rows: list[dict], known, now: float) -> list[dict]:
    """Add new headlines to the pool: no repeats, nothing undated, nothing dated in the future."""
    oldest = now - POOL_HOURS * HOUR
    pool = [h for h in pool if h["ts"] >= oldest]
    words = {h["id"]: _words(h["headline"]) for h in pool}
    for x in rows:
        title, ts = " ".join((x.get("headline") or "").split()), float(x.get("ts") or 0)
        mine = _words(title)
        if not mine or not oldest <= ts <= now + 300:
            continue
        tagged = [str(t).upper() for t in x.get("tickers") or []]
        have = next((h for h in pool if _same_story(mine, words[h["id"]])), None)
        if have:
            have["tickers"] = list(dict.fromkeys([*have["tickers"], *tagged]))
            if x.get("tone") and not have.get("tone"):
                have.update(tone=x["tone"], **_scored(have["headline"], have["summary"], x["tone"]))
            continue
        summary = " ".join((x.get("summary") or "").split())[:280]
        found = lexicon.tickers_in(f"{title}. {summary}", known)
        item = {
            "id": hashlib.sha1(" ".join(sorted(mine)).encode("utf-8")).hexdigest()[:16],
            "headline": title[:300], "summary": summary, "url": x.get("url") or "", "source": x.get("source") or "News",
            "ts": min(ts, now), "tone": x.get("tone"), "tickers": list(dict.fromkeys([*tagged, *found]))[:12],
            **_scored(title, summary, x.get("tone")),
        }
        pool.append(item)
        words[item["id"]] = mine
    return sorted(pool, key=lambda h: -h["ts"])[:POOL_SIZE]


def _scored(title: str, summary: str, tone) -> dict:
    score, why = lexicon.headline_score(title, summary, tone)
    return {"score": score, "why": why}


# ── Measuring ─────────────────────────────────────────────────────────────────

def _fade(age: float, half_life: float) -> float:
    return 0.5 ** (max(0.0, age) / half_life)


def _capped(weights: dict, share: float) -> dict:
    """How much to scale each voice so that none holds more than `share`, or an even share when there are few."""
    share, kept = max(share, 1 / len(weights)), dict(weights)
    for _ in range(60):
        most = share * sum(kept.values())
        if all(w <= most * 1.001 for w in kept.values()):
            break
        kept = {who: min(w, most) for who, w in kept.items()}
    return {who: kept[who] / w for who, w in weights.items()}


def _mean(rows: list[tuple], share: float, prior: float) -> float | None:
    """
    Weighted mean of [(weight, score, voice)], pulled toward zero when few equal
    voices stand behind it.
    """
    totals: dict = defaultdict(float)
    for w, _, voice in rows:
        totals[voice] += w
    if not totals:
        return None
    scale = _capped(totals, share)
    weights = [w * scale[voice] for w, _, voice in rows]
    total = sum(weights)
    voices = total * total / sum(w * w for w in weights)
    mean = sum(w * s for w, (_, s, _) in zip(weights, rows)) / total
    return round(mean * voices / (voices + prior), 3) + 0.0


def _for_market(score: float, tickers) -> float:
    """Good news for a fund that bets against stocks is bad news for stocks."""
    return -score if tickers and all(t in lexicon.INVERSE for t in tickers) else score


def _label(score: float | None) -> str:
    if score is None:
        return "No data"
    if abs(score) < SIGN:
        return "Mixed"
    side = "bullish" if score > 0 else "bearish"
    return side.capitalize() if abs(score) >= 0.3 else f"Leaning {side}"


def _tally(scores) -> dict:
    scores = list(scores)
    bull, bear = sum(s >= LEAN for s in scores), sum(s <= -LEAN for s in scores)
    return {"bull": bull, "bear": bear, "flat": len(scores) - bull - bear}


def _weight(h: dict, now: float) -> float:
    return _fade(now - h["ts"], NEWS_HALF_LIFE) * news.SOURCE_WEIGHT.get(h["source"], news.DEFAULT_WEIGHT)


def _news_rows(headlines: list[dict], now: float, voice, market: bool) -> list[tuple]:
    return [(_weight(h, now) * (1 if abs(h["score"]) >= LEAN else FLAT_WEIGHT),
             _for_market(h["score"], h["tickers"]) if market else h["score"], voice(h)) for h in headlines]


def _read_room(now: float) -> tuple[dict, list[dict]]:
    """(the room side of the state, [{ts, who, score, by_ticker, tickers}] for messages by people)."""
    from engine.trading import discord_client
    status = discord_client.status()
    messages = [m for m in discord_client.recent_messages(ROOM_HOURS) if not m["bot"]]
    opinions = []
    for m in messages:
        tickers = m.get("tickers") or []
        several = lexicon.room_by_ticker(m["content"], tickers) if len(tickers) > 1 else {}
        by_ticker = several or ({t: m["score"] for t in tickers} if m["score"] is not None and len(tickers) == 1 else {})
        opinions.append({"ts": m["ts"], "who": m["author_id"] or m["author"], "score": m["score"],
                         "tickers": tickers, "by_ticker": by_ticker})
    said = [o for o in opinions if o["score"] is not None]
    score = _mean([(_fade(now - o["ts"], ROOM_HALF_LIFE), _for_market(o["score"], o["tickers"]), o["who"]) for o in said],
                  AUTHOR_SHARE, MARKET_PRIOR)
    live = status["state"] == "live"
    tally = _tally(_for_market(o["score"], o["tickers"]) for o in said)
    return {
        "connected": live or bool(messages), "score": score, "n": len(said), "authors": len({o["who"] for o in said}),
        "label": _label(score), "bull": tally["bull"], "bear": tally["bear"], "messages": len(messages),
        "window_hours": ROOM_HOURS, "message": "" if live else status["message"],
    }, opinions


def _compare(a: float | None, b: float | None, enough: bool) -> tuple[str, float | None]:
    """(state, room minus news)"""
    if not enough or a is None or b is None:
        return "not_enough", None
    gap = round(b - a, 3)
    if abs(gap) < APART:
        return "agree", gap
    if a * b < 0 and min(abs(a), abs(b)) >= SIGN:
        return "opposite", gap
    return ("room_hotter" if gap > 0 else "news_hotter"), gap


def _by_ticker(headlines: list[dict], opinions: list[dict], now: float) -> list[dict]:
    about, said, mentions = defaultdict(list), defaultdict(list), Counter()
    for h in headlines:
        for t in h["tickers"]:
            about[t].append(h)
    for o in opinions:
        mentions.update(o["tickers"])
        for t, score in o["by_ticker"].items():
            said[t].append((_fade(now - o["ts"], ROOM_HALF_LIFE), score, o["who"]))
    out = []
    for t in {*about, *mentions}:
        stories, voices = about[t], said[t]
        a = _mean(_news_rows(stories, now, lambda h: h["id"], market=False), 1, TICKER_PRIOR)
        b = _mean(voices, AUTHOR_SHARE, TICKER_PRIOR)
        people = len({who for _, _, who in voices})
        clear = sum(abs(h["score"]) >= LEAN for h in stories)
        state, gap = _compare(a, b, clear >= 2 and len(voices) >= 3 and people >= 2)
        best = max(stories, key=lambda h: _weight(h, now) * (0.2 + abs(h["score"])), default=None)
        out.append({
            "ticker": t, "news": a, "news_n": len(stories), "room": b, "room_n": len(voices), "authors": people,
            "mentions": mentions[t], "gap": gap, "state": state, "price": None, "chg_pct": None,
            "headline": best and {k: best[k] for k in ("headline", "url", "source", "ts")},
        })
    out.sort(key=lambda x: (x["gap"] is None, -abs(x["gap"] or 0), -(x["news_n"] + 2 * x["mentions"]), x["ticker"]))
    return out[:MAX_TICKERS]


# ── Words ─────────────────────────────────────────────────────────────────────

def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _figure(v: float) -> str:
    n = math.floor(v * 100 + 0.5)
    return ("+" if n > 0 else "\u2212" if n < 0 else "") + str(abs(n))


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""


def _lean(score: float) -> str:
    return "is mixed" if abs(score) < SIGN else f"{'leans' if abs(score) < 0.3 else 'is'} {'bullish' if score > 0 else 'bearish'}"


def _widest(tickers: list[dict]) -> dict | None:
    return next((t for t in tickers if t["state"] in ("opposite", "room_hotter", "news_hotter")), None)


def _comparison(state: str, news_side: dict, room: dict, clear: int, tickers: list[dict]) -> str:
    """One plain line under the split."""
    if state == "not_enough":
        if not room["connected"]:
            return "Discord is not connected, so there is nothing to compare yet."
        short = []
        if clear < 5:
            short.append(f"{_count(clear, 'headline')} with a clear direction")
        if room["n"] < 5 or room["authors"] < 2:
            short.append(f"{_count(room['n'], 'opinion')} from {_count(room['authors'], 'person', 'people')}")
        return f"Too early to compare: only {_list(short)} in the last {ROOM_HOURS} hours."
    a, b = news_side["score"], room["score"]
    mixed = [abs(v) < SIGN for v in (a, b)]
    if all(mixed):
        together = "The news and your room agree: both are mixed."
    elif any(mixed) or a * b < 0:
        together = f"The news and your room are close: the news {_lean(a)} and your room {_lean(b)}."
    else:
        together = f"The news and your room agree: both lean {'bullish' if a > 0 else 'bearish'}."
    line = {
        "agree": together,
        "opposite": f"The news {_lean(a)} while your room {_lean(b)}.",
        "room_hotter": "Your room is more bullish than the news.",
        "news_hotter": "The news is more bullish than your room.",
    }[state]
    split = _widest(tickers)
    return f"{line} The widest split is {split['ticker']}." if split else line


def _write_read(news_side: dict, room: dict, headlines: list[dict], opinions: list[dict], tickers: list[dict],
                clear: int, now: float) -> str:
    """Two or three sentences by rule: what each side leans on, and where they part. Never advice."""
    parts = []
    if news_side["score"] is not None:
        push: Counter = Counter()
        for h in headlines:
            for t in h["tickers"][:3]:
                push[t] += _weight(h, now) * _for_market(h["score"], [t])
        up = [t for t, v in push.most_common(2) if v > 0.15]
        down = [t for t, v in push.most_common()[:-3:-1] if v < -0.15]
        line = f"The news {_lean(news_side['score'])} across {_count(news_side['n'], 'headline')}"
        if abs(news_side["score"]) < SIGN:
            sides = [f"{_list(up)} lift{'s' if len(up) == 1 else ''} it" if up else "",
                     f"{_list(down)} weigh{'s' if len(down) == 1 else ''} on it" if down else ""]
            line += ": " + ", ".join(filter(None, sides)) if any(sides) else ""
        else:
            ahead, against = (up, down) if news_side["score"] > 0 else (down, up)
            line += f", led by {_list(ahead)}" if ahead else ""
            line += f", with {against[0]} pulling the other way" if ahead and against else ""
        parts.append(line + ".")
        if clear < 5:
            parts.append(f"Only {clear} of them {'has' if clear == 1 else 'have'} a clear direction, so treat that lightly.")
    if room["n"]:
        talked = [t for t, _ in Counter(t for o in opinions for t in o["by_ticker"]).most_common(3)]
        parts.append(f"Your room {_lean(room['score'])}: {_count(room['n'], 'opinion')} from "
                     f"{_count(room['authors'], 'person', 'people')}{', mostly on ' + _list(talked) if talked else ''}.")
    split = _widest(tickers)
    if split:
        parts.append(f"They part most on {split['ticker']}: news {_figure(split['news'])}, room {_figure(split['room'])}.")
    return " ".join(parts)


# ── History ───────────────────────────────────────────────────────────────────

def _remember(now: float, news_side: dict, room: dict, fear_greed: dict | None) -> list[dict]:
    con = store.connect()
    try:
        with con:
            con.execute("INSERT OR REPLACE INTO central_history (ts, news, news_n, room, room_n, fear_greed) VALUES (?, ?, ?, ?, ?, ?)",
                        (now, news_side["score"], news_side["n"], room["score"], room["n"], fear_greed and fear_greed["index"]))
            con.execute("DELETE FROM central_history WHERE ts < ?", (now - HISTORY_DAYS * 24 * HOUR,))
        rows = con.execute("SELECT ts, news, room, fear_greed FROM central_history WHERE ts >= ? ORDER BY ts",
                           (now - HISTORY_HOURS * HOUR,)).fetchall()
    finally:
        con.close()
    step = max(1, math.ceil(len(rows) / HISTORY_POINTS))
    kept = rows[::-1][::step][::-1]          # thin from the newest back, so the latest pass always stays
    return [{"ts": r[0], "news": r[1], "room": r[2], "fear_greed": r[3]} for r in kept]


# ── A pass ────────────────────────────────────────────────────────────────────

def _known() -> set[str]:
    from engine.trading import tickers
    return {*tickers.get_all_tickers(), *tickers._POPULAR, *_watched()}


def _with_prices(tickers: list[dict]) -> None:
    from engine.trading import market_data
    quotes = market_data.board([t["ticker"] for t in tickers])
    for t in tickers:
        q = quotes.get(t["ticker"]) or {}
        t["price"], t["chg_pct"] = q.get("price"), q.get("chg_pct")


def build(rows: list[dict], sources: list[dict], now: float) -> dict:
    """The full state from freshly collected headlines, the stored pool and the room."""
    pool = _merge(store.cache_get(K_POOL, POOL_HOURS * HOUR) or [], rows, _known(), now)
    store.cache_set(K_POOL, pool)

    # Over a weekend or a holiday a day of news is thin, so look back two.
    hours = NEWS_HOURS if clock.is_trading_day(clock.to_et(now).date()) else POOL_HOURS
    fresh = [h for h in pool if h["ts"] >= now - hours * HOUR]
    scores = [_for_market(h["score"], h["tickers"]) for h in fresh]
    tally = _tally(scores)
    clear = tally["bull"] + tally["bear"]
    score = _mean(_news_rows(fresh, now, lambda h: h["tickers"][0] if h["tickers"] else h["id"], market=True),
                  TICKER_SHARE, MARKET_PRIOR)
    news_side = {"score": score, "n": len(fresh), "label": _label(score), **tally}

    room, opinions = _read_room(now)
    tickers = _by_ticker(fresh, opinions, now)
    _with_prices(tickers)
    state, gap = _compare(score, room["score"], clear >= 5 and room["n"] >= 5 and room["authors"] >= 2)
    fear_greed = webull.get_fear_greed() if webull.is_configured() else None
    failed = [s for s in sources if s["state"] == "error"]
    if fresh:
        status, message = "ok", ""
    elif failed and not any(s["state"] in ("ok", "empty") for s in sources):
        status, message = "error", "No news source answered. Check the internet connection."
    else:
        status, message = "no_news", f"No headlines in the last {hours} hours."
    text = _write_read(news_side, room, fresh, opinions, tickers, clear, now)
    top = sorted(fresh, key=lambda h: -_weight(h, now) * (0.4 + 0.6 * abs(h["score"])))[:SHOWN]
    return {
        "generated_at": now, "interval_min": config.CENTRAL_INTERVAL_MIN, "status": status, "message": message,
        "sources": sources, "news": news_side, "room": room,
        "compare": {"state": state, "gap": gap, "text": _comparison(state, news_side, room, clear, tickers)},
        "fear_greed": fear_greed, "tickers": tickers,
        "headlines": [{**{k: h[k] for k in ("id", "headline", "summary", "url", "source", "ts", "score", "tickers", "why")},
                       "weight": round(_weight(h, now), 3)} for h in sorted(top, key=lambda h: -h["ts"])],
        "history": _remember(now, news_side, room, fear_greed),
        "read": {"text": text, "by": "rules", "at": now} if text else None,
    }


def _talked_about() -> list[str]:
    from engine.trading import discord_client
    counts = Counter(t for m in discord_client.recent_messages(ROOM_HOURS) if not m["bot"] for t in m["tickers"])
    return [t for t, _ in counts.most_common(8)]


def _pass(quick: bool = False) -> None:
    global _state
    rows, sources = _collect(_talked_about(), quick)
    state = build(rows, sources, time.time())
    _turn["n"] += 1
    try:
        from engine.trading import central_brain
        text = central_brain.write_read(state)
        if text:
            state["read"] = {"text": text["text"], "by": "claude", "at": text["at"]}
    except Exception as e:
        print(f"[central] the Claude read failed: {type(e).__name__}")
    with _lock:
        _state = state
    store.cache_set(K_STATE, state)
    try:
        from engine.trading import discord_client
        discord_client.on_agent_pass(get_state())
    except Exception as e:
        print(f"[central] Discord digest: {type(e).__name__}")


def _loop() -> None:
    _wake.wait(FIRST_PASS_AFTER)
    while True:
        _wake.clear()
        _clock["running"] = True
        quick = _state["generated_at"] is None
        try:
            _pass(quick)
        except Exception as e:
            print(f"[central] pass failed: {type(e).__name__}: {e}")
            with _lock:
                _state.update(status=_state["status"] if _state["generated_at"] else "error",
                              message="The last pass stopped early. The next one starts by itself.")
        pause = FULL_PASS_AFTER if quick and _state["generated_at"] else config.CENTRAL_INTERVAL_MIN * 60
        _clock.update(running=False, next_at=time.time() + pause)
        _wake.wait(pause)


# ── What the rest of the app uses ─────────────────────────────────────────────

def start() -> None:
    """Run in the background for as long as the app is open. Safe to call twice."""
    global _thread, _state
    with _lock:
        if _thread and _thread.is_alive():
            return
        saved = store.cache_get(K_STATE, POOL_HOURS * HOUR)
        if isinstance(saved, dict) and saved.keys() >= _state.keys() - {"running", "next_at"}:
            _state = saved          # the last picture, with its real age, until the first pass is done
        _clock["next_at"] = time.time() + FIRST_PASS_AFTER
        _thread = threading.Thread(target=_loop, daemon=True, name="central-agent")
        _thread.start()


def compared() -> list[str]:
    """Tickers worth a quote because the room or several headlines are about them."""
    with _lock:
        return [t["ticker"] for t in _state["tickers"] if t["mentions"] or t["news_n"] > 1][:15]


def request_pass() -> dict:
    """Run a pass soon, at most one every 30 seconds, and return the current state at once."""
    now = time.time()
    if not _clock["running"] and now - _clock["asked_at"] >= ASK_AGAIN_AFTER:
        _clock["asked_at"] = now
        _wake.set()
    return get_state()


def get_state() -> dict:
    """The latest picture. Never waits for the network."""
    with _lock:
        state = dict(_state)
    waiting = _wake.is_set() and bool(_thread and _thread.is_alive())
    state["running"] = _clock["running"] or waiting
    state["next_at"] = None if state["running"] else _clock["next_at"]
    return json.loads(json.dumps(state))
