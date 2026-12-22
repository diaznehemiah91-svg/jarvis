import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import store
from engine.trading import webull_client as wb
from engine.trading.db_schema import init_trading_db

TS = "2026-12-22T10:00:00Z"
NONCE = "11111111-2222-3333-4444-555555555555"
HOST = "api.webull.com"


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._db = patch.object(store, "DB_PATH", os.path.join(self._dir.name, "t.db"))
        self._db.start()
        init_trading_db(store.DB_PATH)
        wb._cache.clear()
        wb._etf_seen.clear()
        wb._unknown.clear()
        wb._state.update(error=None, error_at=0.0, quote_at=0.0, ok_at=0.0, token_needed=None)
        wb._token.update(value="", status="", loaded=False, checked=0.0, created=0.0)

    def tearDown(self):
        self._db.stop()
        self._dir.cleanup()

    def keys(self):
        store.set_setting(wb.K_KEY, "test_key")
        store.set_setting(wb.K_SECRET, "test_secret")


class SignatureTest(unittest.TestCase):
    """Expected values were produced by Webull's own SDK (3.1.3) for the same inputs."""

    def sign(self, path, query=None, body=None):
        return wb.compute_signature(path, query, body, "test_key", "test_secret", HOST, TS, NONCE)

    def test_matches_official_sdk(self):
        cases = {
            "zCmStln1EwvxaseG": ("/trading/accounts/list", None, None),
            "QDWdZH1qINAEa/A5": ("/market-data/stocks/snapshots/list",
                                 {"symbols": "AAPL,NVDA", "category": "US_STOCK", "extend_hour_required": "true"}, None),
            "6vMnrCTXuxiAewo7": ("/market-data/news/search/list", {"keyword": "Fed rate & Ñandú 50%"}, None),
            "dUpF+tPa0OXOEHeJ": ("/auth/tokens/create", None, {}),
            "Z6ALn5SjeVBJN15m": ("/auth/tokens/check", None, {"token": "abc/def+g="}),
            "0s3ANgXhlkuSEnJY": ("/p", {"host": "dup"}, {"b": 1, "a": "ñ"}),
        }
        for start, args in cases.items():
            self.assertTrue(self.sign(*args).startswith(start), args[0])


class TokenTest(Base):
    def test_pending_token_blocks_calls_then_opens(self):
        self.keys()
        answers = {
            wb.P_CONFIG: (200, {"token_check_enabled": True}),
            wb.P_TOKEN_CREATE: (200, {"token": "T1", "expires": 1, "status": "PENDING"}),
            wb.P_TOKEN_CHECK: (200, {"token": "T1", "expires": 1, "status": "PENDING"}),
            wb.P_SNAPSHOT: (200, [{"symbol": "AAPL", "close": "100", "pre_close": "90"}]),
        }
        with patch.object(wb, "_http", side_effect=lambda m, p, *a, **k: answers[p]):
            self.assertEqual(wb.get_snapshots(["AAPL"]), {})
            self.assertEqual(wb.status()["state"], "waiting")
            answers[wb.P_TOKEN_CHECK] = (200, {"token": "T1", "expires": 1, "status": "NORMAL"})
            wb._token["checked"] = 0.0
            self.assertIn("AAPL", wb.get_snapshots(["AAPL"]))
        self.assertEqual(wb.status()["state"], "live")

    def test_refused_keys_are_not_hammered(self):
        self.keys()
        with patch.object(wb, "_http", return_value=(401, {"message": "bad app key"})) as http:
            for _ in range(5):
                wb.get_snapshots(["AAPL"])
        self.assertEqual(http.call_count, 1)
        self.assertEqual(wb.status()["state"], "error")
        self.assertIn("bad app key", wb.status()["message"])


class QuoteTest(Base):
    ROW = {"symbol": "ZZZ", "price": "11.5", "close": "11.00", "open": "10.1", "high": "11.2", "low": "10",
           "pre_close": "10.00", "change_ratio": "0.10", "volume": "1000", "last_trade_time": 1_000_000,
           "extend_hour_last_price": "11.4", "extend_hour_change_ratio": "0.0364", "extend_hour_last_trade_time": 2_000_000,
           "ovn_price": "11.5", "ovn_change_ratio": "0.0455", "ovn_last_trade_time": 3_000_000}

    def test_regular_price_stays_separate_from_after_hours(self):
        q = wb._parse_quote(self.ROW)
        self.assertEqual((q["c"], q["pc"]), (11.0, 10.0))
        self.assertAlmostEqual(q["chg_pct"], 10.0)
        self.assertEqual((q["ext"]["session"], q["ext"]["price"]), ("overnight", 11.5))

    def test_a_print_outside_hours_is_named_after_its_session(self):
        for epoch, want in ((1797938256, "pre"), (1797977700, "post")):       # 6:17 AM and 5:15 PM in New York
            q = wb._parse_quote({**self.ROW, "ovn_price": None, "extend_hour_last_trade_time": epoch * 1000})
            self.assertEqual(q["ext"]["session"], want)

    def test_unknown_stock_is_retried_as_fund(self):
        self.keys()
        seen = []

        def fake(method, path, query=None, body=None, timeout=10, rejected=None):
            seen.append(query["category"])
            return [dict(self.ROW, symbol=s) for s in query["symbols"].split(",")
                    if (s == "NEWF") == (query["category"] == "US_ETF")]
        with patch.object(wb, "_request", side_effect=fake):
            out = wb.get_snapshots(["ZZZ", "NEWF", "^VIX"])
            wb.get_snapshots(["ZZZ", "NEWF"])
        self.assertEqual(set(out), {"ZZZ", "NEWF"})
        self.assertEqual(seen, ["US_STOCK", "US_ETF", "US_STOCK", "US_ETF"])

    def test_one_unknown_symbol_does_not_sink_the_batch(self):
        self.keys()
        wb._state["token_needed"] = False
        asked = []

        def http(method, path, query=None, body=None, timeout=10):
            syms = query["symbols"].split(",")
            asked.append(syms)
            bad = [s for s in syms if s in ("GONE", "TYPO")]
            if bad:
                return 417, {"error_code": "INVALID_SYMBOL",
                             "message": f"The symbols does not exist in the category. [{', '.join(bad)}]."}
            return 200, [dict(self.ROW, symbol=s) for s in syms]
        with patch.object(wb, "_http", side_effect=http):
            out = wb.get_snapshots(["ZZZ", "GONE", "BRK.B", "TYPO"])
            wb.get_snapshots(["ZZZ", "GONE"])
        self.assertEqual(set(out), {"ZZZ", "BRK.B"})
        self.assertEqual(asked[0], ["ZZZ", "GONE", "BRK B", "TYPO"])
        self.assertEqual(asked[-1], ["ZZZ"])
        self.assertIsNone(wb.status()["last_error"])

    def test_premarket_volume_is_not_mixed_with_last_session(self):
        self.assertIsNone(wb._parse_quote(dict(self.ROW, trade_status="PRE"))["v"])
        self.assertEqual(wb._parse_quote(dict(self.ROW, trade_status="RTH"))["v"], 1000.0)

    def test_having_keys_is_not_live(self):
        self.keys()
        self.assertEqual(wb.status()["state"], "saved")
        self.assertIsNone(wb.status()["last_quote_at"])

    def test_live_expires(self):
        self.keys()
        wb._state["quote_at"] = time.time() - wb.LIVE_FOR - 1
        self.assertNotEqual(wb.status()["state"], "live")


class AccountTest(Base):
    ACCOUNTS = [
        {"account_id": "E1", "account_label": "Events Cash", "account_class": "EVENTS_CASH"},
        {"account_id": "M1", "account_label": "Individual Margin", "account_class": "INDIVIDUAL_MARGIN"},
    ]

    def test_stock_account_is_picked_over_events(self):
        self.keys()
        with patch.object(wb, "_request", return_value=self.ACCOUNTS):
            self.assertEqual(wb.get_account_id(), "M1")

    def test_option_positions_name_the_contract(self):
        row = {"symbol": "ABC", "instrument_type": "OPTION", "quantity": "2", "cost_price": "1.5", "last_price": "2",
               "market_value": "400", "unrealized_profit_loss": "100", "unrealized_profit_loss_rate": "0.33",
               "legs": [{"option_type": "CALL", "option_expire_date": "2027-01-15", "option_exercise_price": "84"}]}
        with patch.object(wb, "_request", return_value=[row, {"quantity": "1"}]):
            rows = wb.get_positions("M1")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["contract"], rows[0]["qty"], rows[0]["upl"]), ("84 C 01/15", 2.0, 100.0))

    def test_balance_reads_net_liquidation(self):
        body = {"total_net_liquidation_value": "1000.5", "total_market_value": "900", "total_cash_balance": "100.5",
                "account_currency_assets": [{"overnight_buying_power": "100.5"}]}
        with patch.object(wb, "_request", return_value=body):
            b = wb.get_balance("M1")
        self.assertEqual((b["total_asset"], b["buying_power"]), (1000.5, 100.5))

    def test_portfolio_without_keys_is_inert(self):
        with patch.object(wb.config, "WEBULL_APP_KEY", ""), patch.object(wb.config, "WEBULL_APP_SECRET", ""):
            p = wb.get_portfolio()
        self.assertFalse(p["configured"])
        self.assertEqual(p["positions"], [])


class NewsTest(Base):
    def test_news_parses_tone_tickers_and_time(self):
        n = wb._parse_news({"news_id": "9", "title": "T", "source": "Benzinga", "url": "https://x.test/a",
                            "publish_time": "2026-12-22T09:28:30.000+0000", "sentiment": "NEGATIVE",
                            "related_symbols": ["TSLA"]})
        self.assertEqual((n["tone"], n["tickers"], int(n["ts"])), (-1, ["TSLA"], 1797931710))
        self.assertIsNone(wb._parse_news({"title": "No tone"})["tone"])


class ReadOnlyTest(unittest.TestCase):
    def test_client_has_no_order_endpoints(self):
        src = open(wb.__file__, encoding="utf-8").read().lower()
        for word in ("/orders", "place_order", "cancel_order", "/order/"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
