import base64
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests

from engine.trading import store
from engine.trading import voice_client as vc
from engine.trading.db_schema import init_trading_db

KEY = "sk_test_do_not_leak"
MP3 = b"\xff\xfb\x90\x00" + b"\x00" * 400


class Answer:
    def __init__(self, code=200, content=MP3, body=None, headers=None):
        self.status_code, self.content, self._body, self.headers = code, content, body, headers or {}

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.patches = [
            patch.object(store, "DB_PATH", os.path.join(self._dir.name, "t.db")),
            patch.object(vc, "CACHE_DIR", os.path.join(self._dir.name, "voice")),
            patch.object(vc.config, "ELEVENLABS_KEY", ""),
        ]
        for p in self.patches:
            p.start()
        init_trading_db(store.DB_PATH)
        vc._jobs.clear()
        vc._last.update(account="", reason="", until=0.0)
        store.set_setting(vc.K_KEY, KEY)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._dir.cleanup()

    def post(self, *answers):
        return patch.object(vc.requests, "post", side_effect=list(answers))

    def test_request_shape_and_audio(self):
        with self.post(Answer()) as post:
            out = vc.synthesize("  Good\nmorning. ")
        self.assertTrue(out["ok"])
        self.assertEqual(base64.b64decode(out["audio"]), MP3)
        args, kw = post.call_args
        self.assertEqual(args[0], f"https://api.elevenlabs.io/v1/text-to-speech/{vc.config.ELEVENLABS_VOICE_ID}")
        self.assertEqual(kw["params"], {"output_format": "mp3_44100_128"})
        self.assertEqual(kw["headers"]["xi-api-key"], KEY)
        self.assertEqual((kw["json"]["text"], kw["json"]["model_id"]), ("Good morning.", vc.config.ELEVENLABS_MODEL))
        self.assertFalse(kw["allow_redirects"])

    def test_a_line_is_paid_for_once(self):
        with self.post(Answer()) as post:
            vc.synthesize("Same line")
            again = vc.synthesize("Same line")
        self.assertEqual(post.call_count, 1)
        self.assertTrue(again["cached"])
        self.assertEqual(vc.status()["chars_today"], len("Same line"))

    def test_daily_limit(self):
        store.set_setting(vc.K_CAP, 10)
        with self.post() as post:
            out = vc.synthesize("This is longer than ten characters")
        self.assertEqual((out["ok"], post.call_count), (False, 0))
        self.assertIn("limit of 10", out["reason"])

    def test_refusals_name_the_fix_and_stop_asking(self):
        cases = [
            (Answer(401, body={"detail": {"status": "invalid_api_key"}}), "Copy it again"),
            (Answer(401, body={"detail": {"status": "missing_permissions"}}), "Text to Speech"),
            (Answer(401, body={"detail": {"status": "quota_exceeded"}}), "credits are used up"),
            (Answer(429, body={}), "pause"),
            (Answer(500), "problem on its side"),
            (requests.ConnectionError("x"), "internet connection"),
        ]
        for answer, words in cases:
            vc._last.update(account="", reason="", until=0.0)
            with self.post(answer) as post:
                first, second = vc.synthesize("One line"), vc.synthesize("Another line")
            self.assertIn(words, first["reason"])
            self.assertEqual(second["reason"], first["reason"])
            self.assertEqual(post.call_count, 1, words)
        self.assertEqual(vc.status()["chars_today"], 0)

    def test_two_callers_share_one_request(self):
        def slow(*a, **k):
            time.sleep(0.15)
            return Answer()
        out = []
        with patch.object(vc.requests, "post", side_effect=slow) as post:
            threads = [threading.Thread(target=lambda: out.append(vc.synthesize("Together"))) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(post.call_count, 1)
        self.assertTrue(all(o["ok"] for o in out))

    def test_saving_a_key_proves_it_by_speaking(self):
        with self.post(Answer()) as post:
            st = vc.set_key("new_key")
        self.assertEqual((st["state"], post.call_args.kwargs["json"]["text"]), ("live", vc.GREETING))
        self.assertEqual(vc.set_key("")["state"], "off")

    def test_key_never_comes_back(self):
        with self.post(Answer(401, body={"detail": {"message": KEY}})):
            out = vc.synthesize("Hello")
        self.assertNotIn(KEY, repr(out) + repr(vc.status()) + repr(vc._last))


if __name__ == "__main__":
    unittest.main()
