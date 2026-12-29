import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import discord_client as dc
from engine.trading import store
from engine.trading.db_schema import init_trading_db

BOT_ID = "123456789012345678"
TOKEN = base64.urlsafe_b64encode(BOT_ID.encode()).decode().rstrip("=") + ".AAAAAA.secret-part"
HOOK = "https://discord.com/api/webhooks/123456789012345678/abc-DEF_123"
ROOM, POST = "111111111111111111", "222222222222222222"
STATE = {
    "generated_at": 1782223200.0,
    "news": {"score": 0.19, "n": 46, "label": "Leaning bullish", "bull": 20, "bear": 9, "flat": 17},
    "room": {"connected": True, "score": -0.17, "n": 38, "authors": 11, "label": "Leaning bearish", "messages": 60, "window_hours": 24},
    "compare": {"state": "opposite", "gap": -0.36, "text": "The news leans bullish while your room leans bearish."},
    "tickers": [{"ticker": "SPY", "news": -0.12, "room": 0.45, "gap": 0.57, "state": "opposite"}], "fear_greed": None, "read": None,
}


def message(i=1, text="long NVDA calls", ago=60, channel=ROOM, author="1", **more):
    ts = time.time() - ago
    return {"id": str((int((ts - 1420070400) * 1000) << 22) + i), "channel_id": channel, "channel": "room", "author_id": author,
            "author": "Ana", "bot": False, "content": text, "ts": ts, **more}


class DiscordCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        env = {k: "" for k in ("DISCORD_BOT_TOKEN", "DISCORD_WEBHOOK_URL", "DISCORD_CHANNEL_ID", "DISCORD_POST_CHANNEL_ID")}
        self.calls, self.answers = [], []
        self.patches = [
            patch.object(store, "DB_PATH", os.path.join(self._dir.name, "t.db")), patch.dict(os.environ, env),
            patch.object(dc, "_http", side_effect=self.http), patch.dict(dc._rest, dc._not_polled()),
            patch.dict(dc._sup, {"thread": None, "proc": None, "token": "", "refused": "", "error": "", "fails": 0, "started": 0.0,
                                 "start_at": 0.0, "shared_at": 0.0}),
        ]
        for p in self.patches:
            p.start()
        init_trading_db(store.DB_PATH)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._dir.cleanup()

    def http(self, method, url, payload=None, params=None, token=""):
        self.calls.append((method, url, payload, token))
        return self.answers.pop(0) if self.answers else (200, {})

    def connect(self, online=False):
        store.set_setting(dc.K_TOKEN, TOKEN)
        store.set_setting(dc.K_CHANNELS, ROOM)
        store.set_setting(dc.K_POST, POST)
        if online:
            self.beat()

    def beat(self, age=0, **more):
        store.set_setting(dc.K_BEAT, {"at": time.time() - age, "name": "La Central", "guilds": 1, "error": "", "pid": 42,
                                      "channels": [{"id": ROOM, "name": "room", "guild": "Desk"}], **more})

    def outbox(self):
        con = store.connect()
        try:
            return con.execute("SELECT kind, sent_at, attempts, error FROM discord_outbox ORDER BY id").fetchall()
        finally:
            con.close()


class SettingsTest(DiscordCase):
    def test_bad_values_are_refused_and_the_old_one_stays(self):
        dc.set_setting("channels", ROOM)
        for name, value in (("webhook", "https://evil.example/api/webhooks/1/x"), ("webhook", "http" + HOOK[5:]), ("channels", "general"),
                            ("post_channel", f"{ROOM},{POST}"), ("bot_token", "not a token!")):
            self.assertTrue(dc.set_setting(name, value).get("error"), (name, value))
        self.assertEqual(dc.channel_ids(), [ROOM])
        self.assertEqual((dc.webhook_url(), dc.bot_token()), ("", ""))

    def test_channel_links_and_lists(self):
        dc.set_setting("channels", f"https://discord.com/channels/999999999999999999/{ROOM}, <#{POST}>")
        self.assertEqual(dc.channel_ids(), [ROOM, POST])

    def test_refused_token_is_not_saved(self):
        self.answers = [(401, None)]
        self.assertEqual(dc.set_setting("bot_token", TOKEN)["error"], dc.REJECTED)
        self.assertEqual(dc.bot_token(), "")

    def test_nothing_secret_comes_back(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            shown = [dc.set_setting("bot_token", TOKEN), dc.set_setting("webhook", HOOK), dc.status(), dc.get_feed(5)]
        self.assertNotIn("secret-part", json.dumps(shown) + out.getvalue())
        self.assertNotIn("abc-DEF_123", json.dumps(shown) + out.getvalue())

    def test_invite_link_asks_for_four_permissions(self):
        store.set_setting(dc.K_TOKEN, TOKEN)
        self.assertIn(f"client_id={BOT_ID}&scope=bot+applications.commands&permissions=84992", dc.invite_url())

    def test_dropping_a_channel_drops_its_messages(self):
        dc.set_setting("channels", f"{ROOM},{POST}")
        dc.ingest(message(1), message(2, channel=POST))
        dc.set_setting("channels", POST)
        self.assertEqual(len(dc.recent_messages(24)), 1)


class ReadingTest(DiscordCase):
    def test_score_and_tickers_are_worked_out_once(self):
        dc.ingest(message(text="loading NVDA calls"))
        m = dc.recent_messages(24)[0]
        self.assertEqual(m["tickers"], ["NVDA"])
        self.assertGreater(m["score"], 0.3)

    def test_edit_replaces_and_delete_removes(self):
        first = message(text="NVDA calls")
        dc.ingest(first)
        dc.ingest({**first, "content": "NVDA puts"})
        rows = dc.recent_messages(24)
        self.assertEqual((len(rows), rows[0]["content"]), (1, "NVDA puts"))
        self.assertLess(rows[0]["score"], 0)
        dc.forget(first["id"])
        self.assertEqual(dc.recent_messages(24), [])

    def test_old_messages_are_deleted(self):
        dc.ingest(message(1, ago=8 * dc.DAY), message(2))
        self.assertEqual(len(dc._stored("ORDER BY ts", ())), 1)

    def test_api_message_becomes_plain_text(self):
        raw = {"id": message()["id"], "type": 0, "author": {"id": "5", "username": "bo", "global_name": "Bo Li"},
               "content": "<@7> look <:fire:123456789012345678> <#1> <@&9>", "mentions": [{"id": "7", "username": "ana", "global_name": "Ana Ruiz"}],
               "attachments": [{"content_type": "image/png"}, {"content_type": "image/png"}], "embeds": [{"title": "SPY puts are cheap"}]}
        row = dc.from_api(raw, ROOM, "room")
        dc.ingest(row)
        m = dc.recent_messages(24)[0]
        self.assertEqual(m["content"], "@Ana\u00a0Ruiz look :fire: #channel @role [2 images] [SPY puts are cheap]")
        self.assertIsNone(m["score"])           # a shared link's title is not the member's opinion
        self.assertIsNone(dc.from_api({**raw, "type": 7}, ROOM, "room"))

    def test_followed_channel_post_counts_and_names_the_admin(self):
        dc.set_setting("admins", "KingBee, Mike")
        raw = {"id": message()["id"], "type": 0, "webhook_id": "42", "flags": 2,
               "message_reference": {"guild_id": "100", "channel_id": "200"},
               "author": {"id": "42", "username": "Some Room #alerts", "bot": True},
               "content": "Mike: NVDA 190c over 186"}
        row = dc.from_api(raw, ROOM, "feed")
        self.assertFalse(row["bot"])
        self.assertEqual(row["author"], "Mike via Some Room #alerts")
        plain = dc.from_api({**raw, "content": "SPY puts here"}, ROOM, "feed")
        self.assertEqual(plain["author"], "Some Room #alerts")
        hook = {k: v for k, v in raw.items() if k not in ("flags", "message_reference")}
        self.assertTrue(dc.from_api(hook, ROOM, "feed")["bot"])     # an ordinary webhook stays a bot

    def test_messages_deleted_while_away_are_dropped(self):
        rows = [message(i, ago=100 * i) for i in range(1, 6)]
        dc.ingest(*rows)
        dc.reconcile(ROOM, "room", [r["id"] for r in rows if r is not rows[2]])
        self.assertEqual(len(dc.recent_messages(24)), 4)

    def test_feed_is_empty_and_says_why_when_nothing_is_connected(self):
        feed = dc.get_feed(10)
        self.assertEqual((feed["connected"], feed["messages"]), (False, []))
        self.assertTrue(feed["message"])


class PostingTest(DiscordCase):
    def test_empty_and_long_posts_are_refused(self):
        self.connect()
        self.assertIn("Write something", dc.post_message("  ")["error"])
        self.assertIn("1900", dc.post_message("x" * 1901)["error"])
        self.assertEqual(self.calls, [])

    def test_route_order(self):
        self.assertEqual(dc.post_message("hi")["error"], dc.NO_ROUTE)
        store.set_setting(dc.K_WEBHOOK, HOOK)
        self.assertEqual(dc.post_message("hi"), {"ok": True, "queued": False, "error": None})
        self.assertEqual(self.calls[-1][1], HOOK)
        self.connect()
        dc.post_message("hi")
        self.assertTrue(self.calls[-1][1].endswith(f"/channels/{POST}/messages"))
        self.beat()
        n = len(self.calls)
        with patch.object(dc, "WAIT_FOR_BOT", 0):
            self.assertEqual(dc.post_message("hi"), {"ok": True, "queued": True, "error": None})
        self.assertEqual(len(self.calls), n)

    def test_nothing_can_ping(self):
        self.connect()
        dc.post_message("@everyone look")
        self.assertEqual(self.calls[-1][2]["allowed_mentions"], {"parse": []})

    def test_a_refusal_is_reported_in_plain_words(self):
        self.connect()
        self.answers = [(403, {"code": 50013})]
        out = dc.post_message("hi")
        self.assertFalse(out["ok"])
        self.assertIn("Send Messages", out["error"])

    def test_outbox_retries_then_gives_up(self):
        self.connect(online=True)
        dc._enqueue("message", {"content": "x"}, None, direct=False)
        real = time.time
        for attempt, wait in enumerate((0, 5, 30, 120, 600)):
            with patch.object(time, "time", side_effect=lambda w=wait: real() + w + 1):
                rows = dc.outbox_take()
                self.assertEqual(len(rows), 1, attempt)
                dc.outbox_done(rows[0]["id"], "no")
                self.assertEqual(dc.outbox_take(), [])
        with patch.object(time, "time", side_effect=lambda: real() + 5000):
            self.assertEqual(dc.outbox_take(), [])
        self.assertEqual(self.outbox()[0][2:], (5, "no"))

    def test_outbox_drops_what_is_six_hours_old(self):
        self.connect(online=True)
        dc._enqueue("message", {"content": "x"}, None, direct=False)
        real = time.time
        with patch.object(time, "time", side_effect=lambda: real() + 7 * 3600):
            self.assertEqual(dc.outbox_take(), [])

    def test_digest_goes_out_once_per_slot(self):
        self.connect()
        store.set_setting(dc.K_DIGESTS, True)
        for ts in (1782219900.0, 1782220500.0, 1782246000.0):       # 9:05 AM, 9:15 AM and 4:20 PM on a Tuesday
            with patch.object(time, "time", return_value=ts):
                dc.on_agent_pass(STATE)
        self.assertEqual([r[0] for r in self.outbox()], ["digest", "digest"])

    def test_no_digest_on_weekends_or_when_off(self):
        self.connect()
        with patch.object(time, "time", return_value=1782219900.0):
            dc.on_agent_pass(STATE)
        store.set_setting(dc.K_DIGESTS, True)
        with patch.object(time, "time", return_value=1782219900.0 - 2 * dc.DAY):
            dc.on_agent_pass(STATE)
        self.assertEqual(self.outbox(), [])

    def test_simulated_alerts_never_leave(self):
        self.connect()
        alert = {"type": "WHALE_BLOCK", "priority": "HIGH", "body": "x",
                 "data": {"ticker": "NVDA", "direction": "bullish", "size_usd": 5e7, "alerted_at": "1", "simulated": True}}
        unmarked = {**alert, "data": {k: v for k, v in alert["data"].items() if k != "simulated"}}
        self.assertEqual(dc.relay_alerts([alert, unmarked])["sent"], 0)
        self.assertEqual(self.calls, [])
        real = {**alert, "data": {**alert["data"], "simulated": False}}
        self.assertEqual(dc.relay_alerts([real, alert])["sent"], 1)
        self.assertEqual(dc.relay_alerts([real])["sent"], 0)

    def test_outside_text_cannot_format_or_link(self):
        self.assertEqual(dc.plain("**[click](http://x)** @everyone"), r"\*\*(click)(http://x)\*\* @everyone")
        self.assertEqual(dc.linked("a", "javascript:alert(1)"), "a")

    def test_split_drawing(self):
        lines = dc.split_text(0.19, -0.17, -0.36).split("\n")
        self.assertLess(lines[1].index("R"), lines[1].index("N"))
        self.assertIn("N news +19", lines[3])
        self.assertIn("gap 36", lines[3])
        self.assertNotIn("gap", dc.split_text(0.19, None, None))


class SupervisorTest(DiscordCase):
    def test_a_running_bot_is_not_started_twice(self):
        self.connect(online=True)
        with patch.object(dc, "library", return_value=True), patch.object(dc, "_start_bot") as start:
            dc._tick(time.time())
            start.assert_not_called()
            self.beat(age=60)
            dc._tick(time.time())
            start.assert_called_once()

    def test_refused_token_is_left_alone_until_it_changes(self):
        self.connect()
        dc._sup.update(token=TOKEN, proc=None)
        dc._reap(dc.EXIT_REJECTED, time.time())
        with patch.object(dc, "library", return_value=True), patch.object(dc, "_start_bot") as start:
            dc._tick(time.time())
            start.assert_not_called()
            self.assertEqual(dc.status()["message"], dc.REJECTED)
            dc.set_setting("bot_token", TOKEN + "2")
            dc._tick(time.time())
            start.assert_called_once()

    def test_crashes_back_off(self):
        self.connect()
        waits = []
        for _ in range(8):
            dc._sup["started"] = 1000.0
            with contextlib.redirect_stdout(io.StringIO()):
                dc._reap(1, 1000.0)
            waits.append(dc._sup["start_at"] - 1000.0)
        self.assertEqual(waits, [5, 10, 20, 40, 80, 160, 300, 300])

    def test_reads_over_rest_without_the_library(self):
        self.connect()
        raw = {"id": message()["id"], "type": 0, "author": {"id": "5", "username": "bo"}, "content": "SPY calls"}
        self.answers = [(200, {"name": "room", "guild_id": "9"}), (200, {"name": "Desk"}), (200, [raw])]
        with patch.object(dc, "library", return_value=False):
            dc._tick(time.time())
            st = dc.status()
        self.assertEqual(len(dc.recent_messages(24)), 1)
        self.assertEqual(st["state"], "live")
        self.assertIn("pip install discord.py", st["message"])

    def test_missing_intent_is_named(self):
        self.connect()
        raw = {"id": message()["id"], "type": 0, "author": {"id": "5", "username": "bo"}, "content": ""}
        self.answers = [(200, {"name": "room"}), (200, {}), (200, [raw])]
        with patch.object(dc, "library", return_value=False):
            dc._tick(time.time())
            self.assertEqual(dc.status()["message"], dc.INTENT)

    def test_a_hidden_channel_does_not_hide_the_others(self):
        self.connect(online=True)
        self.beat(note="The bot cannot see channel 3.")
        st = dc.status()
        self.assertEqual((st["state"], st["message"]), ("live", "Reading #room. The bot cannot see channel 3."))


if __name__ == "__main__":
    unittest.main()
