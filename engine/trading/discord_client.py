"""
Discord, both directions.

Reading: central_bot.py streams the channels you choose into jarvis.db. While it
is not up, or when discord.py is not installed, this module reads them over REST
once a minute. Messages stay on this machine and are deleted after 7 days.

Posting: through the bot when it is online, else with the bot token, else through
a webhook. Nothing sent from here can ping anyone.

Only bot tokens work, and a bot only sees the servers that invited it.
"""
import base64
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import metadata
from math import floor
from urllib.parse import quote, urlsplit

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

from engine import config
from engine.trading import clock, store

API = "https://discord.com/api/v10"
BOT_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "central_bot.py")
WEBHOOK_HOSTS = {f"{sub}{host}" for host in ("discord.com", "discordapp.com") for sub in ("", "ptb.", "canary.")}
# View Channels, Send Messages, Embed Links, Read Message History
PERMISSIONS = 1 << 10 | 1 << 11 | 1 << 14 | 1 << 16

K_WEBHOOK, K_TOKEN = "__discord_webhook__", "__discord_bot_token__"
K_CHANNELS, K_POST, K_DIGESTS = "__discord_channel_id__", "__discord_post_channel__", "__discord_digests__"
K_ADMINS = "__discord_admins__"     # names to look for in posts from followed channels
K_BEAT = "__central_bot__"            # the bot's heartbeat
K_SYMBOLS = "__central_symbols__"     # your watchlist, left here for the bot process

DAY = 86400
KEEP_FOR = 7 * DAY
ONLINE_FOR = 35                       # seconds a heartbeat counts
POLL_EVERY = 60
MAX_POST = 1900                       # Discord allows 2000 characters
MAX_ATTEMPTS = 5
RETRY_AT = (0, 5, 30, 120, 600)       # seconds after queueing, one per attempt
EXPIRE_AFTER = 6 * 3600
WAIT_FOR_BOT = 6                      # seconds to wait before reporting "queued"
EXIT_REJECTED = 3                     # the bot's exit code for a refused token

REJECTED = ("Discord rejected the bot token. Reset it on the Bot page of the Discord Developer Portal "
            "and paste the new one.")
INTENT = "Turn on Message Content Intent for this bot in the Discord Developer Portal, on the Bot page."
UNREACHABLE = "Could not reach Discord. Check the internet connection."
CONNECTING = "Connecting to Discord."
NO_ROUTE = "Connect Discord first. Add a bot token and a channel to post in, or a webhook."
NO_LIBRARY = "For live messages and slash commands, run pip install discord.py and the bot starts by itself."


# ── Settings ──────────────────────────────────────────────────────────────────

def bot_token() -> str:
    return str(store.get_setting(K_TOKEN, "DISCORD_BOT_TOKEN")).strip()


def webhook_url() -> str:
    return str(store.get_setting(K_WEBHOOK, "DISCORD_WEBHOOK_URL")).strip()


def _ids(value) -> list[str]:
    return list(dict.fromkeys(re.findall(r"(?<![0-9])[0-9]{17,20}(?![0-9])", str(value))))


def channel_ids() -> list[str]:
    """Channels to read."""
    return _ids(store.get_setting(K_CHANNELS, "DISCORD_CHANNEL_ID"))


def post_channel() -> str:
    """Channel to post in, or ''."""
    return next(iter(_ids(store.get_setting(K_POST, "DISCORD_POST_CHANNEL_ID"))), "")


def admin_names() -> list[str]:
    """Names to credit a followed post to when its text names them, longest first."""
    names = re.split(r"[,;\n]+", str(store.get_setting(K_ADMINS, "DISCORD_ADMINS") or ""))
    return sorted({n.strip() for n in names if n.strip()}, key=len, reverse=True)


def digests_on() -> bool:
    return bool(store.get_setting(K_DIGESTS, default=False))


def _check_webhook(text: str) -> str:
    if not text:
        return ""
    try:
        u = urlsplit(text)
        ok = u.scheme == "https" and u.netloc.lower() in WEBHOOK_HOSTS
    except ValueError:
        ok = False
    if not ok or not re.fullmatch(r"/api(?:/v[0-9]+)?/webhooks/[0-9]{17,20}/[A-Za-z0-9_-]+/?", u.path):
        raise ValueError("That is not a Discord webhook URL. It starts with https://discord.com/api/webhooks/.")
    url = f"https://{u.netloc.lower()}{u.path.rstrip('/')}"
    if _http("GET", url)[0] in (401, 404):
        raise ValueError("Discord does not know this webhook. Copy it again from the channel settings, under Integrations.")
    return url


def _check_token(text: str) -> str:
    token = text[4:].strip() if text.lower().startswith("bot ") else text
    if not token:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", token):
        raise ValueError("That is not a bot token. Copy it from the Bot page of the Discord Developer Portal.")
    if _http("GET", f"{API}/users/@me", token=token)[0] == 401:
        raise ValueError(REJECTED)
    return token


# "Copy Link" on a channel works too: copying an ID needs Developer Mode.
_CHANNEL = re.compile(r"(?:https://(?:\w+\.)?discord(?:app)?\.com/channels/[0-9]+/|<#)?([0-9]{17,20})>?")


def _check_channels(text: str) -> str:
    found = [_CHANNEL.fullmatch(part) for part in re.split(r"[\s,;]+", text) if part]
    if not all(found):
        raise ValueError("A channel ID is 17 to 20 digits long. Check the ones you pasted.")
    return ",".join(dict.fromkeys(m.group(1) for m in found))


def _check_post_channel(text: str) -> str:
    channel = _check_channels(text)
    if "," in channel:
        raise ValueError("Choose one channel to post in.")
    return channel


def _check_admins(text: str) -> str:
    names = [n.strip() for n in re.split(r"[,;\n]+", text) if n.strip()]
    if any(len(n) > 40 for n in names):
        raise ValueError("Write each name as Discord shows it, separated by commas.")
    return ",".join(dict.fromkeys(names))


def _check_switch(text: str) -> bool:
    return text.lower() in ("1", "true", "on", "yes")


_SETTINGS = {
    "webhook": (K_WEBHOOK, _check_webhook), "bot_token": (K_TOKEN, _check_token),
    "channels": (K_CHANNELS, _check_channels), "channel_id": (K_CHANNELS, _check_channels),
    "post_channel": (K_POST, _check_post_channel), "digests": (K_DIGESTS, _check_switch),
    "admins": (K_ADMINS, _check_admins),
}


def set_setting(name: str, value="") -> dict:
    """
    Save one setting from the Keys panel, or clear it with an empty value. A value
    Discord could not use is refused and the old one stays. Returns status().
    """
    if name not in _SETTINGS:
        return {**status(), "error": "Unknown Discord setting."}
    key, check = _SETTINGS[name]
    try:
        value = check(str("" if value is None else value).strip())
    except ValueError as e:
        return {**status(), "error": str(e)}
    if not store.set_setting(key, value):
        return {**status(), "error": "Could not save that on this computer. Try again."}
    if key == K_TOKEN:
        _sup.update(refused="", error="", fails=0, start_at=0.0)
        _rest.update(_not_polled())
    if key == K_CHANNELS:
        _keep_only(channel_ids())
        _rest.update(_not_polled())
    _wake.set()
    return status()


def invite_url() -> str:
    """The link that adds the bot to a server. A bot token starts with the bot's own id."""
    head = bot_token().split(".")[0]
    try:
        bot_id = base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)).decode("ascii")
    except ValueError:
        return ""
    if not _ids(bot_id):
        return ""
    return (f"https://discord.com/oauth2/authorize?client_id={bot_id}"
            f"&scope=bot+applications.commands&permissions={PERMISSIONS}")


# ── Talking to Discord ────────────────────────────────────────────────────────

def _http(method: str, url: str, payload: dict | None = None, params: dict | None = None, token: str = ""):
    """
    One request to Discord: (status code, parsed body), or (0, None) without a
    connection. Exceptions are dropped on purpose: their text carries the URL, and
    a webhook URL is a secret.
    """
    if not REQUESTS_AVAILABLE:
        return 0, None
    headers = {"User-Agent": "DiscordBot (http://localhost, 1.0)"}
    if token:
        headers["Authorization"] = f"Bot {token}"
    for last in (False, True):
        try:
            r = requests.request(method, url, headers=headers, json=payload, params=params,
                                 timeout=10, allow_redirects=False)
        except requests.RequestException:
            return 0, None
        try:
            body = r.json()
        except ValueError:
            body = None
        pause = body.get("retry_after") if r.status_code == 429 and isinstance(body, dict) else None
        if last or not isinstance(pause, (int, float)) or pause > 3:
            break
        time.sleep(pause)
    return r.status_code, body


def explain(code: int, body, channel: str = "") -> str:
    """Discord's refusal as a sentence that says what to do about it."""
    if code == 0:
        return UNREACHABLE
    if code == 401:
        return REJECTED
    if code == 429:
        return "Discord asked for a pause. Try again in a minute."
    if code >= 500:
        return f"Discord is having trouble ({code}). Try again in a minute."
    body = body if isinstance(body, dict) else {}
    where = f"channel {channel}" if channel else "that channel"
    known = {
        10003: f"Discord does not know {where}. Check the ID.",
        50001: f"The bot cannot see {where}. Invite it to that server, or give it View Channel there.",
        50008: f"Nobody can write in {where}. Choose a text channel.",
        50013: f"The bot may not post in {where}. Give it Send Messages and Embed Links there.",
    }
    return known.get(body.get("code")) or f"Discord refused that ({code}). {clip(body.get('message'), 120)}".strip()


# ── Messages ──────────────────────────────────────────────────────────────────

SPOKEN = (0, 19)      # ordinary messages and replies; the rest are system notices and slash command answers


def message_time(message_id) -> float:
    """Discord ids carry the time they were made."""
    return ((int(message_id) >> 22) + 1420070400000) / 1000


@contextmanager
def _db():
    con = store.connect()
    try:
        with con:
            yield con
    finally:
        con.close()


def _at(name: str | None) -> str:
    """A mention as one word, so that it can be recognised and removed as a whole."""
    return "@" + (name or "someone").replace(" ", "\u00a0")


def _attachment(a: dict) -> str:
    kind = str(a.get("content_type") or "").split("/")[0]
    return kind if kind in ("image", "video", "audio") else "file"


def from_api(m: dict, channel_id: str, channel: str) -> dict | None:
    """
    A message in the shape Discord's API sends it, turned into the one ingest()
    takes. None for system notices and slash command answers.
    """
    author = m.get("author")
    if not author or m.get("type", 0) not in SPOKEN:
        return None
    names = {str(u.get("id")): u.get("global_name") or u.get("username") for u in m.get("mentions") or []}
    attached = Counter(_attachment(a) for a in m.get("attachments") or [])
    extras = [kind if n == 1 else f"{n} {kind}s" for kind, n in attached.items()]
    extras += [e.get("title") or e.get("description") for e in m.get("embeds") or []]
    extras += [f"sticker: {s.get('name')}" for s in m.get("sticker_items") or []]
    extras += [f"forwarded: {(s.get('message') or {}).get('content')}" for s in m.get("message_snapshots") or []]
    if m.get("poll"):
        extras.append(f"poll: {(m['poll'].get('question') or {}).get('text')}")
    content = re.sub(r"<@!?([0-9]+)>", lambda x: _at(names.get(x[1])), m.get("content") or "")
    name = (m.get("member") or {}).get("nick") or author.get("global_name") or author.get("username") or "unknown"
    bot = bool(author.get("bot"))
    if followed(m):
        # Discord posts a followed channel's messages through a webhook named after the
        # source, such as "Some Server #alerts", and does not say who wrote them there.
        # They are people's calls, not a bot's, so they count in the room's score.
        bot = False
        said_by = admin_in(" ".join([content, *[str(x) for x in extras if x]]))
        name = f"{said_by} via {name}" if said_by else name
    return {
        "id": str(m["id"]), "channel_id": channel_id, "channel": channel,
        "author_id": str(author.get("id") or ""), "author": name, "bot": bot,
        "content": content, "extras": [x for x in extras if x], "ts": message_time(m["id"]),
    }


CROSSPOSTED = 1 << 1    # message flag: this copy came from a followed announcement channel


def followed(m: dict) -> bool:
    """True for a post that arrived from an announcement channel you follow."""
    ref = m.get("message_reference") or {}
    return bool(m.get("webhook_id")) and bool(int(m.get("flags") or 0) & CROSSPOSTED or ref.get("guild_id"))


def admin_in(text: str) -> str:
    """The first name from the admin list that the text names as a whole word, or ''."""
    for n in admin_names():
        if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text, re.IGNORECASE):
            return n
    return ""


def _readable(text) -> str:
    """Discord's markup as the words people see on screen."""
    text = re.sub(r"<a?:(\w+):[0-9]+>", r":\1:", str(text or ""))
    text = re.sub(r"<@!?[0-9]+>", "@someone", text)
    text = re.sub(r"<@&[0-9]+>", "@role", text)
    return re.sub(r"<#[0-9]+>", "#channel", text).replace("\u200b", "").strip()


_known: dict = {"at": 0.0, "symbols": set()}


def known_symbols() -> set[str]:
    """
    Symbols a message can name without a $ sign. Your list comes from the copy the
    dashboard leaves in the database, so that only the dashboard talks to Webull.
    """
    if time.time() - _known["at"] > 60:
        from engine.trading import tickers, watchlist
        mine = store.get_setting(K_SYMBOLS, default=[])
        _known.update(at=time.time(), symbols={*tickers.get_all_tickers(), *tickers._POPULAR, *watchlist.DEFAULT, *mine})
    return _known["symbols"]


def _read_mood(own: str, text: str) -> tuple[float | None, list[str]]:
    """Score only what the person wrote. The title of a link they shared is not their opinion."""
    try:
        from engine.trading import lexicon
        return (lexicon.room_score(own) if own else None), list(lexicon.tickers_in(text, known_symbols()))
    except (ImportError, AttributeError):
        return None, []


def ingest(*messages: dict) -> int:
    """
    Store messages, new or edited, and drop those older than 7 days. Each one is
    {id, channel_id, channel, author_id, author, bot, content, ts, extras}, where
    extras are a few words for each attachment and embed. Returns how many it kept.
    """
    rows = []
    for m in messages:
        own = _readable(m.get("content"))
        text = " ".join([own, *(f"[{clip(_readable(x), 120)}]" for x in m.get("extras") or [])]).strip()
        if text:
            score, tickers = _read_mood(own, text)
            rows.append((str(m["id"]), str(m["channel_id"]), m.get("channel") or "", str(m.get("author_id") or ""),
                         m.get("author") or "unknown", int(bool(m.get("bot"))), text, float(m["ts"]), score,
                         json.dumps(tickers)))
    with _db() as con:
        con.executemany(
            "INSERT INTO discord_messages (id, channel_id, channel_name, author_id, author, is_bot, content, ts, score, "
            "tickers) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "content=excluded.content, score=excluded.score, tickers=excluded.tickers", rows)
        con.execute("DELETE FROM discord_messages WHERE ts < ?", (time.time() - KEEP_FOR,))
    return len(rows)


def forget(*message_ids) -> None:
    """Remove messages that were deleted in Discord."""
    with _db() as con:
        con.executemany("DELETE FROM discord_messages WHERE id=?", [(str(i),) for i in message_ids])


def reconcile(channel_id: str, channel: str, seen_ids: list) -> None:
    """
    `seen_ids` is an unbroken stretch of a channel's history. Anything stored from
    the same stretch that is no longer in it was deleted while nobody was watching.
    """
    if not seen_ids:
        return
    seen, times = {str(i) for i in seen_ids}, [message_time(i) for i in seen_ids]
    with _db() as con:
        kept = con.execute("SELECT id FROM discord_messages WHERE channel_id=? AND channel_name=? AND ts BETWEEN ? AND ?",
                           (channel_id, channel, min(times), max(times))).fetchall()
        con.executemany("DELETE FROM discord_messages WHERE id=?", [r for r in kept if r[0] not in seen])


def _keep_only(channels: list[str]) -> None:
    """Drop what was stored from channels that are no longer chosen."""
    marks = ",".join("?" * len(channels))
    try:
        with _db() as con:
            con.execute(f"DELETE FROM discord_messages WHERE channel_id NOT IN ({marks})", channels)
    except sqlite3.Error as e:
        print(f"[discord] could not clear old messages: {type(e).__name__}")


def _stored(where: str, args: tuple) -> list[dict]:
    con = store.connect()
    try:
        rows = con.execute(
            "SELECT id, author, author_id, is_bot, content, ts, channel_name, score, tickers FROM discord_messages "
            + where, args).fetchall()
    finally:
        con.close()
    return [{"id": r[0], "author": r[1], "author_id": r[2], "bot": bool(r[3]), "content": r[4], "ts": r[5],
             "channel": r[6], "score": r[7], "tickers": json.loads(r[8] or "[]")} for r in rows]


def recent_messages(hours: float = 24) -> list[dict]:
    """Everything read in the last hours, newest first, for the agent."""
    return _stored("WHERE ts >= ? ORDER BY ts DESC", (time.time() - float(hours) * 3600,))


def get_feed(limit: int = 30) -> dict:
    """The latest messages for the dashboard, newest first."""
    rows = _stored("ORDER BY ts DESC LIMIT ?", (max(1, min(200, int(limit))),))
    beat = heartbeat()
    connected = bool(beat["fresh"] and beat["channels"]) or _polling()
    return {"connected": connected, "message": "" if connected else status()["message"],
            "messages": [{k: v for k, v in m.items() if k != "author_id"} for m in rows]}


# ── Figures and embeds, the way the dashboard shows them ──────────────────────

GOLD = 0xFFC46B
MINUS, NONE = "\u2212", "\u2013"
VERDICT = {
    "agree": "News and room agree",
    "opposite": "News and room point opposite ways",
    "room_hotter": "The room is more bullish than the news",
    "news_hotter": "The news is more bullish than the room",
    "not_enough": "Not enough to compare yet",
}
SPLIT = ("opposite", "room_hotter", "news_hotter")


def clip(text, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


def plain(text, n: int = 300) -> str:
    """Outside text for an embed: one line, with Discord's markdown switched off."""
    return re.sub(r"([\\*_~`|<>])", r"\\\1", clip(text, n).replace("[", "(").replace("]", ")"))


def linked(text, url, n: int = 200) -> str:
    """Outside text as a link, or as text when the address is not an ordinary web page."""
    url = str(url or "")
    if not re.match(r"https?://[^\s/]", url) or len(url) > 500:
        return plain(text, n)
    return f"[{plain(text, n)}]({quote(url, safe=':/?#@!$&*+,;=%~.-_')})"


def _sign(v: float) -> str:
    return "+" if v > 0 else MINUS if v < 0 else ""


def _points(v: float) -> int:
    return floor(v * 100 + 0.5)       # rounds like the dashboard's Math.round


def figure(v: float | None) -> str:
    """Sentiment is -1..1 in the engine and -100..100 on screen."""
    return NONE if v is None else f"{_sign(_points(v))}{abs(_points(v))}"


def percent(v: float | None) -> str:
    return NONE if v is None else f"{_sign(v)}{abs(v):.2f}%"


def dollars(v: float | None) -> str:
    if v is None:
        return NONE
    return f"{MINUS if v < 0 else ''}${abs(v):,.{0 if abs(v) >= 10000 else 4 if abs(v) < 1 else 2}f}"


def counted(n, one: str, many: str = "") -> str:
    return f"{n or 0:,} {one if n == 1 else many or one + 's'}"


def split_text(news: float | None, room: float | None, gap: float | None) -> str:
    """News and room on one scale, in a code block. The gap is hatched when the two were compared."""
    if news is None and room is None:
        return ""
    half = 15
    spot = {k: half + floor(max(-1.0, min(1.0, v)) * half + 0.5) for k, v in (("N", news), ("R", room)) if v is not None}
    line = ["-"] * (2 * half + 1)
    line[half] = "|"
    if gap is not None:
        for i in range(min(spot.values()) + 1, max(spot.values())):
            line[i] = "/" if i != half else "|"
    for mark, i in spot.items():
        line[i] = mark
    same = len(spot) == 2 and spot["N"] == spot["R"]
    if same:
        line[spot["N"]] = "X"
    legend = [f"N news {figure(news)}" if news is not None else "", f"R room {figure(room)}" if room is not None else "",
              f"gap {abs(_points(gap))}" if gap is not None else "", "X both" if same else ""]
    ends = "Bearish" + "0".center(2 * half + 1 - 14) + "Bullish"
    return "```\n" + "\n".join(["".join(line), ends, "  ".join(x for x in legend if x)]) + "\n```"


def split_table(tickers: list[dict]) -> str:
    rows = [f"{'':<7}{'news':>5}{'room':>7}{'gap':>6}"]
    rows += [f"{t['ticker']:<7}{figure(t['news']):>5}{figure(t['room']):>7}{abs(_points(t['gap'])):>6}" for t in tickers]
    return "```\n" + "\n".join(rows) + "\n```"


def widest(tickers: list[dict], n: int) -> list[dict]:
    """Tickers where news and room really part, widest first."""
    apart = [t for t in tickers if t.get("state") in SPLIT and t.get("gap") is not None]
    return sorted(apart, key=lambda t: -abs(t["gap"]))[:n]


def embed(title: str, text: str = "", fields: list | None = None, ts: float | None = None) -> dict:
    """One branded card. Fields are (name, value) or (name, value, False) to take the full width."""
    out = {"title": clip(title, 256), "color": GOLD, "footer": {"text": config.APP_NAME}}
    if text:
        out["description"] = text[:4096]
    if fields:
        out["fields"] = [{"name": f[0], "value": f[1][:1024], "inline": len(f) < 3 or f[2]} for f in fields]
    if ts:
        out["timestamp"] = datetime.fromtimestamp(ts, timezone.utc).isoformat()
    return out


def news_words(news: dict) -> str:
    counts = f"{news.get('bull') or 0} up, {news.get('bear') or 0} down, {news.get('flat') or 0} flat"
    if news.get("score") is None:
        return f"No score yet\n{counted(news.get('n'), 'headline')}"
    return f"**{figure(news['score'])}** {news.get('label') or ''}\n{counted(news.get('n'), 'headline')}: {counts}"


def room_words(room: dict) -> str:
    if not room.get("connected"):
        return plain(room.get("message") or "Not connected")
    seen = f"{counted(room.get('messages'), 'message')} in {room.get('window_hours') or 24} hours"
    said = f"{counted(room.get('n'), 'opinion')} from {counted(room.get('authors'), 'person', 'people')}"
    if room.get("score") is None:
        return f"No score yet\n{said}\n{seen}"
    return f"**{figure(room['score'])}** {room.get('label') or ''}\n{said}\n{seen}"


def pulse_embed(state: dict, heading: str = "") -> dict:
    """The market picture: news against the room, who said how much, and where they part."""
    news, room, compare = state.get("news") or {}, state.get("room") or {}, state.get("compare") or {}
    verdict = VERDICT.get(compare.get("state"), VERDICT["not_enough"])
    story = (state.get("read") or {}).get("text") or compare.get("text") or ""
    picture = split_text(news.get("score"), room.get("score"), compare.get("gap"))
    fields = [("News", news_words(news)), ("Room", room_words(room))]
    mood = state.get("fear_greed") or {}
    if mood.get("index") is not None:
        before = f"\n{mood['previous_day']} the day before" if mood.get("previous_day") is not None else ""
        fields.append(("Fear and greed", f"**{mood['index']}** {plain(mood.get('grade'), 40)}{before}"))
    apart = widest(state.get("tickers") or [], 5)
    if apart:
        fields.append(("Where they part", split_table(apart), False))
    return embed(f"{heading}: {verdict[0].lower()}{verdict[1:]}" if heading else verdict,
                 "\n".join(filter(None, [picture, plain(story, 1500)])), fields, state.get("generated_at"))


# ── Posting ───────────────────────────────────────────────────────────────────

def _route() -> str:
    if bot_token() and post_channel():
        return "bot" if heartbeat()["online"] else "token"
    return "webhook" if webhook_url() else ""


def _enqueue(kind: str, payload: dict, key: str | None, direct: bool) -> int | None:
    """Log a message to send. None when the key was used before. The bot leaves direct ones alone."""
    now = time.time()
    with _db() as con:
        con.execute("DELETE FROM discord_outbox WHERE created_at < ?", (now - 30 * DAY,))
        cur = con.execute(
            "INSERT OR IGNORE INTO discord_outbox (kind, payload, dedupe, created_at, attempts) VALUES (?, ?, ?, ?, ?)",
            (kind, json.dumps(payload), key, now, MAX_ATTEMPTS if direct else 0))
        return cur.lastrowid if cur.rowcount else None


def outbox_take() -> list[dict]:
    """
    Messages due now, oldest first. Taking one counts as an attempt, so a crash
    while sending cannot repeat it forever.
    """
    now = time.time()
    open_rows = "sent_at IS NULL AND attempts < ?"
    with _db() as con:
        if not con.execute(f"SELECT 1 FROM discord_outbox WHERE {open_rows} LIMIT 1", (MAX_ATTEMPTS,)).fetchone():
            return []
        con.execute("BEGIN IMMEDIATE")
        con.execute(f"UPDATE discord_outbox SET attempts=?, dedupe=NULL, error=COALESCE(error, 'Not posted within 6 hours.') "
                    f"WHERE {open_rows} AND created_at < ?", (MAX_ATTEMPTS, MAX_ATTEMPTS, now - EXPIRE_AFTER))
        rows = con.execute(f"SELECT id, payload, attempts, created_at FROM discord_outbox WHERE {open_rows} ORDER BY id",
                           (MAX_ATTEMPTS,)).fetchall()
        due = [r for r in rows if now >= r[3] + RETRY_AT[r[2]]]
        con.executemany("UPDATE discord_outbox SET attempts=attempts+1 WHERE id=?", [(r[0],) for r in due])
    return [{"id": r[0], "created_at": r[3], **json.loads(r[1])} for r in due]


def outbox_done(row: int, error: str = "", final: bool = False) -> None:
    """Record how sending went. A message that never got through frees its key, so it can be queued again."""
    with _db() as con:
        if not error:
            con.execute("UPDATE discord_outbox SET sent_at=?, error=NULL WHERE id=?", (time.time(), row))
            return
        con.execute("UPDATE discord_outbox SET error=? WHERE id=?", (error, row))
        if final:
            con.execute("UPDATE discord_outbox SET attempts=? WHERE id=?", (MAX_ATTEMPTS, row))
        con.execute("UPDATE discord_outbox SET dedupe=NULL WHERE id=? AND attempts>=?", (row, MAX_ATTEMPTS))


def _outbox_status() -> dict:
    con = store.connect()
    try:
        waiting = con.execute("SELECT COUNT(*) FROM discord_outbox WHERE sent_at IS NULL AND attempts < ? AND created_at > ?",
                              (MAX_ATTEMPTS, time.time() - EXPIRE_AFTER)).fetchone()[0]
        last = con.execute("SELECT error FROM discord_outbox WHERE attempts > 0 ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        con.close()
    return {"waiting": waiting, "last_error": last[0] if last else None}


def _follow(row: int) -> dict:
    """Give the bot a few seconds, so the answer says what really happened."""
    until = time.monotonic() + WAIT_FOR_BOT
    while time.monotonic() < until:
        time.sleep(0.25)
        with _db() as con:
            sent, attempts, error = con.execute("SELECT sent_at, attempts, error FROM discord_outbox WHERE id=?",
                                                (row,)).fetchone()
        if sent:
            return {"ok": True, "queued": False, "error": None}
        if attempts >= MAX_ATTEMPTS and error:
            return {"ok": False, "queued": False, "error": error}
    return {"ok": True, "queued": True, "error": None}


def _deliver(route: str, payload: dict) -> str:
    """Post from this process. Returns '' or what went wrong."""
    body = {**payload, "allowed_mentions": {"parse": []}}
    if route == "webhook":
        # wait=true: without it Discord answers before it knows whether the message was saved.
        code, answer = _http("POST", webhook_url(), {**body, "username": config.APP_NAME}, {"wait": "true"})
        if code in (401, 404):
            return "That webhook no longer works. Make a new one in Discord and save it in Keys."
    else:
        code, answer = _http("POST", f"{API}/channels/{post_channel()}/messages", body, token=bot_token())
    return "" if code in (200, 201, 204) else explain(code, answer, "" if route == "webhook" else post_channel())


def _send(kind: str, payload: dict, key: str | None = None, wait: bool = False) -> dict:
    """
    One message to Discord: {"ok", "queued", "error"}. Queued means the bot has it
    but has not posted it yet. A key that already got through sends nothing.
    """
    route = _route()
    if not route:
        return {"ok": False, "queued": False, "error": NO_ROUTE}
    row = _enqueue(kind, payload, key, direct=route != "bot")
    if row is None:
        return {"ok": False, "queued": False, "error": None}
    if route == "bot":
        return _follow(row) if wait else {"ok": True, "queued": True, "error": None}
    error = _deliver(route, payload)
    outbox_done(row, error, final=True)
    return {"ok": not error, "queued": False, "error": error or None}


def _confirmed(out: dict) -> dict:
    if out["queued"]:
        return {"ok": False, "error": "The bot has it but has not posted it yet. Look in Discord in a minute."}
    return {"ok": out["ok"], "error": out["error"]}


def post_message(text: str) -> dict:
    """Post what was typed in the dashboard."""
    text = str(text or "").strip()
    if not text:
        return {"ok": False, "queued": False, "error": "Write something first."}
    if len(text) > MAX_POST:
        return {"ok": False, "queued": False,
                "error": f"Keep it under {MAX_POST} characters. This one has {len(text)}."}
    return _send("message", {"content": text}, wait=True)


def send_test() -> dict:
    card = embed("Connected", "Messages you send from the dashboard arrive in this channel.", ts=time.time())
    return _confirmed(_send("message", {"embeds": [card]}, wait=True))


def _has_picture(state: dict) -> bool:
    return bool(state.get("generated_at")) and any(
        (state.get(side) or {}).get("score") is not None for side in ("news", "room"))


def post_digest(state: dict) -> dict:
    """Post the current picture now."""
    if not _has_picture(state):
        return {"ok": False, "error": "There is no picture to post yet. The agent needs one finished pass with headlines."}
    return _confirmed(_send("digest", {"embeds": [pulse_embed(state)]}, wait=True))


def _digest_due(now: float) -> tuple[str, str] | None:
    """(slot, heading) from 9:00 AM ET to the open, and from ten minutes after the close until trading ends."""
    et = clock.to_et(now)
    if not clock.is_trading_day(et.date()):
        return None
    minute = et.hour * 60 + et.minute
    short = clock.early_close(et.date())
    close, end = (clock.EARLY_CLOSE, clock.EARLY_POST_END) if short else (clock.CLOSE, clock.POST_END)
    if clock.OPEN - 30 <= minute < clock.OPEN:
        return "open", "Before the open"
    if close + 10 <= minute < end:
        return "close", "After the close"
    return None


def on_agent_pass(state: dict) -> None:
    """Called after every pass of the agent. Sends the two daily digests when they are turned on."""
    now = time.time()
    due = _digest_due(now) if digests_on() else None
    if due and _has_picture(state):
        slot, heading = due
        _send("digest", {"embeds": [pulse_embed(state, heading)]}, key=f"digest:{clock.to_et(now).date()}:{slot}")


_FLOW = {"WHALE_BLOCK": "unusual volume", "OPTIONS_SWEEP": "heavy options activity", "INSIDER_FLOW": "insider trades"}


def _alert_embed(a: dict) -> dict:
    d = a["data"]
    usd = float(d.get("size_usd") or 0)
    size = f"${usd / 1e9:.1f}B" if usd >= 1e9 else f"${usd / 1e6:.1f}M" if usd >= 1e6 else f"${usd / 1e3:.0f}K"
    # Without an options feed a sweep is only a guess from share volume.
    guessed = a["type"] == "OPTIONS_SWEEP" and not (d.get("details") or {}).get("strike")
    what = _FLOW["WHALE_BLOCK" if guessed else a["type"]]
    return embed(f"{plain(d.get('ticker'), 12)}: {what}, {plain(d.get('direction'), 12)}", plain(a.get("body"), 500),
                 [("Size", size), ("Priority", str(a["priority"]).capitalize())])


def relay_alerts(alerts: list[dict]) -> dict:
    """Send HIGH and CRITICAL flow alerts once each. Prints from simulated prices never leave this machine."""
    if not _route():
        return {"sent": 0, "reason": NO_ROUTE}
    strong = [a for a in alerts or [] if a.get("type") in _FLOW and str(a.get("priority")).upper() in ("HIGH", "CRITICAL")]
    real = [a for a in strong if (a.get("data") or {}).get("simulated") is False]
    sent, error = 0, None
    for a in real:
        d = a["data"]
        key = f"alert:{a['type']}:{d.get('ticker')}:{d.get('direction')}:{float(d.get('size_usd') or 0):.0f}:{d.get('alerted_at')}"
        out = _send("alert", {"embeds": [_alert_embed(a)]}, key=key)
        sent, error = sent + out["ok"], out["error"]
        if error or sent == 5:        # a refusal will repeat, and a room should not get a wall of cards
            break
    if error:
        return {"sent": sent, "reason": error}
    if sent:
        return {"sent": sent, "reason": ""}
    if strong and not real:
        return {"sent": 0, "reason": "Those alerts come from simulated prices, so they stay off Discord."}
    return {"sent": 0, "reason": "Nothing new. Every strong alert was already sent." if real else "No strong flow alerts right now."}


# ── Status ────────────────────────────────────────────────────────────────────

def heartbeat() -> dict:
    """What the bot last reported. `fresh` = its process is alive, `online` = connected with nothing in the way."""
    beat = store.get_setting(K_BEAT, default={})
    beat = {"at": 0, "name": "", "guilds": 0, "channels": [], "error": "", "note": "", "pid": None,
            **(beat if isinstance(beat, dict) else {})}
    beat["fresh"] = bool(beat["pid"]) and time.time() - beat["at"] < ONLINE_FOR
    beat["online"] = beat["fresh"] and not beat["error"]
    return beat


def _polling() -> bool:
    return time.time() - _rest["ok_at"] < 3 * POLL_EVERY


def _places(channels: list[dict]) -> str:
    return f"#{channels[0]['name']}" if len(channels) == 1 else counted(len(channels), "channel")


def _standing(token: str, ids: list[str], beat: dict, reading: list[dict]) -> tuple[str, str]:
    """(state, message). `waiting` always means it is your turn."""
    if not token:
        if webhook_url():
            return "saved", "Webhook saved, so you can post. Add a bot token to read your room."
        return "off", "Add a bot token to connect your server."
    trouble = beat["error"] if beat["fresh"] else _sup["error"]
    if beat["online"]:
        if not beat["guilds"]:
            return "waiting", "Add the bot to your server with the invite link."
        if not ids:
            return "waiting", "Choose the channels to read."
        return ("live", f"Reading {_places(reading)}. {beat['note']}".strip()) if reading else ("error", beat["note"] or CONNECTING)
    if _polling() and reading:
        return "live", f"Reading {_places(reading)} once a minute. {trouble if library() else NO_LIBRARY}".strip()
    if (trouble or _rest["error"]) not in ("", CONNECTING):
        return "error", trouble or _rest["error"]
    if not ids:
        return "waiting", "Choose the channels to read."
    return "saved", "Token saved. " + (CONNECTING if library() else "The first read starts in a few seconds.")


def status() -> dict:
    token, ids, beat = bot_token(), channel_ids(), heartbeat()
    named = {c["id"]: c for c in (beat["channels"] if beat["fresh"] and beat["channels"] else _rest["channels"].values())}
    reading = [named[i] for i in ids if i in named]
    state, message = _standing(token, ids, beat, reading)
    con = store.connect()
    try:
        counts = {r[0]: r[1:] for r in con.execute(
            "SELECT channel_id, SUM(ts >= ?), MAX(ts) FROM discord_messages GROUP BY channel_id", (time.time() - DAY,))}
    finally:
        con.close()
    return {
        "state": state, "message": message, "token": bool(token), "webhook": bool(webhook_url()),
        "channels": ids, "post_channel": post_channel(), "digests": digests_on(), "admins": admin_names(), "invite_url": invite_url(),
        "bot": {"online": beat["online"], "name": beat["name"], "last_seen": beat["at"] or None, "guilds": beat["guilds"],
                "channels": [{"id": c["id"], "name": c["name"], "guild": c["guild"],
                              "messages_24h": counts.get(c["id"], (0, None))[0],
                              "last_ts": counts.get(c["id"], (0, None))[1]} for c in reading]},
        "outbox": _outbox_status(),
    }


# ── Keeping the bot running, and reading without it ───────────────────────────

def _not_polled() -> dict:
    return {"at": 0.0, "ok_at": 0.0, "error": "", "channels": {}}


_rest: dict = _not_polled()
_sup: dict = {"thread": None, "proc": None, "token": "", "refused": "", "error": "", "fails": 0,
              "started": 0.0, "start_at": 0.0, "shared_at": 0.0}
_wake = threading.Event()
_start_lock = threading.Lock()


def library() -> bool:
    """True with discord.py 2.4 or newer. Asked again every time, so installing it needs no restart."""
    try:
        major, minor = metadata.version("discord.py").split(".")[:2]
        return (int(major), int(minor)) >= (2, 4)
    except (metadata.PackageNotFoundError, ValueError):
        return False


def start() -> None:
    """Keep Discord connected in the background for as long as this process lives."""
    with _start_lock:
        if _sup["thread"] and _sup["thread"].is_alive():
            return
        _sup["thread"] = threading.Thread(target=_supervise, daemon=True, name="central-discord")
        _sup["thread"].start()


def _supervise() -> None:
    while True:
        try:
            _tick(time.time())
        except Exception as e:
            print(f"[discord] supervisor: {type(e).__name__}")
        _wake.wait(2)
        _wake.clear()


def _tick(now: float) -> None:
    token, proc = bot_token(), _sup["proc"]
    if proc and proc.poll() is not None:
        _reap(proc.returncode, now)
    elif proc and token != _sup["token"]:
        _stop_bot()
    if not token:
        return
    if now - _sup["shared_at"] > 300:
        _sup["shared_at"] = now
        from engine.trading import watchlist
        store.set_setting(K_SYMBOLS, watchlist.active_symbols())
    beat = heartbeat()
    if token == _sup["refused"]:
        return
    if not _sup["proc"] and not beat["fresh"] and now >= _sup["start_at"] and library():
        _start_bot(token, now)
    # Read over REST until the bot does. A bot that just started gets half a minute to log in.
    reading = beat["fresh"] and beat["channels"]
    if not reading and not (_sup["proc"] and now - _sup["started"] < 30) and now - _rest["at"] >= POLL_EVERY:
        _poll(token, now)


def _python() -> str:
    """pythonw has no standard streams, and the bot listens on one. python.exe runs it, without a window."""
    plain = os.path.join(os.path.dirname(sys.executable), "python.exe")
    return plain if sys.executable.lower().endswith("pythonw.exe") and os.path.exists(plain) else sys.executable


def _start_bot(token: str, now: float) -> None:
    # The token is not passed along: command lines are visible to every program on the machine.
    quiet = None if sys.stdout else subprocess.DEVNULL       # there is no console under pythonw
    _sup.update(token=token, started=now)
    try:
        _sup["proc"] = subprocess.Popen(
            [_python(), BOT_SCRIPT, "--child"], stdin=subprocess.PIPE, stdout=quiet, stderr=quiet,
            cwd=os.path.dirname(os.path.abspath(store.DB_PATH)), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        print(f"[discord] could not start the bot: {type(e).__name__}")
        _back_off(now)


def _stop_bot() -> None:
    """Closing its stdin asks the bot to log out. It gets a few seconds to do so."""
    proc = _sup["proc"]
    proc.stdin.close()
    for give_up in (lambda: None, proc.terminate, proc.kill):
        give_up()
        try:
            proc.wait(6)
            break
        except subprocess.TimeoutExpired:
            continue
    _sup.update(proc=None, fails=0, start_at=0.0)
    _retire_beat()


def _reap(code: int, now: float) -> None:
    """The bot process ended by itself."""
    _sup["proc"] = None
    _retire_beat()
    if code == EXIT_REJECTED:
        _sup.update(refused=_sup["token"], error=REJECTED)
        return
    if now - _sup["started"] > 600:
        _sup["fails"] = 0
    _back_off(now)


def _back_off(now: float) -> None:
    wait = min(300, 5 * 2 ** min(_sup["fails"], 6))
    _sup.update(fails=_sup["fails"] + 1, start_at=now + wait, error="The bot stopped and will start again shortly.")
    print(f"[discord] the bot is down, next try in {wait} s")


def _retire_beat() -> None:
    """Our bot is gone, so its last heartbeat must not hold back the next one."""
    beat = store.get_setting(K_BEAT, default={})
    if isinstance(beat, dict):
        store.set_setting(K_BEAT, {**beat, "pid": None})


def _poll(token: str, now: float) -> None:
    """Read the chosen channels once."""
    _rest["at"] = now
    ids, trouble = channel_ids(), ""
    for cid in ids:
        problem = _poll_channel(token, cid)
        trouble = trouble or problem
        if problem in (REJECTED, UNREACHABLE):
            break
    _rest["error"] = trouble
    if trouble == REJECTED:
        _sup.update(refused=token, error=REJECTED)
    elif ids and not trouble:
        _rest["ok_at"] = now


def _poll_channel(token: str, cid: str) -> str:
    """Store the latest messages of one channel. Returns '' or what is in the way."""
    place = _rest["channels"].get(cid)
    if not place:
        code, info = _http("GET", f"{API}/channels/{cid}", token=token)
        if code != 200 or not isinstance(info, dict):
            return explain(code, info, cid)
        guild = _http("GET", f"{API}/guilds/{info.get('guild_id')}", token=token)[1]
        place = {"id": cid, "name": info.get("name") or cid, "guild": guild.get("name", "") if isinstance(guild, dict) else ""}
    rows: list[dict] = []
    # The first look goes back up to 200 messages or a day, later ones only need the newest.
    for _ in range(1 if cid in _rest["channels"] else 2):
        page = {"limit": 100, **({"before": rows[-1]["id"]} if rows else {})}
        code, found = _http("GET", f"{API}/channels/{cid}/messages", params=page, token=token)
        if code != 200 or not isinstance(found, list):
            return explain(code, found, cid)
        rows += found
        if len(found) < 100 or message_time(found[-1]["id"]) < time.time() - DAY:
            break
    _rest["channels"][cid] = place
    messages = [m for m in (from_api(r, cid, place["name"]) for r in rows) if m]
    if any(not m["content"] and not m["extras"] and not m["bot"] for m in messages):
        return INTENT             # nobody can send an empty message, so Discord is holding the text back
    ingest(*messages)
    reconcile(cid, place["name"], [r["id"] for r in rows])
    return ""
