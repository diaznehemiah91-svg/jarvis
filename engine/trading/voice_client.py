"""ElevenLabs voice (stub, replaced by the full module)."""


def set_key(key: str) -> dict:
    return status()


def status() -> dict:
    return {"state": "off", "message": "Optional."}


def synthesize(text: str) -> dict:
    return {"ok": False, "engine": "browser", "reason": "No key."}
