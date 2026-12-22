"""
Webull OpenAPI client — read-only.

Pulls accounts, positions, balance and batch quote snapshots. It never places,
changes or cancels orders.

Credentials come from the WEBULL_APP_KEY / WEBULL_APP_SECRET environment
variables. Request signing mirrors Webull's official Python SDK
(webull-inc/openapi-python-sdk, webullsdkcore/auth/composer/default_signature_composer.py).
"""
import base64
import hashlib
import hmac
import json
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

HOSTS = {"us": "api.webull.com", "hk": "api.webull.hk", "jp": "api.webull.co.jp"}

SIGN_ALGORITHM = "HMAC-SHA1"
SIGN_VERSION = "1.0"
API_VERSION = "v1"

TTL_ACCOUNTS = 3600
TTL_POSITIONS = 10
TTL_BALANCE = 15
SNAPSHOT_CHUNK = 20

_cache: dict = {}
_cache_lock = threading.Lock()
_last_error = [None]


def _creds() -> tuple[str, str]:
    return (config.WEBULL_APP_KEY or "").strip(), (config.WEBULL_APP_SECRET or "").strip()


def _host() -> str:
    return HOSTS.get((config.WEBULL_REGION or "us").lower(), HOSTS["us"])


def is_configured() -> bool:
    key, secret = _creds()
    return bool(key and secret) and REQUESTS_AVAILABLE


# ── Signing ───────────────────────────────────────────────────────────────────

def compute_signature(path: str, query: dict | None, body, app_key: str, app_secret: str,
                      host: str, timestamp: str, nonce: str) -> str:
    """Webull HMAC-SHA1 signature over path, signing headers, query and body MD5."""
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
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        to_sign += "&" + hashlib.md5(raw.encode("utf-8")).hexdigest().upper()

    encoded = quote(to_sign, safe="")
    digest = hmac.new((app_secret + "&").encode("utf-8"), encoded.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii").strip()


def _request(method: str, path: str, query: dict | None = None, body=None, timeout: float = 10):
    if not is_configured():
        return None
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
        "Accept-Encoding": "gzip",
    }
    url = f"https://{host}{path}"
    if query:
        url += "?" + urlencode(query)
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        resp = requests.request(method, url, headers=headers, data=data, timeout=timeout)
    except Exception as e:
        _last_error[0] = f"network error: {type(e).__name__}"
        print(f"[webull] {path} {_last_error[0]}")
        return None
    if resp.status_code != 200:
        try:
            detail = resp.json()
            msg = detail.get("message") or detail.get("msg") or detail.get("error_code") or ""
        except Exception:
            msg = resp.text[:200]
        _last_error[0] = f"HTTP {resp.status_code} on {path}: {msg}"
        print(f"[webull] {_last_error[0]}")
        return None
    _last_error[0] = None
    try:
        return resp.json()
    except Exception:
        return None


def _cached(key: str, ttl: float, fetch):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fetch()
    if value is not None:
        with _cache_lock:
            _cache[key] = (now, value)
    return value


def _unwrap_list(payload, *keys) -> list:
    """Webull wraps lists differently per endpoint; accept a bare list or common wrappers."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in keys + ("data", "items", "list", "result"):
            v = payload.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                inner = _unwrap_list(v, *keys)
                if inner:
                    return inner
    return []


def _num(*vals):
    for v in vals:
        if v in (None, ""):
            continue
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return None


# ── Account data ──────────────────────────────────────────────────────────────

def get_accounts() -> list:
    data = _cached("accounts", TTL_ACCOUNTS, lambda: _request("GET", "/openapi/account/list"))
    return _unwrap_list(data, "accounts", "account_list")


def get_account_id() -> str | None:
    if config.WEBULL_ACCOUNT_ID:
        return config.WEBULL_ACCOUNT_ID.strip()
    for a in get_accounts():
        aid = a.get("account_id") or a.get("accountId") or a.get("id")
        if aid:
            return str(aid)
    return None


def get_positions(account_id: str) -> list:
    data = _cached(f"positions:{account_id}", TTL_POSITIONS,
                   lambda: _request("GET", "/openapi/account/positions", {"account_id": account_id}))
    out = []
    for p in _unwrap_list(data, "holdings", "positions"):
        inst = p.get("instrument") or p.get("ticker") or {}
        symbol = p.get("symbol") or inst.get("symbol") or p.get("ticker_symbol")
        if not symbol:
            continue
        out.append({
            "symbol": symbol,
            "name": p.get("name") or inst.get("name") or "",
            "type": (p.get("instrument_type") or inst.get("instrument_type") or p.get("category") or "").upper(),
            "qty": _num(p.get("quantity"), p.get("qty"), p.get("position")),
            "avg_cost": _num(p.get("cost_price"), p.get("avg_cost"), p.get("average_cost"), p.get("unit_cost")),
            "last": _num(p.get("last_price"), p.get("price"), p.get("market_price")),
            "market_value": _num(p.get("market_value")),
            "upl": _num(p.get("unrealized_profit_loss"), p.get("unrealized_pl")),
            "upl_rate": _num(p.get("unrealized_profit_loss_rate"), p.get("unrealized_pl_rate")),
        })
    return out


def get_balance(account_id: str) -> dict:
    data = _cached(f"balance:{account_id}", TTL_BALANCE,
                   lambda: _request("GET", "/openapi/account/balance", {"account_id": account_id}))
    if not isinstance(data, dict):
        return {}
    b = data.get("data") if isinstance(data.get("data"), dict) else data
    ccy = (b.get("account_currency_assets") or b.get("currency_assets") or [{}])
    first = ccy[0] if isinstance(ccy, list) and ccy else {}
    return {
        "total_asset": _num(b.get("total_asset"), b.get("net_liquidation")),
        "market_value": _num(b.get("total_market_value"), first.get("market_value")),
        "cash": _num(b.get("total_cash_balance"), first.get("cash_balance"), b.get("cash_balance")),
        "buying_power": _num(b.get("buying_power"), first.get("buying_power")),
        "unrealized_pl": _num(b.get("total_unrealized_profit_loss"), b.get("unrealized_profit_loss")),
    }


def get_portfolio() -> dict:
    """Normalized positions + balance for the dashboard."""
    base = {"configured": is_configured(), "region": (config.WEBULL_REGION or "us").lower(),
            "updated_at": datetime.now().isoformat(timespec="seconds")}
    if not is_configured():
        return {**base, "positions": [], "balance": {},
                "message": "Set WEBULL_APP_KEY and WEBULL_APP_SECRET to connect Webull."}
    account_id = get_account_id()
    if not account_id:
        return {**base, "positions": [], "balance": {}, "error": _last_error[0] or "No Webull account found."}
    positions = get_positions(account_id)
    balance = get_balance(account_id)
    return {**base, "account_id_masked": "••••" + account_id[-4:], "positions": positions,
            "balance": balance, "error": _last_error[0]}


# ── Quotes ────────────────────────────────────────────────────────────────────

def get_snapshots(symbols: list[str], category: str = "US_STOCK") -> dict:
    """Batch quote snapshots → {SYMBOL: {c, o, h, l, pc, v}}. Empty dict on failure."""
    out = {}
    syms = [s for s in symbols if s and not s.startswith("^")]
    for i in range(0, len(syms), SNAPSHOT_CHUNK):
        chunk = syms[i:i + SNAPSHOT_CHUNK]
        data = _request("GET", "/market-data/snapshot", {"symbols": ",".join(chunk), "category": category})
        for q in _unwrap_list(data, "snapshots", "quotes"):
            sym = q.get("symbol")
            price = _num(q.get("price"), q.get("last_price"), q.get("close"), q.get("last"))
            if not sym or not price:
                continue
            out[sym] = {
                "c": price,
                "o": _num(q.get("open")),
                "h": _num(q.get("high")),
                "l": _num(q.get("low")),
                "pc": _num(q.get("pre_close"), q.get("prev_close")),
                "v": _num(q.get("volume")),
            }
    return out


def status() -> dict:
    return {
        "provider": "webull",
        "configured": is_configured(),
        "region": (config.WEBULL_REGION or "us").lower(),
        "host": _host(),
        "last_error": _last_error[0],
    }
