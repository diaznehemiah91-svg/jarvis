import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.trading import lexicon

KNOWN = ("NVDA AMD AVGO INTC ARM SNPS CDNS TSM ASML AMAT MU SMCI DELL HPE VRT ETN MOD ANET CSCO CEG NEE GEV VST EMR LIN AAPL "
         "MSFT GOOGL AMZN META PLTR CRM NOW SNOW ORCL ADBE TSLA RIVN IONQ RGTI SPY QQQ COIN F T GM IT ON ALL REAL OPEN SO GO NET "
         "BE CAN SEE PLAY").split()

UP, DOWN, NONE = 1, -1, None

HEADLINES = [
    ("Nvidia beats earnings estimates, raises outlook on AI demand", UP),
    ("Micron guides above the Street as memory prices keep climbing", UP),
    ("Intel cuts guidance, shares slide in extended trading", DOWN),
    ("Tesla recalls 1.2 million vehicles over steering issue", DOWN),
    ("Apple hits record high as iPhone demand tops expectations", UP),
    ("Fed holds rates steady, signals two cuts next year", NONE),
    ("Stocks slide after hotter-than-expected inflation report", DOWN),
    ("Jobless claims fall to lowest level since March", UP),
    ("DOJ opens antitrust probe into Nvidia", DOWN),
    ("Boeing wins $20 billion order from Emirates", UP),
    ("Eli Lilly drug fails late-stage trial", DOWN),
    ("FDA approves Vertex pain drug", UP),
    ("Broadcom announces $10 billion buyback, hikes dividend", UP),
    ("Meta to lay off 5% of workforce", DOWN),
    ("Oracle upgraded to buy at Citi", UP),
    ("Morgan Stanley downgrades Snowflake to equal weight", DOWN),
    ("Super Micro plunges after auditor resigns", DOWN),
    ("Rivian narrows quarterly loss", UP),
    ("GE Vernova loss widens as wind costs mount", DOWN),
    ("Oil prices fall 3% on demand worries", DOWN),
    ("Microsoft shares dip despite strong cloud growth", DOWN),
    ("Wall Street ends mixed as traders await jobs data", NONE),
    ("Is Tesla stock a buy?", NONE),
    ("Goldman cuts price target on Apple to $180", DOWN),
    ("Inflation cools more than expected in November", UP),
    ("CPI comes in hotter than expected", DOWN),
    ("Fed cuts rates by a quarter point", UP),
    ("Company avoids bankruptcy with last-minute deal", UP),
    ("Shares of Dell not falling as much as feared", UP),
    ("Amazon fails to win dismissal of antitrust suit", DOWN),
    ("CrowdStrike outage triggers lawsuits", DOWN),
    ("S&P 500 closes at record, Nasdaq jumps 1.5%", UP),
    ("Adobe forecast disappoints Wall Street", DOWN),
    ("Quantum stocks sink as Rigetti prices share offering", DOWN),
    ("How to watch the Nvidia keynote", NONE),
    ("UnitedHealth names new CEO", NONE),
]

MESSAGES = [
    ("long NVDA 140", UP), ("NVDA 140c 1/16", UP), ("short TSLA here", DOWN), ("SPY 680p for tomorrow", DOWN),
    ("bought more AMD calls", UP), ("bought puts on QQQ", DOWN), ("loading up on dips", UP),
    ("SPY over 690 we go", UP), ("spy under 680 looks ugly for bulls", DOWN), ("rejected at 142 again", DOWN),
    ("NVDA breaking out", UP), ("AMD breaking down below VWAP", DOWN), ("trimmed half my calls, letting the rest ride", UP),
    ("stopped out of my calls", DOWN), ("stopped out on TSLA puts", UP), ("not bullish here", DOWN), ("I'm not shorting this", UP),
    ("bear trap", UP), ("bull trap", DOWN), ("RIP bears", UP), ("rip my calls", DOWN), ("NVDA ripping", UP), ("\U0001F680\U0001F680", UP),
    ("this is going to zero, puts printing", DOWN), ("higher lows all morning", UP), ("dead cat bounce imo", DOWN),
    ("bounced off support at 675", UP), ("lost support, flush coming", DOWN), ("hedged with some spy puts", DOWN),
    ("short squeeze incoming", UP), ("shorts are covering", UP), ("if it breaks 500 I'm buying calls", UP),
    ("down 30% on my calls", DOWN), ("we're red again", DOWN), ("selling cash secured puts on AAPL", UP), ("don't buy this", DOWN),
]

NO_OPINION = [
    "good morning everyone", "gm", "what's everyone watching today", "CPI at 8:30 tomorrow", "nice call on that one",
    "happy friday, have a great long weekend", "earnings call is at 5pm", "put in an order for lunch", "took profits on my puts",
    "sold my calls", "covered my short", "calls or puts?", "how long are you holding?", "short term I like it", "thanks!",
    "setting my stop loss at 139", "that was a tough call",
]

TICKERS = [
    ("$NVDA to 150", ["NVDA"]), ("nvda 140p for friday", ["NVDA"]), ("spy 733 calls", ["SPY"]), ("long amd", ["AMD"]),
    ("nvidia and micron leading", ["NVDA", "MU"]), ("NOW is the time to buy", []), ("we are ALL IN on this", []), ("I am on it", []),
    ("the CEO said CPI and FOMC matter", []), ("ARM looks good, adding ARM 150c", ["ARM"]), ("raise your arm", []),
    ("$ON and $NOW", ["ON", "NOW"]), ("SNOW calls printing", ["SNOW"]), ("snow day tomorrow", []), ("that is so meta", []),
    ("Meta plans to cut costs", ["META"]), ("coin flip here", []), ("Coinbase beats", ["COIN"]), ("GM everyone", []),
    ("GM reports strong sales", ["GM"]), ("EVERYTHING IS DUMPING RIGHT NOW GET OUT", []), ("apple pie recipe", []),
    ("Apple unveils new iPad", ["AAPL"]), ("(NASDAQ: SMCI) falls", ["SMCI"]), ("Goldman Sachs raises Nvidia target", ["NVDA"]),
    ("S&P 500 closes higher", ["SPY"]), ("target price raised", []), ("Snap back to reality", []), ("RIP to my account", []),
    ("EOD target 690 on SPY", ["SPY"]), ("$goog and $googl", ["GOOGL"]), ("check https://x.com/NVDA/status/1", []),
    ("F 12c looks good", ["F"]), ("it was an F grade", []), ("BRK.B at highs", ["BRK.B"]),
]


class LexiconTest(unittest.TestCase):
    def test_headlines(self):
        for text, want in HEADLINES:
            score, why = lexicon.headline_score(text)
            got = UP if score > 0.1 else DOWN if score < -0.1 else NONE
            self.assertEqual(got, want, f"{text}: {score} from {why}")

    def test_why_names_the_words(self):
        self.assertIn("raises outlook", lexicon.headline_score("Nvidia raises outlook")[1])
        self.assertEqual(lexicon.headline_score("How to watch the keynote"), (0.0, ""))

    def test_source_label_counts(self):
        plain = lexicon.headline_score("Company holds investor day")[0]
        self.assertGreater(lexicon.headline_score("Company holds investor day", tone=1)[0], plain + 0.3)
        self.assertLess(lexicon.headline_score("Company holds investor day", tone=-1)[0], plain - 0.3)

    def test_messages(self):
        for text, want in MESSAGES:
            score = lexicon.room_score(text)
            self.assertIsNotNone(score, text)
            self.assertGreater(score * want, 0.05, f"{text}: {score}")

    def test_small_talk_has_no_score(self):
        for text in NO_OPINION:
            score = lexicon.room_score(text)
            self.assertTrue(score is None or abs(score) < 0.05, f"{text}: {score}")

    def test_questions_and_conditions_weigh_less(self):
        self.assertLess(lexicon.room_score("buying NVDA?"), lexicon.room_score("buying NVDA"))
        self.assertLess(lexicon.room_score("long if it breaks 500"), lexicon.room_score("long, it broke 500"))

    def test_each_ticker_takes_its_own_opinion(self):
        def read(text):
            return lexicon.room_by_ticker(text, lexicon.tickers_in(text, KNOWN))
        out = read("long NVDA, short AMD")
        self.assertGreater(out["NVDA"], 0.3)
        self.assertLess(out["AMD"], -0.3)
        self.assertEqual(set(read("NVDA AMD MU all ripping")), {"NVDA", "AMD", "MU"})
        self.assertEqual(set(read("out of TSLA, into PLTR calls")), {"PLTR"})

    def test_tickers(self):
        for text, want in TICKERS:
            self.assertEqual(lexicon.tickers_in(text, KNOWN), want, text)

    def test_long_messages_stay_fast(self):
        import time
        text = "a my the of on 12 " * 110 + "calls puts"
        t = time.perf_counter()
        lexicon.room_score(text)
        lexicon.tickers_in(text, KNOWN)
        self.assertLess(time.perf_counter() - t, 0.5)


if __name__ == "__main__":
    unittest.main()
