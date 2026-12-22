"""
Shared settings and cache helpers on top of the api_cache table in jarvis.db.

Every key the user pastes into the Keys panel lands here, on their own machine.
Ages are measured in UTC epoch seconds so a cache entry expires on time in any
timezone.
"""
import json
import os
import sqlite3
import time

DB_PATH = "jarvis.db"

_TS = "__t"      # epoch seconds
_VAL = "__v"     # wrapped value


def connect() -> sqlite3.Connection:
    # The dashboard and the Discord bot are separate processes sharing this
    # file, so wait for the other one instead of failing on a busy database.
    return sqlite3.connect(DB_PATH, timeout=10)


def _read(key: str):
    try:
        con = connect()
        row = con.execute("SELECT payload FROM api_cache WHERE cache_key=?", (key,)).fetchone()
        con.close()
        return json.loads(row[0]) if row and row[0] is not None else None
    except (sqlite3.Error, ValueError):
        return None


def _write(key: str, value) -> bool:
    try:
        con = connect()
        with con:
            con.execute(
                "INSERT INTO api_cache (cache_key, payload, fetched_at) VALUES (?, ?, datetime('now')) "
                "ON CONFLICT(cache_key) DO UPDATE SET payload=excluded.payload, fetched_at=excluded.fetched_at",
                (key, json.dumps(value)),
            )
        con.close()
        return True
    except (sqlite3.Error, TypeError) as e:
        print(f"[store] could not save {key}: {type(e).__name__}")
        return False


# ── Settings (no expiry) ──────────────────────────────────────────────────────

def get_setting(key: str, env: str = "", default=""):
    """Value saved in the Keys panel, else the environment variable, else default."""
    val = _read(key)
    if val not in (None, ""):
        return val
    return os.environ.get(env, "").strip() if env and os.environ.get(env, "").strip() else default


def set_setting(key: str, value) -> bool:
    return _write(key, value)


# ── Cache (with expiry) ───────────────────────────────────────────────────────

def cache_get(key: str, ttl: float):
    box = _read(key)
    if not isinstance(box, dict) or _TS not in box:
        return None
    age = time.time() - float(box[_TS])
    return box.get(_VAL) if 0 <= age <= ttl else None


def cache_set(key: str, value) -> None:
    _write(key, {_TS: time.time(), _VAL: value})


def cache_clear(prefix: str) -> None:
    try:
        con = connect()
        with con:
            con.execute("DELETE FROM api_cache WHERE cache_key LIKE ?", (prefix + "%",))
        con.close()
    except sqlite3.Error:
        pass
