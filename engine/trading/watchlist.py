"""
Your watchlist: either one of your Webull lists or symbols you typed in Keys.

Stored in jarvis.db on this machine only. Nothing here is part of the project
files, so your symbols never end up in the public repository.
"""
import re

from engine.trading import store

K_SYMBOLS, K_LIST = "__watch_symbols__", "__watch_webull_list__"
MAX_SYMBOLS = 200

DEFAULT = ["SPY", "QQQ", "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AMD", "AVGO", "PLTR"]

_SYMBOL = re.compile(r"[A-Za-z][A-Za-z0-9]{0,5}(?:[.\-][A-Za-z]{1,2})?")


def parse(text: str) -> list[str]:
    """Symbols from pasted text: commas, spaces, new lines and $ signs all work."""
    found = [m.group(0).upper() for m in re.finditer(rf"(?<![A-Za-z0-9.]){_SYMBOL.pattern}(?![A-Za-z0-9])", text or "")]
    return list(dict.fromkeys(found))[:MAX_SYMBOLS]


def _webull_lists() -> list[dict]:
    from engine.trading import webull_client as wb
    return wb.get_watchlists() if wb.is_configured() else []


def choices() -> dict:
    """Every list you can switch to, and which one is active."""
    typed = store.get_setting(K_SYMBOLS, default=[]) or []
    lists = _webull_lists()
    chosen = store.get_setting(K_LIST)
    if chosen and not any(l["id"] == chosen for l in lists):
        chosen = ""
    if not chosen and not typed and lists:
        # Prefer a list you already made for a widget, else the first one.
        chosen = next((l["id"] for l in lists if "widget" in l["name"].lower()), lists[0]["id"])
    out = [{"id": l["id"], "name": l["name"], "from": "webull"} for l in lists]
    if typed:
        out.insert(0, {"id": "typed", "name": "My symbols", "from": "typed"})
    if not out:
        out = [{"id": "default", "name": "Starter list", "from": "default"}]
    active = chosen or out[0]["id"]
    return {"lists": out, "active": active, "name": next(o["name"] for o in out if o["id"] == active)}


def active() -> list[dict]:
    """[{symbol, name}] of the active list."""
    c = choices()
    if c["active"] == "typed":
        return [{"symbol": s, "name": ""} for s in store.get_setting(K_SYMBOLS, default=[])]
    if c["active"] != "default":
        from engine.trading import webull_client as wb
        rows = wb.get_watchlist_symbols(c["active"])
        if rows:
            return rows[:MAX_SYMBOLS]
    return [{"symbol": s, "name": ""} for s in DEFAULT]


def active_symbols() -> list[str]:
    return [r["symbol"] for r in active()]


def set_symbols(text: str) -> dict:
    symbols = parse(text)
    store.set_setting(K_SYMBOLS, symbols)
    store.set_setting(K_LIST, "")
    return {**choices(), "count": len(symbols)}


def set_list(list_id: str) -> dict:
    store.set_setting(K_LIST, "" if list_id in ("typed", "default") else (list_id or ""))
    return choices()


def quotes() -> dict:
    """The active list with its latest quotes. Symbols without one carry price None."""
    from engine.trading import clock, market_data
    rows = active()
    seen = market_data.board([r["symbol"] for r in rows])
    out = [{"symbol": r["symbol"], "name": r["name"],
            **(seen.get(r["symbol"]) or {"price": None, "chg_pct": None, "prev_close": None,
                                         "ext": None, "ts": None, "source": None, "at": None})}
           for r in rows]
    priced = [q for q in out if q["price"]]
    return {**choices(), "quotes": out, "priced": len(priced),
            "as_of": max((q["at"] for q in priced), default=None),
            "source": priced[0]["source"] if priced else None,
            "clock": clock.market_clock()}
