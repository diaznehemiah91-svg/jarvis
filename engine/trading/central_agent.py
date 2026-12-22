"""LA CENTRAL SRT agent (stub, replaced by the full module)."""


def start() -> None:
    pass


def request_pass() -> dict:
    return get_state()


def get_state() -> dict:
    return {"generated_at": None, "running": False, "next_at": None, "interval_min": 10, "status": "starting",
            "message": "", "sources": [], "news": None, "room": None, "compare": None, "fear_greed": None,
            "tickers": [], "headlines": [], "history": [], "read": None}
