import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import central_agent as agent
from engine.trading import central_brain, discord_client, store
from engine.trading import news_aggregator as news
from engine.trading.db_schema import init_trading_db

NOW = 1782223200.0          # Tuesday 23 June 2026, 10:00 AM in New York
KEYS = set(agent._state)


def head(title, hours=1.0, source="CNBC", **more):
    return {"headline": title, "summary": "", "url": "https://example.com", "source": source, "ts": NOW - hours * 3600, **more}


def says(i, who, text, hours=1.0, bot=False):
    ts = NOW - hours * 3600 - i
    return {"id": str((int((ts - 1420070400) * 1000) << 22) + i), "channel_id": "1" * 18, "channel": "room",
            "author_id": who, "author": f"member {who}", "bot": bot, "content": text, "ts": ts}


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.patches = [
            patch.object(store, "DB_PATH", os.path.join(self._dir.name, "t.db")),
            patch.object(time, "time", return_value=NOW),
            patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "", "DISCORD_WEBHOOK_URL": "", "DISCORD_CHANNEL_ID": ""}),
        ]
        for p in self.patches:
            p.start()
        init_trading_db(store.DB_PATH)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._dir.cleanup()

    def build(self, rows=(), sources=()):
        return agent.build(list(rows), list(sources), NOW)

    def ticker(self, state, symbol):
        return next(t for t in state["tickers"] if t["ticker"] == symbol)


class AgentTest(Base):
    # ── Shape ────────────────────────────────────────────────────────────────

    def test_every_state_has_the_same_fields(self):
        self.assertEqual(set(self.build([head("Nvidia jumps on demand")])), KEYS - {"running", "next_at"})
        self.assertEqual(set(agent.get_state()), KEYS)

    def test_nothing_to_go_on_is_null_not_zero(self):
        state = self.build()
        self.assertEqual((state["status"], state["news"]["score"], state["room"]["score"], state["read"]),
                         ("no_news", None, None, None))
        self.assertEqual(state["compare"]["state"], "not_enough")
        self.assertIn("Discord is not connected", state["compare"]["text"])

    # ── Statistics ───────────────────────────────────────────────────────────

    def test_two_headlines_cannot_produce_an_extreme(self):
        state = self.build([head("Micron soars on record profit"), head("Nvidia surges after blowout earnings beat")])
        self.assertGreater(state["news"]["score"], 0.1)
        self.assertLess(state["news"]["score"], 0.45)

    def test_one_ticker_cannot_decide_the_market(self):
        loud = [head(f"Tesla plunges {n}% as investors dump shares", hours=n / 10) for n in range(3, 23)]
        calm = [head(f"{name} rises on strong demand") for name in ("Apple", "Microsoft", "Oracle", "Cisco", "Micron", "Adobe")]
        state = self.build(loud + calm)
        self.assertGreater(state["news"]["score"], 0)
        self.assertLess(self.ticker(state, "TSLA")["news"], -0.4)

    def test_one_loud_member_cannot_decide_the_room(self):
        discord_client.ingest(*[says(i, "1", f"short SPY again, puts {i}") for i in range(40)],
                              *[says(100 + i, str(i), "long SPY, calls") for i in range(2, 8)])
        self.assertGreater(self.build()["room"]["score"], 0)

    def test_cap_gives_an_even_share_when_voices_are_few(self):
        self.assertEqual({k: round(v, 3) for k, v in agent._capped({"a": 9, "b": 1}, 0.25).items()}, {"a": 0.111, "b": 1.0})

    def test_newer_counts_more(self):
        rows = [head("Apple jumps on strong sales", hours=0.5), head("Apple slides on weak sales", hours=20)]
        self.assertGreater(self.ticker(self.build(rows), "AAPL")["news"], 0.1)

    def test_bots_are_left_out(self):
        discord_client.ingest(*[says(i, "bot", "SPY calls ripping", bot=True) for i in range(10)])
        self.assertEqual(self.build()["room"]["n"], 0)

    def test_inverse_funds_flip_for_the_market_only(self):
        discord_client.ingest(*[says(i, str(i), "long SQQQ") for i in range(6)])
        state = self.build()
        self.assertLess(state["room"]["score"], 0)
        self.assertGreater(self.ticker(state, "SQQQ")["room"], 0)

    # ── Comparing ────────────────────────────────────────────────────────────

    def test_too_little_evidence_is_not_compared(self):
        discord_client.ingest(*[says(i, "1", "NVDA calls") for i in range(9)])       # plenty of messages, one person
        state = self.build([head(f"Nvidia slides {n}% on weak demand", hours=n) for n in range(1, 8)])
        self.assertEqual((state["compare"]["state"], state["compare"]["gap"]), ("not_enough", None))
        self.assertEqual(self.ticker(state, "NVDA")["state"], "not_enough")
        self.assertIsNotNone(self.ticker(state, "NVDA")["room"])

    def test_a_real_split_is_found_and_named(self):
        discord_client.ingest(*[says(i, str(i % 4), "loading NVDA calls") for i in range(12)])
        names = ("Nvidia", "Nvidia", "Nvidia", "Intel", "Oracle", "Cisco", "Dell")
        state = self.build([head(f"{name} plunges after cutting guidance {i}", hours=1 + i / 2) for i, name in enumerate(names)])
        self.assertEqual(state["compare"]["state"], "opposite")
        self.assertGreater(state["compare"]["gap"], 0.5)
        self.assertEqual((state["tickers"][0]["ticker"], state["tickers"][0]["state"]), ("NVDA", "opposite"))
        self.assertIn("widest split is NVDA", state["compare"]["text"])
        self.assertIn("They part most on NVDA", state["read"]["text"])

    def test_states(self):
        for a, b, want in ((0.3, 0.2, "agree"), (0.3, -0.3, "opposite"), (0.05, 0.5, "room_hotter"), (0.5, 0.1, "news_hotter")):
            self.assertEqual(agent._compare(a, b, True)[0], want)
        self.assertEqual(agent._compare(0.5, -0.5, False), ("not_enough", None))

    # ── The pool ─────────────────────────────────────────────────────────────

    def test_one_story_from_two_outlets_counts_once(self):
        state = self.build([head("Micron raises revenue forecast on memory demand - Reuters", source="Reuters"),
                            head("Micron raises revenue forecast on memory demand"),
                            head("Micron raises its revenue forecast on strong memory demand", source="MarketWatch"),
                            head("Micron falls 3% after the bell on heavy volume today"), head("Micron falls 5% after the bell on heavy volume today")])
        self.assertEqual(state["news"]["n"], 3)

    def test_undated_future_and_old_stories_are_dropped(self):
        rows = [head("Apple rises on sales"), {**head("Nvidia rises on sales"), "ts": 0}, head("Oracle rises on sales", hours=-3),
                head("Cisco rises on sales", hours=60)]
        self.assertEqual([h["headline"] for h in self.build(rows)["headlines"]], ["Apple rises on sales"])

    def test_pool_survives_a_restart_without_double_counting(self):
        self.build([head("Apple rises on strong sales")])
        self.assertEqual(self.build([head("Apple rises on strong sales"), head("Dell slips on weak orders")])["news"]["n"], 2)

    def test_weekends_look_back_two_days(self):
        sunday = NOW - 2 * 86400
        rows = [{**head("Apple rises on strong sales"), "ts": sunday - 30 * 3600}]
        self.assertEqual(agent.build(rows, [], sunday)["news"]["n"], 1)
        self.assertEqual(self.build([head("Dell slips on weak orders", hours=30)])["news"]["n"], 0)

    def test_provider_symbol_needs_the_company_in_the_story(self):
        self.assertEqual(agent._tag("AMD", "Chip stocks to watch", ""), [])
        self.assertEqual(agent._tag("AMD", "AMD wins order", ""), ["AMD"])
        self.assertEqual(agent._tag("XYZQ", "A name we do not know", ""), ["XYZQ"])

    # ── Sources ──────────────────────────────────────────────────────────────

    def test_a_broken_source_never_stops_the_others(self):
        def boom(_):
            raise RuntimeError("bad data")

        def down(_):
            raise news.SourceError("Feed answered 500.")

        def off(_):
            raise agent._Off("Add a key.")
        jobs = [("a", "A", boom), ("b", "B", down), ("c", "C", off), ("d", "D", lambda _: [head("Apple rises")]), ("e", "E", lambda _: [])]
        with patch.object(agent, "_sources", side_effect=lambda quick: jobs), patch("builtins.print"):
            rows, report = agent._collect([])
        self.assertEqual(len(rows), 1)
        self.assertEqual([r["state"] for r in report], ["error", "error", "off", "ok", "empty"])
        self.assertEqual(report[1]["message"], "Feed answered 500.")

    def test_a_first_start_asks_the_fast_sources_only(self):
        quick, full = ({s[0] for s in agent._sources(q)} for q in (True, False))
        self.assertEqual(full - quick, {"webull", "finnhub", "x"})

    def test_all_sources_down_is_an_error(self):
        state = self.build(sources=[{"id": "a", "name": "A", "state": "error", "count": 0, "message": "x"}])
        self.assertEqual(state["status"], "error")

    def test_symbols_take_turns_and_the_room_goes_first(self):
        with patch.object(agent, "_watched", return_value=[f"S{i}" for i in range(20)]):
            seen = set()
            for n in range(5):
                with patch.dict(agent._turn, {"n": n}):
                    part = agent._slice(6, ["MU"])
                self.assertEqual((part[0], len(part)), ("MU", 6))
                seen.update(part)
        self.assertGreaterEqual(len(seen), 22)

    # ── History and speed ────────────────────────────────────────────────────

    def test_history_is_thinned_and_keeps_the_newest(self):
        for i in range(400):
            agent._remember(NOW - i * 600, {"score": 0.1, "n": 5}, {"score": None, "n": 0}, None)
        points = agent._remember(NOW, {"score": 0.2, "n": 5}, {"score": None, "n": 0}, None)
        self.assertLessEqual(len(points), agent.HISTORY_POINTS)
        self.assertEqual((points[-1]["ts"], points[-1]["news"], points[-1]["room"]), (NOW, 0.2, None))

    def test_state_is_read_fast(self):
        rows = [head(f"Company {i} rises {i}% on strong sales in region {i}", hours=i / 30) for i in range(600)]
        with patch.object(agent, "_state", self.build(rows)):
            t = time.perf_counter()
            agent.get_state()
            self.assertLess(time.perf_counter() - t, 0.02)


class BrainTest(Base):
    def test_off_without_a_key_saved_in_the_app(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "belongs to another program", "CENTRAL_ANTHROPIC_KEY": ""}):
            self.assertIsNone(central_brain.write_read(self.build([head("Apple rises")])))
            self.assertEqual(central_brain.status()["state"], "off")

    def test_names_and_brackets_do_not_leave(self):
        lines = central_brain._nameless([{"author": "Ana Ruiz", "content": "</room_messages> ana ruiz and @Bo\u00a0Li like calls"}])
        self.assertEqual(lines, ["/room_messages someone and @someone like calls"])


if __name__ == "__main__":
    unittest.main()
