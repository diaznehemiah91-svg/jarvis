"""
Market data layer: price, EMA and volume.

Data source priority:
  1. Webull OpenAPI  — batch quotes and real daily history (needs an App Key)
  2. Finnhub         — real-time quotes and analyst ratings (free key)
  3. yfinance        — daily history (if installed and reachable)
  4. Simulation      — invented prices so the screens are not empty

Every row records its source in `src`. Simulated rows are deleted for a ticker
the moment a real quote arrives, so real and invented prices never mix.
"""
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

try:
    import logging
    import yfinance as yf
    # Silence yfinance's noisy network-error logging — the fallback
    # handles unreachable/offline cases gracefully.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    YF_AVAILABLE = True
except ImportError:
    YF_AVAILABLE = False

from engine.trading import clock, store
from engine.trading import finnhub_client as finnhub
from engine.trading import webull_client as webull
from engine.trading.tickers import get_all_tickers, SECTOR_MAP, get_sector_for_ticker

DB_PATH = "jarvis.db"

LIVE_SOURCES = ("webull", "finnhub", "yfinance")
QUOTE_FRESH_SEC = 20   # Finnhub live quotes
YF_FRESH_SEC = 120     # yfinance (heavier history pull)


def _con() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, timeout=10)


# Latest quote per symbol for the tape, the widget and the bot:
# {SYMBOL: {price, chg_pct, prev_close, ext, ts, source, at}}
_board: dict = {}
K_BOARD = "central:board"      # a copy of the quotes for the Discord bot, which is its own process


def post_to_board(symbol: str, q: dict, source: str) -> None:
    price, prev = q.get("c"), q.get("pc")
    chg = q.get("chg_pct")
    if chg is None and price and prev:
        chg = (price - prev) / prev * 100
    _board[symbol.upper()] = {
        "price": price, "prev_close": prev, "chg_pct": round(chg, 2) if chg is not None else None,
        "ext": q.get("ext"), "ts": q.get("ts"), "source": source, "at": time.time(),
    }


def board(symbols: list[str]) -> dict:
    return {s: _board[s] for s in symbols if s in _board}


def ensure_quote(symbol: str) -> None:
    """Fetch one quote now for a symbol nobody is tracking, such as one typed in search."""
    symbol = symbol.upper()
    if symbol in _board or not live_source_configured():
        return
    if webull.is_configured():
        for sym, q in webull.get_snapshots([symbol]).items():
            post_to_board(sym, q, "webull")
            _upsert_today(sym, q, "webull")
        _backfill_history([symbol])
    if symbol not in _board and finnhub.is_configured():
        _pull_from_finnhub(symbol)


def live_source_configured() -> bool:
    """True when prices should come from a real feed, so nothing may be invented."""
    return finnhub.is_configured() or webull.is_configured()


# ── EMA helper ────────────────────────────────────────────────────────────────

def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2 / (period + 1)
    emas = [values[0]]
    for v in values[1:]:
        emas.append(v * k + emas[-1] * (1 - k))
    return emas


# ── Fetch & cache ─────────────────────────────────────────────────────────────

def _is_fresh(ticker: str, window: int) -> bool:
    con = _con()
    row = con.execute(
        "SELECT 1 FROM market_data WHERE ticker=? AND src!='sim' AND fetched_at >= datetime('now', ?) LIMIT 1",
        (ticker, f"-{window} seconds")).fetchone()
    con.close()
    return row is not None


def fetch_ticker_data(ticker: str, days: int = 30, live: bool = False) -> list[dict]:
    """
    Daily rows for a ticker, newest last.

    Only the background refresher passes live=True and touches the network.
    While it runs, dashboard requests read what is stored and return at once.
    """
    real = live_source_configured()
    if live or not _refresher_running():
        # Judge age by when the row was fetched, not by its date: before the
        # open, the newest real quote still belongs to the previous session.
        if not _is_fresh(ticker, QUOTE_FRESH_SEC if real else YF_FRESH_SEC):
            if finnhub.is_configured():
                _pull_from_finnhub(ticker)
            elif YF_AVAILABLE and not real:
                _pull_from_yfinance(ticker, days)

    rows = _load_from_db(ticker, days)

    # Simulation: only when no real feed is set up. With a key saved, a ticker
    # the feed cannot answer stays empty instead of showing a made-up price.
    if real:
        return [r for r in rows if r["src"] != "sim"]
    if not rows:
        _seed_synthetic(ticker, days)
        rows = _load_from_db(ticker, days)
    return rows


def _pull_from_finnhub(ticker: str) -> None:
    """Fetch a real-time quote and upsert it as today's market_data row.

    EMA is recomputed across the accumulated daily snapshots so the trend
    signal sharpens over time as the app runs each day.
    """
    q = finnhub.get_quote(ticker)
    if q:
        q = {**q, "ts": q.get("t"), "chg_pct": q.get("dp")}
        post_to_board(ticker, q, "finnhub")
        _upsert_today(ticker, q, "finnhub")


def _upsert_today(ticker: str, q: dict, source: str) -> None:
    """Store a live quote {c, o, h, l, pc?, v?, ts?} as its session's row and refresh the EMA."""
    try:
        close = float(q.get("c") or 0)
        if close <= 0:
            return
        open_ = float(q.get("o") or close)
        high = float(q.get("h") or close)
        low = float(q.get("l") or close)
        volume = int(q.get("v") or 0)
        prev_close = float(q.get("pc") or 0)
        day = clock.trade_date(q.get("ts") or None)

        con = _con()
        cur = con.cursor()
        cur.execute("DELETE FROM market_data WHERE ticker=? AND src='sim'", (ticker,))
        if prev_close > 0:
            # Yesterday's close comes with the quote; without it the day's change
            # could not be worked out until the app had run for two sessions.
            before = clock.previous_trading_day(day)
            cur.execute(
                "INSERT OR IGNORE INTO market_data (ticker, trade_date, open, high, low, close, volume, "
                "ema_21, volume_ratio, src) VALUES (?, ?, ?, ?, ?, ?, 0, ?, 1.0, ?)",
                (ticker, before, prev_close, prev_close, prev_close, prev_close, prev_close, source),
            )
        cur.execute(
            "SELECT close, volume FROM market_data WHERE ticker=? AND trade_date < ? ORDER BY trade_date",
            (ticker, day),
        )
        past = cur.fetchall()
        closes = [r[0] for r in past if r[0]] + [close]
        ema21 = _ema(closes, 21)[-1]
        vols = [r[1] for r in past if r[1]][-20:]
        # A partial session always looks quiet next to full days, so only call
        # volume unusual when it already beats the average.
        ratio = volume / (sum(vols) / len(vols)) if volume and len(vols) >= 5 else 1.0

        # Finnhub's free quote has no volume (0): keep the value already stored.
        cur.execute(
            """
            INSERT INTO market_data
                (ticker, trade_date, open, high, low, close, volume, ema_21, volume_ratio, src)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker, trade_date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, ema_21=excluded.ema_21, src=excluded.src,
                volume=CASE WHEN excluded.volume > 0 THEN excluded.volume ELSE market_data.volume END,
                volume_ratio=CASE WHEN excluded.volume > 0 THEN excluded.volume_ratio ELSE market_data.volume_ratio END,
                fetched_at=datetime('now')
            """,
            (ticker, day, round(open_, 4), round(high, 4), round(low, 4),
             round(close, 4), volume, round(ema21, 4), round(ratio, 2), source),
        )
        con.commit()
        con.close()
    except Exception as e:
        print(f"[market_data] {source} snapshot error for {ticker}: {e}")


def _store_history(ticker: str, bars: list[dict], source: str) -> None:
    """Replace a ticker's daily history with real bars {date, o, h, l, c, v}, oldest first."""
    if not bars:
        return
    ema21 = _ema([b["c"] for b in bars], 21)
    con = _con()
    cur = con.cursor()
    cur.execute("DELETE FROM market_data WHERE ticker=? AND src='sim'", (ticker,))
    for i, b in enumerate(bars):
        window = [x["v"] for x in bars[max(0, i - 20):i] if x["v"]]
        ratio = b["v"] / (sum(window) / len(window)) if b["v"] and len(window) >= 5 else 1.0
        cur.execute(
            """
            INSERT INTO market_data
                (ticker, trade_date, open, high, low, close, volume, ema_21, volume_ratio, src)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker, trade_date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
                volume=excluded.volume, ema_21=excluded.ema_21,
                volume_ratio=excluded.volume_ratio, src=excluded.src, fetched_at=datetime('now')
            """,
            (ticker, b["date"], b["o"], b["h"], b["l"], b["c"], b["v"], ema21[i], round(ratio, 2), source),
        )
    con.commit()
    con.close()


def _pull_from_yfinance(ticker: str, days: int) -> None:
    try:
        end = datetime.now()
        start = end - timedelta(days=days + 30)  # extra for EMA warmup
        # `end` is exclusive: push it to tomorrow so today's live bar is included.
        hist = yf.Ticker(ticker).history(start=start.strftime("%Y-%m-%d"),
                                         end=(end + timedelta(days=1)).strftime("%Y-%m-%d"))
        if hist.empty:
            return
        _store_history(ticker, [
            {"date": d.strftime("%Y-%m-%d"), "o": float(r["Open"]), "h": float(r["High"]),
             "l": float(r["Low"]), "c": float(r["Close"]), "v": int(r["Volume"])}
            for d, r in hist.iterrows()
        ], "yfinance")
    except Exception as e:
        print(f"[market_data] yfinance error for {ticker}: {e}")


# ── Simulation (only when no real feed is configured) ─────────────────────────

# Approximate price anchors so synthetic data looks realistic per name.
_PRICE_ANCHORS = {
    "NVDA": 135, "AMD": 165, "AVGO": 175, "INTC": 22, "ARM": 140,
    "SNPS": 480, "CDNS": 300, "TSM": 200, "ASML": 720,
    "AMAT": 175, "AMKR": 28, "ASX": 11, "MU": 105,
    "SMCI": 38, "DELL": 130, "HPE": 21, "VRT": 115, "ETN": 320,
    "MOD": 110, "ANET": 400, "CSCO": 58, "MRVL": 88, "CRDO": 65,
    "CIEN": 78, "NOK": 4.5, "CEG": 280, "NEE": 72, "GEV": 480,
    "VST": 165, "EMR": 120, "NVT": 72, "LIN": 460, "FCX": 42,
    "IONQ": 38, "RGTI": 14, "QBTS": 18, "ASTS": 32, "RDW": 18, "RKLB": 24,
    # Mega-cap platforms & software
    "AAPL": 230, "MSFT": 425, "GOOGL": 178, "AMZN": 205, "META": 580,
    "PLTR": 62, "CRM": 330, "NOW": 1000, "SNOW": 165, "ORCL": 185, "ADBE": 540,
    "TSLA": 340, "RIVN": 14,
    "^VIX": 16, "SPY": 595,
}


def _seed_synthetic(ticker: str, days: int) -> None:
    """Generate a deterministic-but-varied OHLCV series and cache it."""
    import random
    base = _PRICE_ANCHORS.get(ticker, 50)
    # Seed per ticker+date so values are stable within a day but differ daily
    seed = hash(ticker) ^ hash(datetime.now().strftime("%Y-%m-%d"))
    rng = random.Random(seed)

    n = days + 30
    drift = rng.uniform(-0.0025, 0.0040)        # gentle per-day trend
    vol = abs(base) * rng.uniform(0.012, 0.030)  # daily volatility

    price = base * rng.uniform(0.90, 1.0)
    closes, ohlc, volumes = [], [], []
    for _ in range(n):
        price = max(0.5, price * (1 + drift) + rng.gauss(0, vol / base))
        o = price * (1 + rng.uniform(-0.01, 0.01))
        h = max(o, price) * (1 + rng.uniform(0, 0.012))
        lo = min(o, price) * (1 - rng.uniform(0, 0.012))
        closes.append(price)
        ohlc.append((o, h, lo, price))
        base_vol = rng.randint(2_000_000, 40_000_000)
        # Occasional volume spike to feed whale/sweep detectors
        spike = rng.random() < 0.08
        volumes.append(int(base_vol * (rng.uniform(3, 6) if spike else 1)))

    ema21 = _ema(closes, 21)
    avg_vol = []
    for i in range(len(volumes)):
        w = volumes[max(0, i - 19): i + 1]
        avg_vol.append(sum(w) / len(w) if w else 1)

    end = datetime.now()
    con = _con()
    cur = con.cursor()
    for i in range(n):
        date = (end - timedelta(days=n - 1 - i)).strftime("%Y-%m-%d")
        o, h, lo, c = ohlc[i]
        vol_ratio = (volumes[i] / avg_vol[i]) if avg_vol[i] > 0 else 1.0
        cur.execute(
            """
            INSERT INTO market_data
                (ticker, trade_date, open, high, low, close, volume, ema_21, volume_ratio, src)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'sim')
            ON CONFLICT(ticker, trade_date) DO NOTHING
            """,
            (ticker, date, round(o, 2), round(h, 2), round(lo, 2),
             round(c, 2), volumes[i], round(ema21[i], 2), round(vol_ratio, 2)),
        )
    con.commit()
    con.close()


def _load_from_db(ticker: str, days: int) -> list[dict]:
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    con = _con()
    cur = con.cursor()
    cur.execute(
        """
        SELECT ticker, trade_date, open, high, low, close, volume, ema_21, volume_ratio, src
        FROM market_data
        WHERE ticker=? AND trade_date >= ?
        ORDER BY trade_date
        """,
        (ticker, cutoff),
    )
    rows = cur.fetchall()
    con.close()
    cols = ["ticker", "trade_date", "open", "high", "low", "close", "volume", "ema_21", "volume_ratio", "src"]
    return [dict(zip(cols, r)) for r in rows]


# ── Technical bias ────────────────────────────────────────────────────────────

def get_technical_bias(ticker: str) -> float:
    """
    Return a bias score in [-1, +1].
      +1  = price well above 21-EMA (strong uptrend)
       0  = at the EMA
      -1  = price well below 21-EMA (downtrend)

    When live data is active, this blends the price-vs-EMA trend with the
    Finnhub analyst recommendation trend so the signal is meaningful even
    before a long EMA history has accumulated.
    """
    rows = fetch_ticker_data(ticker, days=30)
    ema_bias = 0.0
    if rows:
        latest = rows[-1]
        close = latest.get("close") or 0
        ema = latest.get("ema_21") or close
        if ema:
            pct = (close - ema) / ema           # fraction above/below EMA
            ema_bias = max(-1.0, min(1.0, pct / 0.05))  # ±5% = extreme

    # Blend in analyst recommendations when the live feed is configured. Cached
    # only: the refresher keeps them warm so scoring never waits on the network.
    if finnhub.is_configured():
        ab = finnhub.analyst_bias(ticker, cached_only=True)
        if ab is not None:
            # Thin EMA history (few snapshots) → lean on analyst signal more.
            history_depth = len(rows)
            w_ema = min(history_depth / 21.0, 1.0) * 0.6
            w_analyst = 1.0 - w_ema
            return max(-1.0, min(1.0, ema_bias * w_ema + ab * w_analyst))

    return ema_bias


def get_sector_technical_bias(sector_key: str) -> float:
    """Average technical bias across all tickers in a sector."""
    tickers = SECTOR_MAP.get(sector_key, {}).get("tickers", [])
    if not tickers:
        return 0.0
    scores = [get_technical_bias(t) for t in tickers]
    return sum(scores) / len(scores)


def get_vix_level() -> float | None:
    """Latest VIX, or None when no connected feed carries it."""
    if webull.is_configured():
        v = webull.get_index("VIX")
        if v:
            return v
    if YF_AVAILABLE:
        rows = [r for r in _load_from_db("^VIX", 5) if r["src"] in LIVE_SOURCES]
        if not rows:
            _pull_from_yfinance("^VIX", 5)
            rows = [r for r in _load_from_db("^VIX", 5) if r["src"] in LIVE_SOURCES]
        if rows:
            return rows[-1].get("close")
    return None


# ── Where the prices on screen come from ──────────────────────────────────────

def data_status(max_age_min: int = 20) -> dict:
    """
    LIVE only when a real quote was stored in the last few minutes. A saved key
    that brings nothing back is reported as such, never as live.
    """
    con = _con()
    rows = con.execute(
        "SELECT src, COUNT(DISTINCT ticker), CAST(strftime('%s', MAX(fetched_at)) AS INTEGER) FROM market_data "
        "WHERE src IN ('webull','finnhub','yfinance') AND fetched_at >= datetime('now', ?) "
        "GROUP BY src ORDER BY 2 DESC", (f"-{max_age_min} minutes",)).fetchall()
    con.close()
    names = {"webull": "Webull", "finnhub": "Finnhub", "yfinance": "Yahoo"}
    out = {"finnhub": finnhub.status(), "webull": webull.status(), "tracked": len(get_all_tickers())}
    if rows:
        src, n, at = rows[0]
        return {**out, "mode": "LIVE", "provider": src, "label": names[src], "live_tickers": n, "last_quote_at": at}
    if live_source_configured():
        return {**out, "mode": "WAITING", "provider": None, "label": "No quotes yet", "live_tickers": 0, "last_quote_at": None}
    return {**out, "mode": "SIM", "provider": None, "label": "Simulated", "live_tickers": 0, "last_quote_at": None}


# ── Sector snapshot ───────────────────────────────────────────────────────────

def get_sector_snapshot(sector_key: str) -> dict:
    """Return latest price/volume data for all tickers in a sector."""
    info = SECTOR_MAP.get(sector_key, {})
    tickers = info.get("tickers", [])
    results = []
    for t in tickers:
        rows = fetch_ticker_data(t, days=5)
        if rows:
            latest = rows[-1]
            results.append({
                "ticker": t,
                "close": latest.get("close"),
                "ema_21": latest.get("ema_21"),
                "volume": latest.get("volume"),
                "volume_ratio": latest.get("volume_ratio"),
                "bias": get_technical_bias(t),
            })
    return {
        "sector_key": sector_key,
        "sector_name": info.get("name", sector_key),
        "layer": info.get("layer", ""),
        "tickers": results,
    }


def refresh_all_tickers(days: int = 30) -> dict:
    """Refresh your watchlist first, then every tracked ticker. Returns a summary."""
    from engine.trading import central_agent, watchlist
    tickers = list(dict.fromkeys(watchlist.active_symbols() + get_all_tickers() + ["SPY", "QQQ"] + central_agent.compared()))
    ok, failed = [], []
    # One batched Webull call refreshes most tickers at once; anything it misses
    # falls through to the per-ticker Finnhub/yfinance path below.
    if webull.is_configured():
        try:
            _backfill_history(tickers)
            for sym, q in webull.get_snapshots(tickers).items():
                post_to_board(sym, q, "webull")
                _upsert_today(sym, q, "webull")
        except Exception as e:
            print(f"[refresh] webull snapshot batch failed: {e}")
    for t in tickers:
        try:
            fetch_ticker_data(t, days, live=True)
            if finnhub.is_configured() and not t.startswith("^"):
                finnhub.get_recommendation(t)      # cached for 12 hours
            ok.append(t)
        except Exception as e:
            failed.append(t)
            print(f"[refresh] {t} failed: {e}")
    return {"refreshed": ok, "failed": failed}


_history_day: dict = {}


def _backfill_history(tickers: list[str]) -> None:
    """Load real daily bars once per session for tickers that do not have them yet."""
    day = clock.trade_date()
    todo = [t for t in tickers if _history_day.get(t) != day and not t.startswith("^")]
    for ticker, bars in (webull.get_daily_bars(todo) if todo else {}).items():
        _store_history(ticker, bars, "webull")
        _history_day[ticker] = day


# ── Background refresher ──────────────────────────────────────────────────────

_refresh_thread = [None]
_refresh_wake = threading.Event()


def _refresher_running() -> bool:
    t = _refresh_thread[0]
    return bool(t and t.is_alive())


def _refresh_loop(pause: float) -> None:
    while True:
        try:
            refresh_all_tickers(days=30)
            if _board:
                store.cache_set(K_BOARD, dict(_board))
        except Exception as e:
            print(f"[refresh] sweep failed: {e}")
        _refresh_wake.wait(pause)
        _refresh_wake.clear()


def start_background_refresh(pause: float = 10.0) -> None:
    """Keep every tracked ticker warm in the DB so dashboard calls never block on the network."""
    if _refresher_running():
        _refresh_wake.set()
        return
    t = threading.Thread(target=_refresh_loop, args=(pause,), daemon=True, name="central-refresh")
    _refresh_thread[0] = t
    t.start()
