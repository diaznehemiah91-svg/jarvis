"""
US market clock: Eastern time, sessions, holidays and early closes.

Worked out by rule, with no timezone database, because Python on Windows does
not ship one.
"""
import time
from datetime import date, datetime, timedelta, timezone

PRE, OPEN, CLOSE, POST_END, OVERNIGHT = 4 * 60, 9 * 60 + 30, 16 * 60, 20 * 60, 20 * 60
EARLY_CLOSE, EARLY_POST_END = 13 * 60, 17 * 60


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th weekday (Mon=0) of a month; n=-1 means the last one."""
    if n > 0:
        d = date(year, month, 1)
        return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    d = (date(year, month + 1, 1) if month < 12 else date(year + 1, 1, 1)) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _observed(d: date) -> date:
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def holidays(year: int) -> dict[date, str]:
    """NYSE full-day closures."""
    new_year = date(year, 1, 1)
    out = {
        _nth_weekday(year, 1, 0, 3): "Martin Luther King Jr. Day",
        _nth_weekday(year, 2, 0, 3): "Presidents' Day",
        _easter(year) - timedelta(days=2): "Good Friday",
        _nth_weekday(year, 5, 0, -1): "Memorial Day",
        _observed(date(year, 6, 19)): "Juneteenth",
        _observed(date(year, 7, 4)): "Independence Day",
        _nth_weekday(year, 9, 0, 1): "Labor Day",
        _nth_weekday(year, 11, 3, 4): "Thanksgiving",
        _observed(date(year, 12, 25)): "Christmas",
    }
    if new_year.weekday() != 5:          # a Saturday New Year is not moved to Friday
        out[_observed(new_year)] = "New Year's Day"
    return out


def early_close(d: date) -> str:
    """Reason for a 1:00 PM close, or ''."""
    if d.weekday() > 4 or d in holidays(d.year):
        return ""
    if d == _nth_weekday(d.year, 11, 3, 4) + timedelta(days=1):
        return "Day after Thanksgiving"
    if (d.month, d.day) == (12, 24):
        return "Christmas Eve"
    if (d.month, d.day) == (7, 3):
        return "Independence Day eve"
    return ""


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def _is_dst(naive_utc: datetime) -> bool:
    y = naive_utc.year
    start = datetime.combine(_nth_weekday(y, 3, 6, 2), datetime.min.time()) + timedelta(hours=7)   # 2 AM EST
    end = datetime.combine(_nth_weekday(y, 11, 6, 1), datetime.min.time()) + timedelta(hours=6)    # 2 AM EDT
    return start <= naive_utc < end


def to_et(ts: float | None = None) -> datetime:
    """Naive Eastern-time datetime for a UTC epoch (default: now)."""
    u = datetime.fromtimestamp(time.time() if ts is None else ts, tz=timezone.utc).replace(tzinfo=None)
    return u - timedelta(hours=4 if _is_dst(u) else 5)


def _epoch(d: date, minute: int) -> float:
    """UTC epoch of an Eastern wall-clock minute on a date."""
    wall = datetime.combine(d, datetime.min.time()) + timedelta(minutes=minute)
    for offset in (4, 5):
        u = wall + timedelta(hours=offset)
        if (4 if _is_dst(u) else 5) == offset:
            return u.replace(tzinfo=timezone.utc).timestamp()
    return (wall + timedelta(hours=5)).replace(tzinfo=timezone.utc).timestamp()


def trade_date(ts: float | None = None) -> str:
    """The session a print belongs to: its Eastern date, moved back over days with no market."""
    d = to_et(ts).date()
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d.isoformat()


def previous_trading_day(d: str) -> str:
    x = date.fromisoformat(d) - timedelta(days=1)
    while not is_trading_day(x):
        x -= timedelta(days=1)
    return x.isoformat()


LABELS = {"pre": "Pre-market", "open": "Market open", "post": "After hours",
          "overnight": "Overnight", "closed": "Market closed"}


def _boundaries(d: date) -> list[tuple[float, str]]:
    """(epoch, session that starts then) for one calendar day."""
    out = []
    overnight = is_trading_day(d + timedelta(days=1))
    if is_trading_day(d):
        short = bool(early_close(d))
        out += [(_epoch(d, PRE), "pre"), (_epoch(d, OPEN), "open"),
                (_epoch(d, EARLY_CLOSE if short else CLOSE), "post")]
        if short or not overnight:       # otherwise overnight trading takes over at 8 PM
            out.append((_epoch(d, EARLY_POST_END if short else POST_END), "closed"))
    if overnight:
        out.append((_epoch(d, OVERNIGHT), "overnight"))
    return out


def market_clock(ts: float | None = None) -> dict:
    now = time.time() if ts is None else ts
    today = to_et(now).date()
    marks = sorted(b for k in range(-6, 7) for b in _boundaries(today + timedelta(days=k)))
    session = "closed"
    nxt = None
    for t, s in marks:
        if t <= now:
            session = s
        elif s != session or nxt is None:
            nxt = (t, s)
            break
    et = to_et(now)
    note = holidays(today.year).get(today, "")
    if not note and early_close(today):
        note = f"{early_close(today)}: closes 1:00 PM ET"
    return {
        "now": now, "et": et.strftime("%Y-%m-%dT%H:%M:%S"), "date": today.isoformat(),
        "session": session, "label": LABELS[session], "note": note,
        "next_at": nxt[0] if nxt else None, "next_session": nxt[1] if nxt else None,
        "next_label": LABELS[nxt[1]] if nxt else None,
        "trading_day": is_trading_day(today),
    }
