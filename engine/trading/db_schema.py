"""
Initialize all trading-related SQLite tables inside jarvis.db.
Safe to call repeatedly — uses CREATE TABLE IF NOT EXISTS.
"""
import sqlite3


def init_trading_db(db_path: str = "jarvis.db") -> None:
    con = sqlite3.connect(db_path, timeout=10)
    cur = con.cursor()
    try:
        # The dashboard and the Discord bot write from separate processes.
        cur.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass

    # Ticker registry with sector metadata
    cur.execute("""
        CREATE TABLE IF NOT EXISTS trading_tickers (
            ticker      TEXT PRIMARY KEY,
            sector_key  TEXT NOT NULL,
            sector_name TEXT NOT NULL,
            layer       TEXT NOT NULL,
            added_at    TEXT DEFAULT (datetime('now'))
        )
    """)

    # Daily OHLCV + EMA cache  (one row per ticker per date)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS market_data (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT NOT NULL,
            trade_date  TEXT NOT NULL,
            open        REAL,
            high        REAL,
            low         REAL,
            close       REAL,
            volume      INTEGER,
            ema_21      REAL,
            volume_ratio REAL,
            fetched_at  TEXT DEFAULT (datetime('now')),
            UNIQUE (ticker, trade_date)
        )
    """)

    # Sentiment scores (one row per source per ticker/sector per day)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sentiment_scores (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            target      TEXT NOT NULL,   -- ticker or sector key
            target_type TEXT NOT NULL,   -- 'ticker' | 'sector'
            source      TEXT NOT NULL,   -- 'reddit' | 'news' | 'aggregate'
            score       REAL NOT NULL,   -- -1.0 to +1.0
            mention_count INTEGER DEFAULT 0,
            acceleration  REAL DEFAULT 0.0,  -- % change vs prior window
            scored_at   TEXT DEFAULT (datetime('now'))
        )
    """)

    # Regime snapshots
    cur.execute("""
        CREATE TABLE IF NOT EXISTS regime_snapshots (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            regime          TEXT NOT NULL,  -- 'risk_on' | 'defensive' | 'risk_off'
            regime_score    REAL NOT NULL,
            tech_bias       REAL,
            news_sentiment  REAL,
            reddit_momentum REAL,
            vix_level       REAL,
            snapshot_at     TEXT DEFAULT (datetime('now'))
        )
    """)

    # Institutional flow alerts
    cur.execute("""
        CREATE TABLE IF NOT EXISTS flow_alerts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT NOT NULL,
            alert_type  TEXT NOT NULL,  -- 'whale_block' | 'options_sweep'
            direction   TEXT NOT NULL,  -- 'bullish' | 'bearish'
            size_usd    REAL,           -- estimated notional in USD
            details     TEXT,           -- JSON details string
            sector_key  TEXT,
            alerted_at  TEXT DEFAULT (datetime('now')),
            acknowledged INTEGER DEFAULT 0
        )
    """)

    # Reddit/news mention acceleration log
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mention_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker      TEXT NOT NULL,
            window_start TEXT NOT NULL,
            window_end   TEXT NOT NULL,
            mention_count INTEGER DEFAULT 0,
            prev_count  INTEGER DEFAULT 0,
            pct_change  REAL DEFAULT 0.0,
            source      TEXT NOT NULL,
            logged_at   TEXT DEFAULT (datetime('now'))
        )
    """)

    # Generic API response cache (Finnhub etc.) with TTL via fetched_at
    cur.execute("""
        CREATE TABLE IF NOT EXISTS api_cache (
            cache_key  TEXT PRIMARY KEY,
            payload    TEXT NOT NULL,
            fetched_at TEXT DEFAULT (datetime('now'))
        )
    """)

    # Discord messages read by the bot (kept 7 days, on this machine only)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS discord_messages (
            id           TEXT PRIMARY KEY,       -- Discord message id
            channel_id   TEXT NOT NULL,
            channel_name TEXT DEFAULT '',
            author_id    TEXT DEFAULT '',
            author       TEXT NOT NULL,
            is_bot       INTEGER DEFAULT 0,
            content      TEXT NOT NULL,
            ts           REAL NOT NULL,          -- UTC epoch seconds
            score        REAL,                   -- -1..1, NULL = no market opinion in it
            tickers      TEXT DEFAULT '[]'       -- JSON list
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_discord_ts ON discord_messages(ts)")

    # Messages waiting for the bot (or webhook) to post them to Discord
    cur.execute("""
        CREATE TABLE IF NOT EXISTS discord_outbox (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            kind       TEXT NOT NULL,            -- 'message' | 'digest' | 'alert'
            payload    TEXT NOT NULL,            -- JSON {content, embeds}
            dedupe     TEXT UNIQUE,              -- same key is never queued twice
            created_at REAL NOT NULL,
            sent_at    REAL,
            attempts   INTEGER DEFAULT 0,
            error      TEXT
        )
    """)

    # One row per pass of the Central agent
    cur.execute("""
        CREATE TABLE IF NOT EXISTS central_history (
            ts         REAL PRIMARY KEY,         -- UTC epoch seconds
            news       REAL, news_n INTEGER DEFAULT 0,
            room       REAL, room_n INTEGER DEFAULT 0,
            fear_greed REAL
        )
    """)

    _separate_simulated_rows(cur)
    con.commit()
    _erase_robinhood_login(con)
    con.close()


def _erase_robinhood_login(con) -> None:
    """
    An earlier version kept a Robinhood username, password and 2FA secret here in
    plain text. Overwrite them: an ordinary delete leaves the bytes in the file.
    """
    old = ("__robinhood_creds__", "__quote_provider__", "__webull_did__")
    if not con.execute("SELECT 1 FROM api_cache WHERE cache_key=?", old[:1]).fetchone():
        return
    con.execute("PRAGMA secure_delete=ON")
    con.execute("DELETE FROM api_cache WHERE cache_key IN (?, ?, ?)", old)
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _separate_simulated_rows(cur) -> None:
    """
    Older versions stored invented prices and sentiment beside real ones with
    nothing to tell them apart. Add that marker once and label what is there.
    """
    if "src" in {r[1] for r in cur.execute("PRAGMA table_info(market_data)")}:
        return
    cur.execute("ALTER TABLE market_data ADD COLUMN src TEXT DEFAULT ''")
    # Invented history was written as one block per ticker, weekends included.
    # Real quotes arrive one row at a time and real history skips weekends.
    blocks = cur.execute("""
        SELECT ticker, MIN(fetched_at), MAX(fetched_at) FROM market_data
        GROUP BY ticker, fetched_at
        HAVING COUNT(*) >= 15 AND SUM(strftime('%w', trade_date) IN ('0', '6')) >= 3
    """).fetchall()
    for ticker, first, last in blocks:
        cur.execute(
            "UPDATE market_data SET src='sim' WHERE ticker=? "
            "AND fetched_at BETWEEN datetime(?, '-3 seconds') AND datetime(?, '+3 seconds')",
            (ticker, first, last),
        )
    # Every stored Reddit score came from the offline post generator.
    cur.execute("UPDATE sentiment_scores SET source='reddit_sim' WHERE source='reddit'")
    cur.execute("UPDATE mention_log SET source='reddit_sim' WHERE source='reddit'")
