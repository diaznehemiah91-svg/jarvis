"""
Webull OpenAPI client: quotes, watchlists, news, fear/greed and positions.

READ-ONLY. There is no code here that can place, change or cancel an order.

Written against Webull's official Python SDK (webull-openapi-python-sdk 3.1.3):
same hosts, same v3 paths, same HMAC-SHA256 request signature and the same
access-token handshake. The SDK itself is not used because its pinned
dependencies clash with the ones this project already runs on.

You need your own App Key and App Secret from Webull (OpenAPI Management on the
Webull website). Paste them in the Keys panel or set WEBULL_APP_KEY and
WEBULL_APP_SECRET. If Webull asks for a device check, the first call creates a
token that you approve once inside the Webull app; until then status() says so.
"""
import base64
import hashlib
import hmac
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

from engine import config
from engine.trading import clock, store

HOSTS = {
    "us": "api.webull.com", "hk": "api.webull.hk", "jp": "api.webull.co.jp",
    "sg": "api.webull.com.sg", "th": "api.webull.co.th", "au": "api.webull.com.au",
    "my": "api.webull.com.my", "uk": "api.webull-uk.com", "br": "api.webull.com",
    "mx": "api.webull.com", "za": "api.webull.com.au", "eu": "api.webull.eu",
}

SIGN_ALGORITHM = "HMAC-SHA256"
SIGN_VERSION = "1.0"
API_VERSION = "v3"

P_CONFIG = "/openapi/config"
P_TOKEN_CREATE = "/auth/tokens/create"
P_TOKEN_CHECK = "/auth/tokens/check"
P_SNAPSHOT = "/market-data/stocks/snapshots/list"
P_BARS = "/market-data/stocks/bars/list"
P_WATCHLISTS = "/market-data/watchlists/list"
P_WATCHLIST_ITEMS = "/market-data/watchlists/instruments/list"
P_STOCK_NEWS = "/market-data/news/stock-news/list"
P_NEWS_SEARCH = "/market-data/news/search/list"
P_FEAR_GREED = "/market-data/screeners/fear-greed-indexes/get"
P_ACCOUNTS = "/trading/accounts/list"
P_POSITIONS = "/trading/assets/positions/list"
P_BALANCE = "/trading/assets/balances/get"

K_KEY, K_SECRET = "__webull_app_key__", "__webull_app_secret__"
K_REGION, K_ACCOUNT, K_TOKEN = "__webull_region__", "__webull_account_id__", "__webull_token__"

TTL_ACCOUNTS = 3600
TTL_POSITIONS = 10
TTL_BALANCE = 15
TTL_WATCHLISTS = 300
TTL_NEWS = 300
TTL_FEAR_GREED = 900
SNAPSHOT_CHUNK = 100       # Webull's documented maximum per call
BARS_CHUNK = 20
TOKEN_CHECK_EVERY = 5      # seconds between "approved yet?" polls
TOKEN_CREATE_EVERY = 60    # never ask Webull for tokens in a tight loop
RETRY_AFTER = 30           # pause after a refused or unreachable handshake
LIVE_FOR = 15 * 60         # a feed is "live" only this long after a real quote
UNKNOWN_FOR = 24 * 3600

# Funds, for the calls that want to know (company news).
ETFS = {
    "SPY", "QQQ", "IWM", "DIA", "VTI", "VOO", "GLD", "SLV", "TLT", "HYG", "SMH", "SOXX", "SOXL",
    "SOXS", "TQQQ", "SQQQ", "XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLC", "XBI",
    "ARKK", "ARKG", "KWEB", "UVXY", "VXX", "VIXY", "QTUM", "IBIT", "ETHA", "BITO", "NVDL", "TSLL",
    "SPXL", "SPXS", "URA", "GDX", "EEM", "FXI", "USO", "UNG",
}

_lock = threading.RLock()
_cache: dict = {}
_state = {"error": None, "error_at": 0.0, "quote_at": 0.0, "ok_at": 0.0, "token_needed": None}
_token = {"value": "", "status": "", "loaded": False, "checked": 0.0, "created": 0.0}
_etf_seen: set = set()
_unknown: dict = {}        # symbols Webull rejected, with the time it did


# ── Credentials ───────────────────────────────────────────────────────────────

def _creds() -> tuple[str, str]:
    key = store.get_setting(K_KEY) or config.WEBULL_APP_KEY or ""
    secret = store.get_setting(K_SECRET) or config.WEBULL_APP_SECRET or ""
    return str(key).strip(), str(secret).strip()


def _region() -> str:
    r = str(store.get_setting(K_REGION) or config.WEBULL_REGION or "us").lower()
    return r if r in HOSTS else "us"


def _host() -> str:
    return HOSTS[_region()]


def has_credentials() -> bool:
    key, secret = _creds()
    return bool(key and secret)


def is_configured() -> bool:
    return REQUESTS_AVAILABLE and has_credentials()


def set_credentials(app_key: str = "", app_secret: str = "", region: str = "") -> dict:
    """Save (or clear) the App Key and Secret, then make one real call to test them."""
    key, secret = (app_key or "").strip(), (app_secret or "").strip()
    store.set_setting(K_KEY, key)
    store.set_setting(K_SECRET, secret)
    if region:
        store.set_setting(K_REGION, region.strip().lower())
    store.set_setting(K_TOKEN, "")
    with _lock:
        _cache.clear()
        _unknown.clear()
        _state.update(error=None, error_at=0.0, quote_at=0.0, ok_at=0.0, token_needed=None)
        _token.update(value="", status="", loaded=False, checked=0.0, created=0.0)
    if is_configured():
        get_snapshots(["AAPL"])
    return status()


# ── Signing ───────────────────────────────────────────────────────────────────

def compact(body) -> str:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def compute_signature(path: str, query: dict | None, body, app_key: str, app_secret: str,
                      host: str, timestamp: str, nonce: str) -> str:
    """Base64 HMAC-SHA256 over path, signing headers, query and a SHA-256 of the body."""
    params = {
        "x-app-key": app_key,
        "x-timestamp": timestamp,
        "x-signature-version": SIGN_VERSION,
        "x-signature-algorithm": SIGN_ALGORITHM,
        "x-signature-nonce": nonce,
        "host": host,
    }
    for k, v in (query or {}).items():
        params[k] = f"{params[k]}&{v}" if k in params else str(v)

    to_sign = path + "&" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    if body is not None:
        to_sign += "&" + hashlib.sha256(compact(body).encode("utf-8")).hexdigest().upper()

    encoded = quote(to_sign, safe="")
    digest = hmac.new((app_secret + "&").encode("utf-8"), encoded.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


# ── HTTP ──────────────────────────────────────────────────────────────────────

def _fail(message: str) -> None:
    _state["error"], _state["error_at"] = message, time.time()
    print(f"[webull] {message}")


def _http(method: str, path: str, query: dict | None = None, body=None, timeout: float = 10):
    """One signed request. Returns (status_code, json or None); status 0 = no connection."""
    app_key, app_secret = _creds()
    host = _host()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = str(uuid.uuid4())
    headers = {
        "x-app-key": app_key,
        "x-timestamp": timestamp,
        "x-signature-version": SIGN_VERSION,
        "x-signature-algorithm": SIGN_ALGORITHM,
        "x-signature-nonce": nonce,
        "x-signature": compute_signature(path, query, body, app_key, app_secret, host, timestamp, nonce),
        "x-version": API_VERSION,
        "Accept": "application/json",
    }
    if _token["value"] and path not in (P_CONFIG, P_TOKEN_CREATE, P_TOKEN_CHECK):
        headers["x-access-token"] = _token["value"]
    url = f"https://{host}{path}"
    if query:
        url += "?" + urlencode(query)
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = compact(body).encode("utf-8")
    try:
        resp = requests.request(method, url, headers=headers, data=data, timeout=timeout)
    except requests.RequestException as e:
        _fail(f"Could not reach {host} ({type(e).__name__}).")
        return 0, None
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    return resp.status_code, payload


def _reason(payload) -> str:
    if isinstance(payload, dict):
        for k in ("message", "msg", "error_msg", "error_code", "code"):
            if payload.get(k):
                return str(payload[k])[:200]
    return "no details given"


def _request(method: str, path: str, query: dict | None = None, body=None, timeout: float = 10,
             rejected: list | None = None):
    """
    Signed call with the token handshake in front. None on any failure.

    One unknown symbol makes Webull refuse a whole batch and name the culprits,
    as in "... does not exist in the category. [ABC, XYZ]". Pass `rejected` to
    collect those names so the caller can ask again without them.
    """
    if not is_configured() or not _token_ready():
        return None
    code, payload = _http(method, path, query, body, timeout)
    if code == 200:
        _state["error"], _state["ok_at"] = None, time.time()
        return payload
    if code == 401 and _token["value"]:
        # Token expired or was revoked: drop it so the next call starts a new one.
        _set_token("", "")
    if code:
        reason = _reason(payload)
        named = re.search(r"\[([^\]]+)\]", reason) if rejected is not None else None
        if named:
            rejected.extend(x.strip().upper() for x in named.group(1).split(",") if x.strip())
        else:
            _fail(f"Webull answered {code} on {path}: {reason}")
    return None


# ── Access token ──────────────────────────────────────────────────────────────

def _set_token(value: str, tstatus: str) -> None:
    _token.update(value=value or "", status=tstatus or "", loaded=True)
    store.set_setting(K_TOKEN, {"token": _token["value"], "status": _token["status"]})


def _token_ready() -> bool:
    """
    True when requests may go out. Never blocks: while the token waits for your
    tap in the Webull app this returns False and status() explains why.
    """
    with _lock:
        now = time.time()
        if _state["token_needed"] is None:
            if now - _token["checked"] < TOKEN_CHECK_EVERY:
                return False
            _token["checked"] = now
            code, cfg = _http("GET", P_CONFIG)
            if code != 200 or not isinstance(cfg, dict):
                if code:
                    _fail(f"Webull refused the key pair ({code}): {_reason(cfg)}")
                _token["checked"] = now + RETRY_AFTER - TOKEN_CHECK_EVERY
                return False
            _state["token_needed"] = bool(cfg.get("token_check_enabled", False))
            _token["checked"] = 0.0
        if not _state["token_needed"]:
            return True

        if not _token["loaded"]:
            saved = store.get_setting(K_TOKEN, default={})
            if isinstance(saved, dict):
                _token.update(value=saved.get("token") or "", status=saved.get("status") or "")
            _token["loaded"] = True

        if _token["status"] == "NORMAL" and _token["value"]:
            return True

        if _token["status"] == "PENDING" and _token["value"]:
            if now - _token["checked"] < TOKEN_CHECK_EVERY:
                return False
            _token["checked"] = now
            code, d = _http("POST", P_TOKEN_CHECK, body={"token": _token["value"]})
            if code == 200 and isinstance(d, dict) and d.get("status"):
                _set_token(d.get("token") or _token["value"], str(d["status"]))
                if _token["status"] in ("INVALID", "EXPIRED"):
                    _set_token("", "")
            return _token["status"] == "NORMAL"

        if now - _token["created"] < TOKEN_CREATE_EVERY:
            return False
        _token["created"] = now
        code, d = _http("POST", P_TOKEN_CREATE, body={"token": _token["value"]} if _token["value"] else {})
        if code != 200 or not isinstance(d, dict) or not d.get("token"):
            if code:
                _fail(f"Webull would not issue a token ({code}): {_reason(d)}")
            return False
        _set_token(str(d["token"]), str(d.get("status") or "PENDING"))
        return _token["status"] == "NORMAL"


# ── Parsing helpers ───────────────────────────────────────────────────────────

def _cached(key: str, ttl: float, fetch):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fetch()
    with _lock:
        # Remember a failure for a short while too, so a screen that polls does
        # not wait on a dead connection every time.
        _cache[key] = (now, value) if value is not None else (now - ttl + min(ttl, RETRY_AFTER), None)
    return value


def _rows(payload, *keys) -> list:
    """The list inside a response, whether bare or wrapped."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in keys + ("data", "items", "list"):
            v = payload.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                inner = _rows(v, *keys)
                if inner:
                    return inner
    return []


def _num(*vals):
    for v in vals:
        if v in (None, ""):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f:           # skip NaN
            return f
    return None


def _ms(v) -> float | None:
    n = _num(v)
    return n / 1000.0 if n else None


def _iso_ts(s) -> float:
    if not s:
        return 0.0
    s = str(s).replace("Z", "+00:00")
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]       # +0000 → +00:00 for Python 3.10
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return 0.0


# ── Quotes ────────────────────────────────────────────────────────────────────

def _parse_quote(q: dict) -> dict | None:
    close = _num(q.get("close"), q.get("price"))
    if not q.get("symbol") or not close:
        return None
    ratio = _num(q.get("change_ratio"))
    out = {
        "c": close,                               # regular-session price
        "o": _num(q.get("open")), "h": _num(q.get("high")), "l": _num(q.get("low")),
        "pc": _num(q.get("pre_close")),
        # Before the open this field counts pre-market shares while the prices
        # still belong to the last session.
        "v": _num(q.get("volume")) if q.get("trade_status") != "PRE" else None,
        "chg_pct": ratio * 100 if ratio is not None else None,
        "ts": _ms(q.get("last_trade_time")),
    }
    # Freshest print outside the regular session: overnight or pre/after hours.
    ext = []
    for price, pct, ts, name in (
        ("ovn_price", "ovn_change_ratio", "ovn_last_trade_time", "overnight"),
        ("extend_hour_last_price", "extend_hour_change_ratio", "extend_hour_last_trade_time", ""),
    ):
        p, t = _num(q.get(price)), _ms(q.get(ts))
        if p and t and t > (out["ts"] or 0):
            r = _num(q.get(pct))
            session = name or ("pre" if clock.to_et(t).hour < 12 else "post")
            ext.append((t, {"price": p, "chg_pct": r * 100 if r is not None else None, "session": session, "ts": t}))
    out["ext"] = max(ext, key=lambda e: e[0])[1] if ext else None
    return out


def _wb(symbol: str) -> str:
    """Share classes are written BRK.B or BRK-B elsewhere and 'BRK B' at Webull."""
    return re.sub(r"[.\-]", " ", symbol)


def _in_batches(symbols: list[str], size: int, ask) -> list:
    """
    Call ask(webull_symbols, rejected) per batch and join the rows. Symbols
    Webull does not know are dropped, remembered for a day, and the batch is
    asked again.
    """
    now, rows = time.time(), []
    todo = [s for s in symbols if now - _unknown.get(s, 0) > UNKNOWN_FOR]
    for i in range(0, len(todo), size):
        batch = {_wb(s): s for s in todo[i:i + size]}
        for _ in range(3):
            if not batch:
                break
            rejected: list = []
            found = ask(list(batch), rejected)
            for r in rejected:
                if r in batch:
                    _unknown[batch.pop(r)] = now
            if not rejected:
                rows += [(batch[str(r["symbol"]).upper()], r) for r in found
                         if isinstance(r, dict) and str(r.get("symbol") or "").upper() in batch]
                break
    return rows


def _snapshot_batch(symbols: list[str], category: str) -> dict:
    def ask(syms, rejected):
        return _rows(_request("GET", P_SNAPSHOT, {
            "symbols": ",".join(syms), "category": category,
            "extend_hour_required": "true", "overnight_required": "true"}, rejected=rejected), "snapshots", "quotes")
    out = {}
    for symbol, row in _in_batches(symbols, SNAPSHOT_CHUNK, ask):
        parsed = _parse_quote(row)
        if parsed:
            out[symbol] = parsed
    return out


def get_snapshots(symbols: list[str]) -> dict:
    """{SYMBOL: {c, o, h, l, pc, v, chg_pct, ts, ext}} for stocks and ETFs. Empty on failure."""
    syms = list(dict.fromkeys(s.upper() for s in symbols if s and not s.startswith("^")))
    if not syms or not is_configured():
        return {}
    # US_STOCK answers for funds as well; US_ETF is only asked for what it leaves out.
    etfs = [s for s in syms if s in _etf_seen]
    stocks = [s for s in syms if s not in etfs]
    out = _snapshot_batch(stocks, "US_STOCK") if stocks else {}
    if etfs:
        out.update(_snapshot_batch(etfs, "US_ETF"))
    if out:
        missing = [s for s in stocks if s not in out]
        if missing:
            found = _snapshot_batch(missing, "US_ETF")
            _etf_seen.update(found)
            out.update(found)
        _state["quote_at"] = time.time()
    return out


def get_index(symbol: str) -> float | None:
    """Last value of an index such as VIX."""
    data = _cached(f"index:{symbol}", 60, lambda: _request("GET", P_SNAPSHOT, {
        "symbols": symbol, "category": "US_INDEX",
        "extend_hour_required": "false", "overnight_required": "false"}))
    rows = _rows(data)
    return _num(rows[0].get("close"), rows[0].get("price")) if rows and isinstance(rows[0], dict) else None


def get_daily_bars(symbols: list[str], count: int = 60) -> dict:
    """{SYMBOL: [{date, o, h, l, c, v}, ...oldest first]} of real daily history."""
    if not is_configured():
        return {}

    def ask(syms, rejected):
        return _rows(_request("POST", P_BARS, body={
            "symbols": syms, "category": "US_STOCK", "timespan": "D", "count": str(count)}, rejected=rejected), "result")
    out: dict = {}
    for symbol, item in _in_batches([s for s in symbols if not s.startswith("^")], BARS_CHUNK, ask):
        rows = []
        for b in item.get("result") or []:
            c = _num(b.get("close"))
            if c and b.get("time"):
                rows.append({"date": str(b["time"])[:10], "o": _num(b.get("open")) or c,
                             "h": _num(b.get("high")) or c, "l": _num(b.get("low")) or c,
                             "c": c, "v": int(_num(b.get("volume")) or 0)})
        if rows:
            out[symbol] = sorted(rows, key=lambda r: r["date"])
    return out


# ── Watchlists ────────────────────────────────────────────────────────────────

def get_watchlists() -> list[dict]:
    data = _cached("watchlists", TTL_WATCHLISTS, lambda: _request("GET", P_WATCHLISTS))
    return [{"id": str(w["watchlist_id"]), "name": str(w.get("name") or "Watchlist")}
            for w in _rows(data, "watchlists") if isinstance(w, dict) and w.get("watchlist_id")]


def get_watchlist_symbols(watchlist_id: str) -> list[dict]:
    data = _cached(f"watchlist:{watchlist_id}", TTL_WATCHLISTS,
                   lambda: _request("GET", P_WATCHLIST_ITEMS, {"watchlist_id": watchlist_id}))
    return [{"symbol": str(i["symbol"]).upper(), "name": str(i.get("name") or "")}
            for i in _rows(data, "instruments") if isinstance(i, dict) and i.get("symbol")]


# ── News and market mood ──────────────────────────────────────────────────────

_SENT = {"POSITIVE": 1, "NEGATIVE": -1, "NEUTRAL": 0}


def _parse_news(n: dict) -> dict | None:
    if not isinstance(n, dict) or not n.get("title"):
        return None
    return {
        "id": "wb:" + str(n.get("news_id") or n["title"][:60]),
        "headline": str(n["title"]).strip(),
        "summary": str(n.get("summary") or "").strip(),
        "url": str(n.get("url") or ""),
        "source": str(n.get("source") or "Webull"),
        "ts": _iso_ts(n.get("publish_time")),
        "tickers": [str(s).upper() for s in (n.get("related_symbols") or [])],
        "tone": _SENT.get(str(n.get("sentiment") or "").upper()),     # None = Webull gave none
    }


def failed_since(ts: float) -> str:
    """What went wrong after a moment in time, or ''. An empty answer alone does not say."""
    return _state["error"] if _state["error"] and _state["error_at"] >= ts else ""


def get_stock_news(symbol: str) -> list[dict]:
    symbol = symbol.upper()
    cat = "US_ETF" if symbol in ETFS or symbol in _etf_seen else "US_STOCK"
    data = _cached(f"news:{symbol}", TTL_NEWS,
                   lambda: _request("GET", P_STOCK_NEWS, {"symbol": symbol, "category": cat}))
    return [x for x in map(_parse_news, _rows(data)) if x]


def search_news(keyword: str) -> list[dict]:
    data = _cached(f"search:{keyword.lower()}", TTL_NEWS,
                   lambda: _request("GET", P_NEWS_SEARCH, {"keyword": keyword[:100]}))
    return [x for x in map(_parse_news, _rows(data)) if x]


def get_fear_greed() -> dict | None:
    data = _cached("fear_greed", TTL_FEAR_GREED,
                   lambda: _request("GET", P_FEAR_GREED, {"category": "US_STOCK"}))
    cur = (data or {}).get("current") if isinstance(data, dict) else None
    index = _num((cur or {}).get("fear_greed_index"))
    if index is None:
        return None

    def at(k):
        return _num((data.get(k) or {}).get("fear_greed_index"))
    return {"index": index, "grade": cur.get("grade") or "", "date": cur.get("date") or "",
            "previous_day": at("previous_day"), "one_week_ago": at("one_week_ago"),
            "one_month_ago": at("one_month_ago")}


# ── Accounts and positions ────────────────────────────────────────────────────

def get_accounts() -> list[dict]:
    data = _cached("accounts", TTL_ACCOUNTS, lambda: _request("GET", P_ACCOUNTS))
    return [{"id": str(a["account_id"]), "label": str(a.get("account_label") or a.get("account_type") or "Account"),
             "class": str(a.get("account_class") or "")}
            for a in _rows(data, "accounts") if isinstance(a, dict) and a.get("account_id")]


# Webull lists special-purpose accounts too, and not in a useful order. Lead with
# the ones that hold stocks and options.
_ACCOUNT_ORDER = ("INDIVIDUAL_MARGIN", "INDIVIDUAL_CASH", "ROTH_IRA", "TRADITIONAL_IRA")


def _account_rank(a: dict) -> int:
    return _ACCOUNT_ORDER.index(a["class"]) if a["class"] in _ACCOUNT_ORDER else len(_ACCOUNT_ORDER)


def get_account_id() -> str | None:
    chosen = store.get_setting(K_ACCOUNT) or config.WEBULL_ACCOUNT_ID
    if chosen:
        return str(chosen).strip()
    accounts = sorted(get_accounts(), key=_account_rank)
    return accounts[0]["id"] if accounts else None


def set_account(account_id: str) -> dict:
    ids = {a["id"] for a in get_accounts()}
    if account_id and account_id not in ids:
        return {"error": "That account is not on this Webull login."}
    store.set_setting(K_ACCOUNT, account_id or "")
    return get_portfolio()


def _contract(p: dict) -> str:
    """'530 C 12/28' for a single option leg, 'n-leg SPREAD' for combinations."""
    legs = [l for l in (p.get("legs") or []) if isinstance(l, dict)]
    if str(p.get("instrument_type") or "").upper() != "OPTION" or not legs:
        return ""
    if len(legs) > 1:
        return f"{len(legs)}-leg {str(p.get('option_strategy') or 'spread').replace('_', ' ').lower()}"
    leg = legs[0]
    strike = _num(leg.get("option_exercise_price"))
    exp = str(leg.get("option_expire_date") or "")
    side = str(leg.get("option_type") or "")[:1].upper()
    return " ".join(x for x in (f"{strike:g}" if strike else "", side, f"{exp[5:7]}/{exp[8:10]}" if len(exp) >= 10 else "") if x)


def get_positions(account_id: str) -> list[dict]:
    data = _cached(f"positions:{account_id}", TTL_POSITIONS,
                   lambda: _request("GET", P_POSITIONS, {"account_id": account_id}))
    out = []
    for p in _rows(data, "holdings", "positions"):
        if not isinstance(p, dict) or not p.get("symbol"):
            continue
        out.append({
            "symbol": str(p["symbol"]).upper(),
            "type": str(p.get("instrument_type") or "").upper(),
            "contract": _contract(p),
            "qty": _num(p.get("quantity"), p.get("qty")),
            "avg_cost": _num(p.get("cost_price"), p.get("avg_cost")),
            "last": _num(p.get("last_price")),
            "market_value": _num(p.get("market_value")),
            "upl": _num(p.get("unrealized_profit_loss")),
            "upl_rate": _num(p.get("unrealized_profit_loss_rate")),
            "day_pl": _num(p.get("day_profit_loss")),
        })
    return out


def get_balance(account_id: str) -> dict:
    data = _cached(f"balance:{account_id}", TTL_BALANCE,
                   lambda: _request("GET", P_BALANCE, {"account_id": account_id}))
    if not isinstance(data, dict):
        return {}
    b = data.get("data") if isinstance(data.get("data"), dict) else data
    ccy = b.get("account_currency_assets")
    first = ccy[0] if isinstance(ccy, list) and ccy and isinstance(ccy[0], dict) else {}
    return {
        "total_asset": _num(b.get("total_net_liquidation_value"), first.get("net_liquidation_value")),
        "market_value": _num(b.get("total_market_value"), first.get("market_value")),
        "cash": _num(b.get("total_cash_balance"), first.get("cash_balance")),
        "buying_power": _num(first.get("overnight_buying_power"), first.get("day_buying_power"),
                             first.get("option_buying_power")),
        "unrealized_pl": _num(b.get("total_unrealized_profit_loss"), first.get("unrealized_profit_loss")),
        "day_pl": _num(b.get("total_day_profit_loss"), first.get("day_profit_loss")),
    }


def get_portfolio() -> dict:
    """Positions and balance of the selected account, plus the accounts to pick from."""
    base = {"configured": is_configured(), "region": _region(), "accounts": [], "positions": [], "balance": {},
            "updated_at": datetime.now().isoformat(timespec="seconds")}
    if not is_configured():
        return {**base, "message": "Add your Webull App Key and Secret in Keys to see your accounts here."}
    account_id = get_account_id()
    if not account_id:
        st = status()
        return {**base, "error": st["message"] if st["state"] != "live" else "No Webull account found."}
    accounts = get_accounts()
    label = next((a["label"] for a in accounts if a["id"] == account_id), "Account")
    return {**base,
            "accounts": [{"id": a["id"], "label": a["label"], "selected": a["id"] == account_id}
                         for a in sorted(accounts, key=_account_rank)],
            "account_label": label, "account_id_masked": "••••" + account_id[-4:],
            "positions": get_positions(account_id), "balance": get_balance(account_id),
            "error": _state["error"]}


# ── Status ────────────────────────────────────────────────────────────────────

def status() -> dict:
    """What the Keys panel shows. 'live' requires an actual recent quote, not just a key."""
    now = time.time()
    if not has_credentials():
        state, msg = "off", "Add a Webull App Key and Secret to use Webull quotes and watchlists."
    elif not REQUESTS_AVAILABLE:
        state, msg = "error", "The Python package 'requests' is missing. Run: pip install requests"
    elif _token["status"] == "PENDING":
        state, msg = "waiting", "Open the Webull app and approve the API login. This page picks it up by itself."
    elif _state["quote_at"] and now - _state["quote_at"] < LIVE_FOR:
        state, msg = "live", "Receiving Webull quotes."
    elif _state["error"]:
        state, msg = "error", _state["error"]
    else:
        state, msg = "saved", "Keys saved. No quote received yet."
    return {
        "provider": "webull", "configured": is_configured(), "state": state, "message": msg,
        "region": _region(), "last_quote_at": _state["quote_at"] or None, "last_error": _state["error"],
    }
