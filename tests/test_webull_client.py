import base64
import hashlib
import hmac
import os
import sys
import unittest
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import webull_client as wb

TS = "2026-11-04T15:30:00Z"
NONCE = "nonce-1"
HOST = "api.webull.com"
KEY = "test_key"
SECRET = "test_secret"


def _expected(string_to_sign: str) -> str:
    digest = hmac.new((SECRET + "&").encode(), quote(string_to_sign, safe="").encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


HEADERS = (f"host={HOST}&x-app-key={KEY}&x-signature-algorithm=HMAC-SHA1"
           f"&x-signature-nonce={NONCE}&x-signature-version=1.0&x-timestamp={TS}")


class SignatureTest(unittest.TestCase):
    def test_get_without_query(self):
        sig = wb.compute_signature("/openapi/account/list", None, None, KEY, SECRET, HOST, TS, NONCE)
        self.assertEqual(sig, _expected("/openapi/account/list&" + HEADERS))

    def test_query_params_sorted_in_with_headers(self):
        sig = wb.compute_signature("/openapi/account/positions", {"account_id": "A1"}, None,
                                   KEY, SECRET, HOST, TS, NONCE)
        self.assertEqual(sig, _expected("/openapi/account/positions&account_id=A1&" + HEADERS))

    def test_body_md5_appended_uppercase(self):
        body = {"b": 1, "a": "x"}
        md5 = hashlib.md5(b'{"b":1,"a":"x"}').hexdigest().upper()
        sig = wb.compute_signature("/p", None, body, KEY, SECRET, HOST, TS, NONCE)
        self.assertEqual(sig, _expected("/p&" + HEADERS + "&" + md5))

    def test_query_key_colliding_with_header_is_joined(self):
        sig = wb.compute_signature("/p", {"host": "dup"}, None, KEY, SECRET, HOST, TS, NONCE)
        self.assertEqual(sig, _expected("/p&" + HEADERS.replace(f"host={HOST}", f"host={HOST}&dup")))


class NormalizeTest(unittest.TestCase):
    def setUp(self):
        wb._cache.clear()

    def test_positions_accepts_wrapped_and_field_variants(self):
        payload = {"data": {"holdings": [
            {"symbol": "BE", "quantity": "1", "cost_price": "11.25", "last_price": "3.15",
             "market_value": "315", "unrealized_profit_loss": "-810", "unrealized_profit_loss_rate": "-0.72"},
            {"instrument": {"symbol": "AMD"}, "qty": 2, "avg_cost": 500},
            {"quantity": 5},
        ]}}
        with patch.object(wb, "_request", return_value=payload):
            rows = wb.get_positions("A1")
        self.assertEqual([r["symbol"] for r in rows], ["BE", "AMD"])
        self.assertEqual(rows[0]["upl"], -810.0)
        self.assertEqual(rows[1]["avg_cost"], 500.0)

    def test_snapshots_skip_index_symbols_and_bad_rows(self):
        payload = [{"symbol": "AMD", "price": "594.15", "pre_close": "608.1", "volume": "1000"},
                   {"symbol": "XYZ", "price": None}]
        with patch.object(wb, "_request", return_value=payload) as req:
            out = wb.get_snapshots(["AMD", "XYZ", "^VIX"])
        self.assertEqual(req.call_args[0][2]["symbols"], "AMD,XYZ")
        self.assertEqual(out, {"AMD": {"c": 594.15, "o": None, "h": None, "l": None, "pc": 608.1, "v": 1000.0}})

    def test_portfolio_without_keys_is_inert(self):
        with patch.object(wb.config, "WEBULL_APP_KEY", ""), patch.object(wb.config, "WEBULL_APP_SECRET", ""):
            p = wb.get_portfolio()
        self.assertFalse(p["configured"])
        self.assertEqual(p["positions"], [])


if __name__ == "__main__":
    unittest.main()
