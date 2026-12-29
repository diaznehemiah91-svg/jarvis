import asyncio
import os
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import discord
    import central_bot as cb
except ImportError:
    raise unittest.SkipTest("discord.py is not installed")

from engine.trading import central_agent, store
from engine.trading import discord_client as dc
from engine.trading.db_schema import init_trading_db

NOW = time.time()


def state(**changes):
    out = {
        **{k: v for k, v in central_agent._state.items()}, "generated_at": NOW, "status": "ok", "message": "",
        "news": {"score": 0.19, "n": 46, "label": "Leaning bullish", "bull": 20, "bear": 9, "flat": 17},
        "room": {"connected": True, "score": -0.17, "n": 38, "authors": 11, "label": "Leaning bearish", "bull": 9, "bear": 21,
                 "messages": 90, "window_hours": 24, "message": ""},
        "compare": {"state": "opposite", "gap": -0.36, "text": "The news leans bullish while your room leans bearish."},
        "tickers": [{"ticker": "NVDA", "news": -0.31, "news_n": 9, "room": 0.42, "room_n": 14, "authors": 6, "mentions": 15, "gap": 0.73,
                     "state": "opposite", "price": 1, "chg_pct": 1,
                     "headline": {"headline": "Nvidia [chips] draw scrutiny", "url": "https://example.com/a b)", "source": "CNBC", "ts": NOW}},
                    {"ticker": "KO", "news": 0.1, "news_n": 1, "room": None, "room_n": 0, "authors": 0, "mentions": 0, "gap": None,
                     "state": "not_enough", "price": None, "chg_pct": None, "headline": None}],
        "headlines": [{"id": "1", "headline": "Nvidia [chips] draw scrutiny", "summary": "", "url": "https://example.com/a", "source": "CNBC",
                       "ts": NOW, "score": -0.46, "tickers": ["NVDA"], "weight": 0.8, "why": "scrutiny"}],
        "sources": [{"id": "a", "name": "CNBC", "state": "ok", "count": 12, "message": ""},
                    {"id": "b", "name": "Finnhub", "state": "error", "count": 0, "message": "Finnhub did not answer."}],
    }
    return {**out, **changes}


class BotCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        env = {k: "" for k in ("DISCORD_BOT_TOKEN", "DISCORD_WEBHOOK_URL", "DISCORD_CHANNEL_ID", "DISCORD_POST_CHANNEL_ID")}
        self.patches = [patch.object(store, "DB_PATH", os.path.join(self._dir.name, "t.db")), patch.dict(os.environ, env)]
        for p in self.patches:
            p.start()
        init_trading_db(store.DB_PATH)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._dir.cleanup()

    def know(self, **changes):
        store.cache_set("central:state", state(**changes))
        store.cache_set("central:board", {"NVDA": {"price": 1234.5, "chg_pct": -1.5, "ts": NOW, "at": NOW, "source": "webull",
                                                   "ext": {"price": 1240.0, "chg_pct": 0.45, "session": "pre"}}})

    def check(self, card):
        """Discord's limits for a card."""
        self.assertIsInstance(card, dict, card)
        e = discord.Embed.from_dict(card)
        self.assertLessEqual(len(e), 6000)
        self.assertLessEqual(len(e.title), 256)
        for f in e.fields:
            self.assertTrue(0 < len(f.value) <= 1024 and 0 < len(f.name) <= 256, f)
        self.assertEqual(card["footer"]["text"], "LA CENTRAL SRT")
        return str(card)


class AnswersTest(BotCase):
    def test_without_the_dashboard(self):
        for answer in (cb.answer_pulse(), cb.answer_split("NVDA"), cb.answer_headlines(), cb.answer_room()):
            self.assertEqual(answer, cb.NO_PICTURE)
        self.assertIn("no price", cb.answer_quote("NVDA"))
        self.check(cb.answer_health([]))

    def test_every_answer_fits(self):
        self.know()
        text = self.check(cb.answer_pulse())
        self.assertIn("+19", text)
        self.assertIn("\u221217", text)
        self.assertIn("point opposite ways", text)
        split = self.check(cb.answer_split("$nvda"))
        self.assertIn("14 opinions, 6 people", split)
        self.assertIn("$1,234.50", split)
        self.assertIn("(chips)", split)                       # brackets cannot start a link
        self.assertIn("pre-market", self.check(cb.answer_quote("nvda")))
        self.assertIn("\u221246", self.check(cb.answer_headlines("NVDA")))
        self.assertIn("NVDA", self.check(cb.answer_room()))
        self.assertIn("Finnhub did not answer", self.check(cb.answer_health([{"id": "1", "name": "room", "guild": "Desk"}])))

    def test_thin_evidence_reads_as_such(self):
        self.know(compare={"state": "not_enough", "gap": None, "text": "Too early to compare."})
        card = self.check(cb.answer_pulse())
        self.assertIn("Not enough to compare yet", card)
        self.assertNotIn("gap 36", card)
        self.assertIn("not enough to compare yet", self.check(cb.answer_split("KO")))
        self.assertIn("mentioned", cb.answer_split("ZZZ"))

    def test_an_old_picture_says_its_age(self):
        self.know(generated_at=NOW - 7200)
        self.assertIn("Open the dashboard to refresh it", str(cb.answer_pulse()))

    def test_long_outside_text_still_fits(self):
        long = {"headline": "[x](http://y) " * 60, "url": "https://example.com/" + "a" * 480, "source": "S" * 200, "ts": NOW}
        rows = [{**state()["headlines"][0], **long, "id": str(i)} for i in range(20)]
        self.know(headlines=rows, tickers=[{**state()["tickers"][0], "headline": long}])
        self.check(cb.answer_headlines())
        self.check(cb.answer_split("NVDA"))


class CommandTest(BotCase, unittest.IsolatedAsyncioTestCase):
    def interaction(self):
        i = MagicMock()
        i.response.send_message = AsyncMock()
        i.response.is_done = MagicMock(return_value=False)
        i.id, i.channel_id = (int((NOW - 1420070400) * 1000) << 22) + 1, 111111111111111111
        i.user = types.SimpleNamespace(id=5, display_name="Ana")
        return i

    async def test_commands_are_valid_and_answer(self):
        self.know()
        bot = cb.CentralBot(True)
        commands = {c.name: c for c in bot.tree.get_commands()}
        self.assertEqual(set(commands), {"pulse", "split", "quote", "headlines", "room", "note", "central"})
        for c in commands.values():
            self.assertTrue(0 < len(c.description) <= 100)
            self.assertTrue(c.to_dict(bot.tree))
        for name, args in (("pulse", ()), ("split", ("NVDA",)), ("quote", ("NVDA",)), ("headlines", ()), ("room", ()), ("central", ())):
            i = self.interaction()
            await commands[name].callback(i, *args)
            sent = i.response.send_message.call_args.kwargs
            self.assertIsInstance(sent["embed"], discord.Embed, name)
            self.assertNotIn("ephemeral", sent)
        i = self.interaction()
        await commands["quote"].callback(i, "NOPE")
        self.assertTrue(i.response.send_message.call_args.kwargs["ephemeral"])

    async def test_note_reaches_the_dashboard(self):
        bot = cb.CentralBot(True)
        i = self.interaction()
        await next(c for c in bot.tree.get_commands() if c.name == "note").callback(i, "long NVDA over 140")
        m = dc.recent_messages(24)[0]
        self.assertEqual((m["author"], m["content"], m["tickers"]), ("Ana", "long NVDA over 140", ["NVDA"]))

    async def test_suggestions(self):
        self.know()
        self.assertEqual([c.value for c in await cb._suggest(None, "$n")], ["NVDA"])

    async def test_waiting_messages_are_sent_and_refusals_recorded(self):
        store.set_setting(dc.K_TOKEN, "t")
        store.set_setting(dc.K_POST, "222222222222222222")
        bot, channel = cb.CentralBot(True), MagicMock()
        channel.send = AsyncMock()
        with patch.object(bot, "get_channel", return_value=channel):
            dc._enqueue("message", {"content": "hi"}, None, direct=False)
            await bot._send_waiting()
            self.assertEqual(channel.send.call_args.kwargs["content"], "hi")
            answer = types.SimpleNamespace(status=403, reason="Forbidden")
            channel.send.side_effect = discord.Forbidden(answer, {"code": 50013, "message": "Missing Permissions"})
            dc._enqueue("message", {"content": "again"}, None, direct=False)
            await bot._send_waiting()
        self.assertEqual(dc._outbox_status()["waiting"], 0)
        self.assertIn("Send Messages", dc._outbox_status()["last_error"])
        self.assertTrue(bot.allowed_mentions.to_dict() == {"parse": []})

    async def test_refused_intent_falls_back_and_refused_token_ends(self):
        tried = []

        async def start(self, token, **_):
            tried.append(self.read_messages)
            raise discord.PrivilegedIntentsRequired(None) if self.read_messages else discord.LoginFailure("no")
        with patch.object(cb.CentralBot, "start", start):
            self.assertEqual(await cb._stay_connected("secret"), dc.EXIT_REJECTED)
        self.assertEqual(tried, [True, False])
        self.assertEqual(dc.heartbeat()["error"], dc.REJECTED)

    async def test_lost_connection_waits_before_trying_again(self):
        waits = []

        async def start(self, token, **_):
            raise OSError("no route")

        async def nap(seconds):
            waits.append(seconds)
            if len(waits) == 6:
                raise asyncio.CancelledError
        with patch.object(cb.CentralBot, "start", start), patch.object(cb.asyncio, "sleep", nap), patch("builtins.print"):
            with self.assertRaises(asyncio.CancelledError):
                await cb._stay_connected("secret")
        self.assertEqual(waits, [15, 30, 60, 120, 300, 300])
        self.assertEqual(dc.heartbeat()["error"], dc.UNREACHABLE)

    async def test_permissions_match_the_library(self):
        want = discord.Permissions(view_channel=True, send_messages=True, embed_links=True, read_message_history=True)
        self.assertEqual(dc.PERMISSIONS, want.value)


if __name__ == "__main__":
    unittest.main()
