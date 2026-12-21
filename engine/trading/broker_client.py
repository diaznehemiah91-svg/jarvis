"""
Broker quote client — live quotes from Webull and Robinhood.

JARVIS already supports Finnhub (free tier) for quotes. This module adds two
retail-broker feeds so the dashboard can run on the same data the user watches
in their own app:

  • Webull    — 100%% FREE, keyless. Uses Webull's public quote gateway
                (quotes-gw.webullfintech.com). No account, token, or login.
                Returns price + OHLC + volume + prev-close.
  • Robinhood — optional, requires the user's own login (username / password,
                and a TOTP MFA secret if 2FA is on). Uses the `robin_stocks`
                package. Returns price + prev-close (no intraday OHLC/volume).

Design mirrors finnhub_client:
  • get_quote(ticker)  -> {c, o, h, l, pc, v, source}   (finnhub-compatible keys)
  • get_snapshots(...)  -> {ticker: quote}  batch (Webull does up to ~100/call)
  • is_configured()     -> True when an active provider can serve quotes
  • status()            -> dict for the SIM/LIVE badge
  • set_provider(), set_robinhood_credentials()  — runtime config via Settings

Everything degrades gracefully: any failure returns None so market_data falls
back to Finnhub → yfinance → synthetic. No credential is ever hardcoded; the
Robinhood login is read from the local SQLite settings table or env vars only.
"""
import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

from engine.config import (
    QUOTE_PROVIDER as CFG_PROVIDER,
    ROBINHOOD_USERNAME,
    ROBINHOOD_PASSWORD,
    ROBINHOOD_MFA_SECRET,
)

DB_PATH = "jarvis.db"

# Settings keys persisted in the api_cache table (survive restarts).
_PROVIDER_KEY = "__quote_provider__"          # auto|webull|robinhood|finnhub|off
_RH_CREDS_KEY = "__robinhood_creds__"         # {username,password,mfa_secret}
_WB_DID_KEY = "__webull_did__"                # stable device id for Webull
_WB_TID_PREFIX = "__wb_tid__"                 # cached ticker→tickerId

# Webull public quote gateway (no auth required for US equity quotes).
WB_BASE = "https://quotes-gw.webullfintech.com"
WB_TTL_TICKERID = 30 * 24 * 3600              # tickerId almost never changes
_WB_HEADERS_BASE = {
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "os": "web",
    "osv": "Windows NT 10.0; Win64; x64",
    "app": "global",
    "ver": "4.9.0",
}

_WB_THROTTLE = 0.35
_wb_last = [0.0]


# ── tiny SQLite settings store ────────────────────────────────────────────────

def _con():
    return sqlite3.connect(DB_PATH)


def _store_get(key: str):
    try:
        con = _con()
        cur = con.cursor()
        cur.execute("SELECT payload FROM api_cache WHERE cache_key=?", (key,))
        row = cur.fetchone()
        con.close()
        if row and row[0]:
            return json.loads(row[0])
    except Exception:
        pass
    return None


def _store_get_fresh(key: str, ttl: int):
    try:
        con = _con()
        cur = con.cursor()
        cur.execute("SELECT payload, fetched_at FROM api_cache WHERE cache_key=?", (key,))
        row = cur.fetchone()
        con.close()
        if not row:
            return None
        payload, fetched_at = row
        if datetime.now() - datetime.fromisoformat(fetched_at) > timedelta(seconds=ttl):
            return None
        return json.loads(payload)
    except Exception:
        return None


def _store_set(key: str, value) -> None:
    try:
        con = _con()
        cur = con.cursor()
        cur.execute(
            """
            INSERT INTO api_cache (cache_key, payload, fetched_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(cache_key) DO UPDATE SET
                payload=excluded.payload, fetched_at=datetime('now')
            """,
            (key, json.dumps(value)),
        )
        con.commit()
        con.close()
    except Exception:
        pass


# ── provider selection ─────────────────────────────────────────────────────────

def _provider_pref() -> str:
    """auto | webull | robinhood | finnhub | off  (persisted → env default)."""
    p = _store_get(_PROVIDER_KEY)
    if p in ("auto", "webull", "robinhood", "finnhub", "off"):
        return p
    return (CFG_PROVIDER or "auto").strip().lower()


def set_provider(name: str) -> dict:
    name = (name or "auto").strip().lower()
    if name not in ("auto", "webull", "robinhood", "finnhub", "off"):
        name = "auto"
    _store_set(_PROVIDER_KEY, name)
    return status()


def active_provider() -> str | None:
    """Which broker feed will actually be used for quotes right now."""
    pref = _provider_pref()
    if pref == "off":
        return None
    if pref == "finnhub":
        return None  # defer to finnhub_client (handled by market_data)
    if pref == "webull":
        return "webull" if REQUESTS_AVAILABLE else None
    if pref == "robinhood":
        return "robinhood" if _robinhood_ready() else None
    # auto: prefer the free keyless Webull feed, then Robinhood if logged in.
    if REQUESTS_AVAILABLE:
        return "webull"
    if _robinhood_ready():
        return "robinhood"
    return None


def is_configured() -> bool:
    return active_provider() is not None


# ═══════════════════════════════════════════════════════════════════════════════
#  WEBULL  (free, keyless public quote gateway)
# ═══════════════════════════════════════════════════════════════════════════════

def _wb_did() -> str:
    did = _store_get(_WB_DID_KEY)
    if not did:
        did = uuid.uuid4().hex  # 32-char device id; Webull only needs it present
        _store_set(_WB_DID_KEY, did)
    return did


def _wb_headers() -> dict:
    h = dict(_WB_HEADERS_BASE)
    h["did"] = _wb_did()
    h["reqid"] = uuid.uuid4().hex
    return h


def _wb_throttle():
    dt = time.time() - _wb_last[0]
    if dt < _WB_THROTTLE:
        time.sleep(_WB_THROTTLE - dt)
    _wb_last[0] = time.time()


def _wb_ticker_id(symbol: str) -> str | None:
    """Resolve a symbol to Webull's internal tickerId (cached ~30 days)."""
    symbol = symbol.upper()
    cached = _store_get_fresh(_WB_TID_PREFIX + symbol, WB_TTL_TICKERID)
    if cached:
        return str(cached)
    try:
        _wb_throttle()
        r = requests.get(
            f"{WB_BASE}/api/search/pc/tickers",
            params={"keyword": symbol, "regionId": "6", "pageIndex": "1", "pageSize": "20"},
            headers=_wb_headers(), timeout=10,
        )
        if r.status_code != 200:
            return None
        data = r.json() or {}
        for item in data.get("data", []):
            # Match exact US-listed common stock/ETF symbol.
            if str(item.get("disSymbol") or item.get("symbol") or "").upper() == symbol:
                tid = str(item.get("tickerId") or "")
                if tid:
                    _store_set(_WB_TID_PREFIX + symbol, tid)
                    return tid
    except Exception as e:
        print(f"[webull] tickerId lookup failed for {symbol}: {e}")
    return None


def _wb_num(v):
    try:
        if v in (None, ""):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _wb_parse(d: dict, symbol: str) -> dict | None:
    """Normalize a Webull quote/snapshot record into finnhub-style keys."""
    close = _wb_num(d.get("close") or d.get("price"))
    if close is None or close <= 0:
        return None
    pc = _wb_num(d.get("preClose") or d.get("pre_close"))
    o = _wb_num(d.get("open")) or close
    h = _wb_num(d.get("high")) or close
    lo = _wb_num(d.get("low")) or close
    vol = _wb_num(d.get("volume")) or 0
    return {
        "c": close,
        "o": o,
        "h": h,
        "l": lo,
        "pc": pc if pc else close,
        "v": int(vol),
        "symbol": symbol.upper(),
        "source": "webull",
    }


def _wb_quote(symbol: str) -> dict | None:
    tid = _wb_ticker_id(symbol)
    if not tid:
        return None
    try:
        _wb_throttle()
        r = requests.get(
            f"{WB_BASE}/api/stock/tickerRealTime/getQuote",
            params={"tickerId": tid, "includeSecu": "1", "includeQuote": "1", "more": "1"},
            headers=_wb_headers(), timeout=10,
        )
        if r.status_code != 200:
            return None
        return _wb_parse(r.json() or {}, symbol)
    except Exception as e:
        print(f"[webull] quote failed for {symbol}: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
#  ROBINHOOD  (optional, requires the user's own login)
# ═══════════════════════════════════════════════════════════════════════════════

_rh_logged_in = [False]


def _rh_creds() -> dict:
    saved = _store_get(_RH_CREDS_KEY) or {}
    return {
        "username": (saved.get("username") or ROBINHOOD_USERNAME or "").strip(),
        "password": (saved.get("password") or ROBINHOOD_PASSWORD or "").strip(),
        "mfa_secret": (saved.get("mfa_secret") or ROBINHOOD_MFA_SECRET or "").strip(),
    }


def _robinhood_ready() -> bool:
    c = _rh_creds()
    if not (c["username"] and c["password"]):
        return False
    try:
        import robin_stocks.robinhood  # noqa: F401
        return True
    except Exception:
        return False


def set_robinhood_credentials(username: str, password: str, mfa_secret: str = "") -> dict:
    """Save Robinhood login locally (SQLite) and attempt a login to validate."""
    creds = {
        "username": (username or "").strip(),
        "password": (password or "").strip(),
        "mfa_secret": (mfa_secret or "").strip(),
    }
    if not creds["username"] and not creds["password"]:
        _store_set(_RH_CREDS_KEY, {})     # clear
        _rh_logged_in[0] = False
        return status()
    _store_set(_RH_CREDS_KEY, creds)
    _rh_logged_in[0] = False
    st = status()
    ok, msg = _rh_login()
    st["valid"] = ok
    if msg:
        st["message"] = msg
    return st


def _rh_login() -> tuple[bool, str]:
    if _rh_logged_in[0]:
        return True, ""
    c = _rh_creds()
    if not (c["username"] and c["password"]):
        return False, "No Robinhood credentials saved."
    try:
        import robin_stocks.robinhood as rh
    except Exception:
        return False, "robin_stocks not installed (pip install robin_stocks pyotp)."
    try:
        mfa_code = None
        if c["mfa_secret"]:
            try:
                import pyotp
                mfa_code = pyotp.TOTP(c["mfa_secret"]).now()
            except Exception:
                return False, "MFA secret set but pyotp missing (pip install pyotp)."
        rh.login(c["username"], c["password"], mfa_code=mfa_code, store_session=True)
        _rh_logged_in[0] = True
        return True, "Robinhood login OK."
    except Exception as e:
        _rh_logged_in[0] = False
        return False, f"Robinhood login failed: {e}"


def _rh_quotes(symbols: list[str]) -> dict:
    out = {}
    ok, _ = _rh_login()
    if not ok:
        return out
    try:
        import robin_stocks.robinhood as rh
        data = rh.stocks.get_quotes(symbols) or []
        for rec in data:
            if not rec:
                continue
            sym = (rec.get("symbol") or "").upper()
            c = _wb_num(rec.get("last_extended_hours_trade_price")) or _wb_num(rec.get("last_trade_price"))
            pc = _wb_num(rec.get("adjusted_previous_close")) or _wb_num(rec.get("previous_close"))
            if not c or c <= 0:
                continue
            out[sym] = {
                "c": c, "o": c, "h": c, "l": c,
                "pc": pc if pc else c, "v": 0,
                "symbol": sym, "source": "robinhood",
            }
    except Exception as e:
        print(f"[robinhood] quote failed: {e}")
    return out


# ═══════════════════════════════════════════════════════════════════════════════
#  Public interface (provider-agnostic)
# ═══════════════════════════════════════════════════════════════════════════════

def get_quote(ticker: str) -> dict | None:
    """Single real-time quote via the active broker. finnhub-compatible keys."""
    prov = active_provider()
    if prov == "webull":
        return _wb_quote(ticker)
    if prov == "robinhood":
        return _rh_quotes([ticker]).get(ticker.upper())
    return None


def get_snapshots(tickers: list[str]) -> dict:
    """Batch quotes: {TICKER: quote}. Robinhood batches natively; Webull loops."""
    prov = active_provider()
    if not prov:
        return {}
    if prov == "robinhood":
        return _rh_quotes([t.upper() for t in tickers])
    # webull: no public multi-symbol endpoint that's reliable keyless → loop.
    out = {}
    for t in tickers:
        q = _wb_quote(t)
        if q:
            out[t.upper()] = q
    return out


def status() -> dict:
    prov = active_provider()
    label = {
        "webull": "LIVE · WEBULL",
        "robinhood": "LIVE · ROBINHOOD",
    }.get(prov)
    return {
        "provider": prov or "none",
        "preference": _provider_pref(),
        "configured": prov is not None,
        "requests_available": REQUESTS_AVAILABLE,
        "robinhood_ready": _robinhood_ready(),
        "mode": "LIVE" if prov else "SIM",
        "label": label,
    }
