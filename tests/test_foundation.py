import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import clock, flow_tracker, market_data, sentiment, store, watchlist
from engine.trading.db_schema import init_trading_db


def utc(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


class DbCase(unittest.TestCase):
    """Points every module at a throwaway database."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        path = os.path.join(self._dir.name, "t.db")
        self.patches = [patch.object(m, "DB_PATH", path) for m in (store, market_data, sentiment, flow_tracker)]
        for p in self.patches:
            p.start()
        self.path = path
        init_trading_db(path)
        market_data._board.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._dir.cleanup()

    def rows(self, sql, *args):
        con = sqlite3.connect(self.path)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()


class ClockTest(unittest.TestCase):
    CASES = {
        "2026-12-22T10:05:00": ("pre", "open"),
        "2026-12-22T14:30:00": ("open", "post"),
        "2026-12-22T21:00:00": ("post", "overnight"),
        "2026-12-24T18:00:00": ("post", "closed"),         # Christmas Eve closes at 1 PM
        "2026-12-25T15:00:00": ("closed", "overnight"),    # Christmas
        "2026-12-28T01:00:00": ("overnight", "pre"),       # Sunday night
        "2026-07-03T15:00:00": ("closed", "overnight"),    # Independence Day, observed
        "2026-07-06T13:30:00": ("open", "post"),           # 9:30 in daylight time
    }

    def test_sessions(self):
        for when, (now, nxt) in self.CASES.items():
            c = clock.market_clock(utc(when))
            self.assertEqual((c["session"], c["next_session"]), (now, nxt), when)
            self.assertGreater(c["next_at"], c["now"])

    def test_early_close_is_explained(self):
        self.assertIn("1:00 PM", clock.market_clock(utc("2026-12-24T15:00:00"))["note"])

    def test_daylight_saving_switch(self):
        self.assertEqual(clock.to_et(utc("2026-03-08T06:59:00")).hour, 1)
        self.assertEqual(clock.to_et(utc("2026-03-08T07:00:00")).hour, 3)

    def test_prints_belong_to_a_trading_day(self):
        self.assertEqual(clock.trade_date(utc("2026-12-26T15:00:00")), "2026-12-24")
        self.assertEqual(clock.previous_trading_day("2026-12-28"), "2026-12-24")


class StoreTest(DbCase):
    def test_cache_expires_on_time(self):
        store.cache_set("k", {"a": 1})
        self.assertEqual(store.cache_get("k", 60), {"a": 1})
        with patch.object(store.time, "time", return_value=time.time() + 61):
            self.assertIsNone(store.cache_get("k", 60))

    def test_saved_value_beats_environment(self):
        with patch.dict(os.environ, {"X_TEST_KEY": "env"}):
            self.assertEqual(store.get_setting("__t__", "X_TEST_KEY"), "env")
            store.set_setting("__t__", "saved")
            self.assertEqual(store.get_setting("__t__", "X_TEST_KEY"), "saved")


class WatchlistTest(DbCase):
    def test_parse_accepts_what_people_paste(self):
        self.assertEqual(watchlist.parse("NVDA, aapl $tsla\nBRK.B;spy 123 TOOLONGSYMBOL"),
                         ["NVDA", "AAPL", "TSLA", "BRK.B", "SPY"])

    def test_typed_symbols_replace_the_starter_list(self):
        self.assertEqual(watchlist.active_symbols(), watchlist.DEFAULT)
        watchlist.set_symbols("ibm, ge")
        self.assertEqual(watchlist.active_symbols(), ["IBM", "GE"])

    def test_unpriced_symbols_stay_visible_without_a_number(self):
        watchlist.set_symbols("ibm, ge")
        market_data.post_to_board("IBM", {"c": 110.0, "pc": 100.0}, "finnhub")
        q = {x["symbol"]: x for x in watchlist.quotes()["quotes"]}
        self.assertEqual(q["IBM"]["chg_pct"], 10.0)
        self.assertIsNone(q["GE"]["price"])


class RealAndSimulatedTest(DbCase):
    def test_simulated_history_goes_when_a_real_quote_arrives(self):
        market_data._seed_synthetic("AAA", 30)
        self.assertGreater(self.rows("SELECT COUNT(*) FROM market_data WHERE src='sim'")[0][0], 30)
        market_data._upsert_today("AAA", {"c": 11.0, "pc": 10.0, "ts": utc("2026-12-21T21:00:00")}, "finnhub")
        rows = self.rows("SELECT trade_date, close, src FROM market_data ORDER BY trade_date")
        self.assertEqual(rows, [("2026-12-18", 10.0, "finnhub"), ("2026-12-21", 11.0, "finnhub")])

    def test_nothing_is_invented_once_a_feed_is_set(self):
        with patch.object(market_data, "live_source_configured", return_value=True), \
             patch.object(market_data, "_refresher_running", return_value=True):
            self.assertEqual(market_data.fetch_ticker_data("ZZZ"), [])
        with patch.object(sentiment, "live_source_configured", return_value=True):
            self.assertEqual(sentiment.score_reddit(), {})

    def test_live_needs_a_recent_quote(self):
        with patch.object(market_data, "live_source_configured", return_value=True):
            self.assertEqual(market_data.data_status()["mode"], "WAITING")
            market_data._upsert_today("AAA", {"c": 11.0, "ts": time.time()}, "webull")
            self.assertEqual(market_data.data_status()["mode"], "LIVE")
        with patch.object(market_data, "live_source_configured", return_value=False):
            store.connect().close()
            con = sqlite3.connect(self.path)
            con.execute("UPDATE market_data SET fetched_at = datetime('now', '-2 hours')")
            con.commit()
            con.close()
            self.assertEqual(market_data.data_status()["mode"], "SIM")

    def test_flow_from_simulated_prices_is_marked_and_hidden_when_live(self):
        flow_tracker._save_alert("AAA", "whale_block", "bullish", 5e7, {"src": "sim"})
        flow_tracker._save_alert("BBB", "insider_flow", "bullish", 5e6, {"src": "finnhub"})
        with patch.object(flow_tracker, "live_source_configured", return_value=False):
            self.assertEqual({a["ticker"]: a["simulated"] for a in flow_tracker.get_recent_alerts()},
                             {"AAA": True, "BBB": False})
        with patch.object(flow_tracker, "live_source_configured", return_value=True):
            self.assertEqual([a["ticker"] for a in flow_tracker.get_recent_alerts()], ["BBB"])

    def test_same_print_is_stored_once(self):
        a = flow_tracker._save_alert("AAA", "whale_block", "bullish", 5e7, {})
        self.assertEqual(flow_tracker._save_alert("AAA", "whale_block", "bullish", 5e7, {}), a)

    def test_old_database_gets_its_invented_rows_labelled(self):
        path = os.path.join(self._dir.name, "old.db")
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE market_data (id INTEGER PRIMARY KEY, ticker TEXT, trade_date TEXT, open REAL, high REAL, "
                    "low REAL, close REAL, volume INTEGER, ema_21 REAL, volume_ratio REAL, fetched_at TEXT, UNIQUE(ticker, trade_date))")
        day = datetime(2026, 12, 1)
        for i in range(40):     # one block, weekends included: how the generator wrote them
            con.execute("INSERT INTO market_data (ticker, trade_date, close, fetched_at) VALUES ('AAA', ?, 5, ?)",
                        ((day - timedelta(days=i)).strftime("%Y-%m-%d"), "2026-12-01 10:00:0%d" % (i // 35)))
        con.execute("INSERT INTO market_data (ticker, trade_date, close, fetched_at) VALUES ('AAA', '2026-12-02', 9, '2026-12-02 15:00:00')")
        con.commit()
        con.close()
        init_trading_db(path)
        con = sqlite3.connect(path)
        self.assertEqual(con.execute("SELECT src, COUNT(*) FROM market_data GROUP BY src ORDER BY src").fetchall(), [("", 1), ("sim", 40)])
        con.close()


class OldLoginTest(unittest.TestCase):
    def test_a_saved_robinhood_password_is_wiped_from_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.db")
            init_trading_db(path)
            con = sqlite3.connect(path)
            con.execute("INSERT INTO api_cache (cache_key, payload) VALUES ('__robinhood_creds__', ?)", ('{"password": "hunter2-plain"}',))
            con.execute("INSERT INTO api_cache (cache_key, payload) VALUES ('__finnhub_api_key__', '\"keep\"')")
            con.commit()
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.close()
            self.assertTrue(any(b"hunter2-plain" in open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)))
            init_trading_db(path)
            for f in os.listdir(folder):
                with open(os.path.join(folder, f), "rb") as raw:
                    self.assertNotIn(b"hunter2-plain", raw.read(), f)
            con = sqlite3.connect(path)
            self.assertEqual(con.execute("SELECT cache_key FROM api_cache").fetchall(), [("__finnhub_api_key__",)])
            con.close()


class ServerGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import flask  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("flask is not installed")
        cls._dir = tempfile.TemporaryDirectory()
        cls._cwd = os.getcwd()
        with patch.dict(os.environ, {"CENTRAL_HOME": cls._dir.name}):
            from demo_server import app
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls._cwd)
        cls._dir.cleanup()

    def post(self, **headers):
        return self.client.post("/api/getMarketClock", data="[]", base_url="http://localhost:8765",
                                headers={"Content-Type": "application/json", **headers}).status_code

    def test_own_pages_are_served(self):
        self.assertEqual(self.post(Origin="http://localhost:8765"), 200)
        self.assertEqual(self.post(), 200)

    def test_other_sites_are_refused(self):
        self.assertEqual(self.post(Origin="https://example.com"), 403)
        self.assertEqual(self.post(Origin="http://localhost:9999"), 403)
        self.assertEqual(self.post(**{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.post(**{"Content-Type": "text/plain"}), 415)
        r = self.client.get("/command/", base_url="http://evil.example:8765")
        self.assertEqual(r.status_code, 403)

    def test_pages_only_run_their_own_scripts_and_cannot_be_framed(self):
        for page in ("/command/", "/widget/"):
            headers = self.client.get(page, base_url="http://localhost:8765").headers
            self.assertIn("script-src 'self' https://s3.tradingview.com;", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN")

    def test_every_endpoint_answers_without_keys_or_network(self):
        import requests

        import demo_server
        with patch.object(requests, "get", side_effect=requests.ConnectionError), \
             patch.object(requests, "request", side_effect=requests.ConnectionError), \
             patch.object(demo_server, "start_background_refresh"), patch("engine.trading.market_data.start_background_refresh"), \
             patch("builtins.print"):
            for name in demo_server.HANDLERS:
                r = self.client.post(f"/api/{name}", json=[], base_url="http://localhost:8765")
                self.assertEqual(r.status_code, 200, f"{name}: {r.data[:200]}")
                json.loads(json.loads(r.data)["result"])

    def test_errors_are_reported_as_errors(self):
        r = self.client.post("/api/nope", json=[], base_url="http://localhost:8765")
        self.assertEqual(r.status_code, 404)
        self.assertIsNone(json.loads(r.data)["result"])


if __name__ == "__main__":
    unittest.main()
