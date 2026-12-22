"""
ElevenLabs text to speech for briefings and alerts.

The plan behind the key is small and shared with other work. So every line is
paid for once and kept on disk, a day never goes over its character limit, and
when ElevenLabs cannot speak the answer is one sentence that names the fix, and
the browser voice takes over.
"""
import base64
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import Future
from contextlib import suppress
from urllib.parse import quote

import requests

from engine import config
from engine.trading import clock, store

API = "https://api.elevenlabs.io"
OUTPUT_FORMAT = "mp3_44100_128"
# Sent with every line, so a change on the ElevenLabs website cannot leave old
# and new lines sounding different.
VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75}
VOICE_NAMES = {"onwK4e9ZLuTAKqWW03F9": "Daniel"}

K_KEY, K_CAP, K_USED = "__elevenlabs_api_key__", "__elevenlabs_daily_cap__", "__elevenlabs_used__"

CACHE_DIR = "voice_cache"
CACHE_LIMIT = 60 * 1024 * 1024
DAILY_CAP = 2000
MAX_CHARS = 600            # per line
TIMEOUT = (4, 15)          # seconds to connect, seconds to answer
GREETING = "La Central is online."

UNTIL_CHANGED = float("inf")   # wait for a new key, voice or model
AFTER_CREDITS, AFTER_TROUBLE, AFTER_BUSY = 1800, 60, 30

_lock = threading.RLock()
_jobs: dict = {}           # (account, line) -> Future of the thread already asking
_last = {"account": "", "reason": "", "until": 0.0}   # how the last request ended


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def _key() -> str:
    return str(store.get_setting(K_KEY) or config.ELEVENLABS_KEY or "").strip()


def _account(key: str) -> str:
    """Stands for one key, voice and model without holding the key itself."""
    return _digest(key, config.ELEVENLABS_VOICE_ID, config.ELEVENLABS_MODEL)


def _browser(reason: str) -> dict:
    return {"ok": False, "engine": "browser", "reason": reason}


def _spoken(audio: bytes, cached: bool) -> dict:
    return {"ok": True, "engine": "elevenlabs", "audio": base64.b64encode(audio).decode("ascii"),
            "mime": "audio/mpeg", "cached": cached}


# ── Daily limit ───────────────────────────────────────────────────────────────

def _today() -> str:
    return clock.to_et().date().isoformat()


def _cap() -> int:
    try:
        return max(0, int(store.get_setting(K_CAP, default=DAILY_CAP)))
    except (TypeError, ValueError):
        return DAILY_CAP


def _used() -> int:
    saved = store.get_setting(K_USED, default={})
    return int(saved.get("chars") or 0) if isinstance(saved, dict) and saved.get("day") == _today() else 0


def _count(chars: int) -> bool:
    """Add to today's count, or give characters back with a negative number."""
    return store.set_setting(K_USED, {"day": _today(), "chars": max(0, _used() + chars)})


def _cap_reached() -> str:
    return f"Today's limit of {_cap():,} characters is reached. ElevenLabs is back after midnight Eastern."


# ── Audio kept on disk ────────────────────────────────────────────────────────

def _is_mp3(data: bytes) -> bool:
    return data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)


def _path(name: str) -> str:
    return os.path.join(CACHE_DIR, name + ".mp3")


def _load(name: str) -> bytes | None:
    try:
        with open(_path(name), "rb") as f:
            audio = f.read()
    except OSError:
        return None
    with suppress(OSError):
        os.utime(_path(name))      # lines still in use are the last to be trimmed
    return audio if _is_mp3(audio) else None


def _keep(name: str, audio: bytes) -> None:
    """Goes through a temporary file, so a crash never leaves half a line behind."""
    tmp = ""
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=CACHE_DIR)
        with os.fdopen(fd, "wb") as f:
            f.write(audio)
        os.replace(tmp, _path(name))
        _trim()
    except OSError as e:
        print(f"[voice] could not keep a line on disk ({type(e).__name__}).")
        with suppress(OSError):
            os.remove(tmp)


def _trim() -> None:
    files = sorted((e.stat().st_mtime, e.stat().st_size, e.path) for e in os.scandir(CACHE_DIR) if e.is_file())
    total = sum(size for _, size, _ in files)
    for _, size, path in files:
        if total <= CACHE_LIMIT:
            return
        with suppress(OSError):
            os.remove(path)
            total -= size


# ── ElevenLabs ────────────────────────────────────────────────────────────────

BAD_KEY = ("ElevenLabs refused this key. Copy it again, or check your plan on the ElevenLabs website, "
           "then save it in Keys.")


def _refusal(resp) -> tuple[str, float]:
    """Why ElevenLabs said no, in plain words, and how many seconds to leave it alone."""
    code = resp.status_code
    try:
        detail = resp.json()["detail"]
        # Used-up credits and missing permissions can both arrive as a 401, so
        # the reason inside the answer counts before the status code.
        said = " ".join(str(detail.get(k) or "") for k in ("type", "code", "status"))
    except (ValueError, KeyError, TypeError, AttributeError):
        said = ""
    if "quota" in said or "credits" in said:
        return ("Your ElevenLabs credits are used up. Add more on the ElevenLabs website or wait for "
                "your plan to renew."), AFTER_CREDITS
    if code == 402:
        return ("ElevenLabs needs more credits or a paid plan for this voice. Check your plan on the "
                "ElevenLabs website."), AFTER_CREDITS
    if "permission" in said:
        return ("This ElevenLabs key may not use Text to Speech. Allow it for the key on the ElevenLabs "
                "website, then save the key again in Keys."), UNTIL_CHANGED
    if code in (401, 403):
        return BAD_KEY, UNTIL_CHANGED
    if code == 404 or "voice_not_found" in said:
        return ("ElevenLabs does not know the voice in ELEVENLABS_VOICE_ID. Correct it and start "
                "La Central again."), UNTIL_CHANGED
    if "model" in said:
        return ("ElevenLabs does not know the model in ELEVENLABS_MODEL. Correct it and start "
                "La Central again."), UNTIL_CHANGED
    if code == 429:
        asked = str(resp.headers.get("Retry-After") or "")
        wait = min(int(asked), 600) if asked.isdigit() else 0
        return ("ElevenLabs asked for a pause after too many requests. It gets another try "
                "shortly."), max(wait, AFTER_BUSY)
    if code in (400, 422):
        return f"ElevenLabs could not read this line ({code}).", 0
    return f"ElevenLabs has a problem on its side ({code}). It gets another try in a minute.", AFTER_TROUBLE


def _ended(account: str, reason: str = "", wait: float = 0) -> None:
    _last.update(account=account, reason=reason, until=time.monotonic() + wait)
    if reason:
        print(f"[voice] {reason}")


def _request(line: str, key: str, name: str) -> dict:
    """Ask ElevenLabs for one line, unless it asked us to stay away or the day is spent."""
    account = _account(key)
    with _lock:
        if _last["account"] == account and _last["reason"] and time.monotonic() < _last["until"]:
            return _browser(_last["reason"])
        if not re.fullmatch(r"[!-~]+", key):       # nothing an HTTP header can carry
            _ended(account, BAD_KEY, UNTIL_CHANGED)
            return _browser(BAD_KEY)
        if _used() + len(line) > _cap():
            return _browser(_cap_reached())
        # Counted before asking, so lines spoken at the same time cannot pass the limit together.
        if not _count(len(line)):
            return _browser("Today's character count could not be saved, so the browser voice reads this line.")
    try:
        resp = requests.post(
            f"{API}/v1/text-to-speech/{quote(config.ELEVENLABS_VOICE_ID, safe='')}",
            params={"output_format": OUTPUT_FORMAT},
            headers={"xi-api-key": key, "Accept": "audio/mpeg"},
            json={"text": line, "model_id": config.ELEVENLABS_MODEL, "voice_settings": VOICE_SETTINGS},
            timeout=TIMEOUT,
            allow_redirects=False,         # a redirect would carry the key to another host
        )
        reason, wait = ("", 0) if resp.status_code == 200 else _refusal(resp)
        if not reason and not _is_mp3(resp.content):
            reason, wait = "ElevenLabs answered without any sound. It gets another try in a minute.", AFTER_TROUBLE
        billed = resp.status_code == 200
    except requests.RequestException as e:
        resp = None
        reason, wait = "Could not reach ElevenLabs. Check your internet connection.", AFTER_BUSY
        billed = not isinstance(e, requests.ConnectionError)    # a late answer may still be charged
    with _lock:
        if not billed:
            _count(-len(line))
        if not reason or wait:
            _ended(account, reason, wait)
    if reason:
        return _browser(reason)
    _keep(name, resp.content)
    return _spoken(resp.content, cached=False)


def _speak(line: str, key: str, fresh: bool = False) -> dict:
    """One line, from disk when it was spoken before. Threads that want the same line share one request."""
    name = _digest(line, config.ELEVENLABS_VOICE_ID, config.ELEVENLABS_MODEL, OUTPUT_FORMAT, VOICE_SETTINGS)
    slot = (_account(key), name)
    with _lock:
        job = _jobs.get(slot)
        first = job is None
        if first:
            job = _jobs[slot] = Future()
    if not first:
        return job.result()
    out = _browser("The voice engine had a problem. The browser voice reads this line.")
    try:
        audio = None if fresh else _load(name)
        out = _spoken(audio, cached=True) if audio else _request(line, key, name)
    except Exception as e:
        print(f"[voice] {type(e).__name__}")       # the message itself could quote the key
    finally:
        with _lock:
            del _jobs[slot]
        job.set_result(out)
    return out


# ── What the rest of the app uses ─────────────────────────────────────────────

def synthesize(text: str) -> dict:
    """Audio for one line, or {"ok": False} with the reason the browser voice should read it."""
    line = " ".join(text.split()) if isinstance(text, str) else ""
    key = _key()
    if not line:
        return _browser("There is nothing to read.")
    if not key:
        return _browser("No ElevenLabs key is saved. Add one in Keys to use it.")
    if len(line) > MAX_CHARS:
        return _browser(f"Lines over {MAX_CHARS} characters use the browser voice.")
    return _speak(line, key)


def set_key(key: str) -> dict:
    """
    Save (or clear) the key, then prove it by speaking the greeting. A restricted
    key may allow text to speech and nothing else, so no other call is made.
    """
    store.set_setting(K_KEY, str(key or "").strip())
    with _lock:
        _last.update(account="", reason="", until=0.0)
    if _key():
        _speak(GREETING, _key(), fresh=True)       # a line from disk would prove nothing
    return status()


def status() -> dict:
    key, used, cap = _key(), _used(), _cap()
    name = VOICE_NAMES.get(config.ELEVENLABS_VOICE_ID, "Your ElevenLabs voice")
    with _lock:
        answered = _last["account"] == _account(key)
        reason = _last["reason"] if answered else ""
    if not key:
        state, message = "off", "Optional. Without it the browser voice speaks."
    elif reason:
        state, message = "error", reason
    else:
        state = "live" if answered else "saved"
        message = (_cap_reached() if used >= cap else
                   f"{name} speaks your briefings and alerts." if answered else
                   f"Key saved. {name} has not spoken since the app started.")
    return {"state": state, "message": message, "voice_id": config.ELEVENLABS_VOICE_ID, "voice_name": name,
            "model": config.ELEVENLABS_MODEL, "chars_today": used, "daily_cap": cap}
