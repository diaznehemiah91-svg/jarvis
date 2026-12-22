"""
Market regime: one score from technicals, news and Reddit, plus a VIX override.

Regime Score = (Technical Bias × 0.4) + (News Sentiment × 0.4) + (Reddit Momentum × 0.2),
reweighted over whichever of the three actually have data.

Regimes:
  risk_on      — Risk-On / Hyper-Growth Momentum
  defensive    — Defensive Rotational (Picks-and-Shovels)
  risk_off     — Risk-Off / Capital Preservation
"""
import json
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from engine.trading.market_data import (
    get_sector_technical_bias, get_vix_level, get_technical_bias, live_source_configured,
)
from engine.trading.sentiment import get_sector_sentiment, get_aggregate_sentiment
from engine.trading.tickers import SECTOR_MAP, get_all_tickers

DB_PATH = "jarvis.db"

# Regime thresholds
VIX_RISK_OFF = 22.0
VIX_NEUTRAL = 18.0

REGIME_COLORS = {
    "risk_on": "#00ff88",
    "defensive": "#ffa500",
    "risk_off": "#ff4444",
}

REGIME_LABELS = {
    "risk_on": "RISK-ON / Hyper-Growth Momentum",
    "defensive": "DEFENSIVE ROTATIONAL / Picks & Shovels",
    "risk_off": "RISK-OFF / Capital Preservation",
}


def _con():
    return sqlite3.connect(DB_PATH)


# ── Core scoring ──────────────────────────────────────────────────────────────

def _compute_tech_bias() -> float:
    """
    Average technical bias across the compute_silicon + server_oems sectors
    as the benchmark for AI/tech momentum. Returns [-1, +1].
    """
    ai_sectors = ["compute_silicon", "server_oems", "networking_optics"]
    biases = [get_sector_technical_bias(s) for s in ai_sectors]
    return sum(biases) / len(biases)


def _compute_news_sentiment(scores: list[dict]) -> float | None:
    """Average combined score of the tickers that have any sentiment data."""
    vals = [s["combined_score"] for s in scores if s["news_score"] is not None or s["reddit_score"] is not None]
    return sum(vals) / len(vals) if vals else None


def _compute_reddit_momentum(scores: list[dict]) -> float | None:
    """Share of tickers with positive Reddit sentiment, mapped to [-1, +1]."""
    vals = [s["reddit_score"] for s in scores if s["reddit_score"] is not None]
    if not vals:
        return None
    return (sum(v > 0.05 for v in vals) / len(vals) - 0.5) * 2.0


def compute_regime_score() -> dict:
    """
    Composite regime score. Components without data are dropped and the others
    reweighted, so a missing feed never pulls the score toward zero.
    """
    scores = [get_aggregate_sentiment(t) for t in get_all_tickers()]
    parts = {
        "tech_bias": (_compute_tech_bias(), 0.4),
        "news_sentiment": (_compute_news_sentiment(scores), 0.4),
        "reddit_momentum": (_compute_reddit_momentum(scores), 0.2),
    }
    vix = get_vix_level()
    total = sum(w for v, w in parts.values() if v is not None)
    raw_score = sum(v * w for v, w in parts.values() if v is not None) / total if total else 0.0

    # VIX override: hard push to risk-off if VIX spikes
    if vix is not None and vix > VIX_RISK_OFF:
        raw_score = min(raw_score, -0.2)

    regime = _classify(raw_score, vix)
    result = {
        "regime": regime,
        "regime_label": REGIME_LABELS[regime],
        "regime_color": REGIME_COLORS[regime],
        "regime_score": round(raw_score, 4),
        "components": {k: round(v, 4) if v is not None else None for k, (v, _) in parts.items()},
        "vix_level": round(vix, 2) if vix is not None else None,
        "actions": _regime_actions(regime),
        "simulated": not live_source_configured(),
        "snapshot_at": datetime.now().isoformat(),
    }

    _persist_snapshot(result)
    return result


def _classify(score: float, vix: float | None) -> str:
    if (vix is not None and vix > VIX_RISK_OFF) or score < -0.15:
        return "risk_off"
    elif score > 0.15:
        return "risk_on"
    else:
        return "defensive"


def _regime_actions(regime: str) -> list[str]:
    actions_map = {
        "risk_on": [
            "Prioritize high-beta tech — long setups in NVDA, ASTS, IONQ",
            "Enable micro-cap momentum scanners",
            "Day trade long bias with normal stop-losses",
            "Watch for CoWoS/packaging breakouts: AMKR, ASX",
        ],
        "defensive": [
            "Flag capital rotation out of NVDA/AMD",
            "Auto-route focus to infrastructure value: VRT, CEG, ETN",
            "Monitor energy utilities for new 52-week highs (VST, NEE)",
            "Reduce position size in speculative names",
        ],
        "risk_off": [
            "TIGHTEN stop-losses on all open day trades immediately",
            "HALT all automated long-bias scanners",
            "Generate DCA buy alerts on discounted mega-caps: NVDA, AMD, MSFT",
            "Monitor VIX for mean-reversion signal below 20",
            "Shift capital to short-duration Treasuries or cash equivalents",
        ],
    }
    return actions_map.get(regime, [])


def _persist_snapshot(result: dict) -> None:
    con = _con()
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO regime_snapshots
            (regime, regime_score, tech_bias, news_sentiment, reddit_momentum, vix_level)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            result["regime"],
            result["regime_score"],
            result["components"]["tech_bias"],
            result["components"]["news_sentiment"],
            result["components"]["reddit_momentum"],
            result["vix_level"],
        ),
    )
    con.commit()
    con.close()


# ── Rotation detector ─────────────────────────────────────────────────────────

def detect_rotation() -> dict:
    """
    Compare AI-hardware bias vs energy/infrastructure bias.
    A divergence signals defensive rotation.
    """
    ai_bias = sum([
        get_sector_technical_bias("compute_silicon"),
        get_sector_technical_bias("server_oems"),
    ]) / 2

    infra_bias = sum([
        get_sector_technical_bias("energy_utilities"),
        get_sector_technical_bias("power_thermal"),
    ]) / 2

    divergence = infra_bias - ai_bias  # positive = rotation toward infra

    return {
        "ai_hardware_bias": round(ai_bias, 4),
        "infrastructure_bias": round(infra_bias, 4),
        "divergence": round(divergence, 4),
        "rotation_signal": divergence > 0.2,
        "narrative": (
            "Capital rotating from AI hardware to energy/infrastructure"
            if divergence > 0.2
            else "No significant rotation detected"
        ),
    }


# ── Regime history ────────────────────────────────────────────────────────────

def get_regime_history(days: int = 7) -> list[dict]:
    con = _con()
    cur = con.cursor()
    cur.execute(
        """
        SELECT regime, regime_score, tech_bias, news_sentiment,
               reddit_momentum, vix_level, snapshot_at
        FROM regime_snapshots
        WHERE snapshot_at >= datetime('now', ?)
        ORDER BY snapshot_at DESC
        LIMIT 100
        """,
        (f"-{int(days)} days",),
    )
    rows = cur.fetchall()
    con.close()
    cols = ["regime", "regime_score", "tech_bias", "news_sentiment",
            "reddit_momentum", "vix_level", "snapshot_at"]
    return [dict(zip(cols, r)) for r in rows]


def get_current_regime() -> Optional[dict]:
    con = _con()
    cur = con.cursor()
    cur.execute(
        """
        SELECT regime, regime_score, tech_bias, news_sentiment,
               reddit_momentum, vix_level, snapshot_at
        FROM regime_snapshots
        ORDER BY snapshot_at DESC LIMIT 1
        """
    )
    row = cur.fetchone()
    con.close()
    if not row:
        return None
    cols = ["regime", "regime_score", "tech_bias", "news_sentiment",
            "reddit_momentum", "vix_level", "snapshot_at"]
    return dict(zip(cols, row))
