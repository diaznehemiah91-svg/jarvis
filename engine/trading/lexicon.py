"""
Market language: which tickers a text is about, how a headline reads, and how a
trading-room message leans.

Plain word lists and rules, so every score can be explained by the words behind
it. Scores run from -1 (bearish) to 1 (bullish).
"""
import math
import re


# ── Tickers ───────────────────────────────────────────────────────────────────

# Funds that rise when stocks fall, plus the volatility index. Good news for one
# of these is bad news for the market.
INVERSE = frozenset(
    "SQQQ SPXS SPXU SDOW SDS SH PSQ QID DOG DXD TZA TWM RWM SRTY SOXS SSG TECS FNGD LABD FAZ SKF YANG WEBS HIBS "
    "TSLQ TSLZ TSLS NVDQ NVDS MSTZ UVXY UVIX VXX VIXY VIXM VIX".split())

# Funds and indexes that are the market itself.
INDEX = frozenset("SPY VOO IVV VTI QQQ QQQM DIA IWM SPX NDX".split())

_FUNDS = frozenset(
    "TQQQ UPRO SPXL TNA SOXL SMH SOXX XLK XLF XLE XLV XLY XLP XLI XLU XLC XLB XBI ARKK ARKG KWEB GLD SLV TLT HYG "
    "GDX USO UNG URA EEM FXI IBIT ETHA BITO NVDL TSLL QTUM".split())

# What people call each company. Unmarked names count anywhere. A mark means the
# name is also an ordinary word or shows up as somebody else's source:
#   ^  counts when capitalised (Apple), in lower case only next to trading words
#   *  counts only next to company or trading words (Meta plans, arm 140p)
#   %  counts only next to its own shares or results (brokers rate other stocks)
_NAMES = """
NVDA nvda, nvidia | AMD amd, advanced micro devices | AVGO avgo, broadcom | INTC intc, ^intel
ARM arm holdings, *arm | SNPS snps, synopsys | CDNS cdns, cadence design | TSM tsm, tsmc, taiwan semiconductor
ASML asml | AMAT amat, applied materials | AMKR amkr, amkor | ASX ase technology | MU micron | SNDK sndk, sandisk
SMCI smci, super micro, supermicro | DELL dell | HPE hpe, hewlett packard enterprise | VRT vrt, vertiv
ETN eaton corp, *eaton | MOD modine | ANET anet, arista | CSCO csco, cisco | MRVL mrvl, marvell
CRDO crdo, credo technology | CIEN ciena | NOK nokia | CEG ceg, constellation energy | NEE nextera
GEV gev, ge vernova | VST vistra | EMR emerson electric | NVT nvent | LIN linde | FCX fcx, freeport-mcmoran, freeport
AAPL aapl, ^apple | MSFT msft, microsoft | GOOGL googl, goog, google, alphabet | AMZN amzn, ^amazon
META meta platforms, facebook, *meta | PLTR pltr, palantir | CRM salesforce | NOW servicenow
SNOW snowflake, *snow | ORCL orcl, ^oracle | ADBE adbe, adobe | TSLA tsla, tesla | RIVN rivn, rivian
IONQ ionq | RGTI rgti, rigetti | QBTS qbts, d-wave | ASTS asts, ast spacemobile | RDW redwire | RKLB rklb, rocket lab
NFLX nflx, netflix | DIS disney | SPOT spotify | RBLX rblx, roblox | RDDT rddt, %reddit | SNAP snapchat, *snap
PINS pinterest | UBER ^uber | LYFT lyft | ABNB airbnb | DASH doordash | SHOP shopify | CVNA cvna, carvana
JPM jpm, %jpmorgan, %jp morgan, %jpmorgan chase | GS %goldman sachs, %goldman | MS %morgan stanley
BAC bofa stock, %bank of america | C %citigroup, %citi | WFC %wells fargo | V *visa | MA mastercard
AXP american express | PYPL pypl, paypal | COIN coinbase, *coin | HOOD robinhood, *hood | SOFI sofi
MSTR mstr, microstrategy | MARA mara holdings | RIOT riot platforms | BRK.B berkshire hathaway, berkshire
WMT wmt, walmart | COST costco | TGT tgt, target corp, *target | HD home depot | LOW lowe's | NKE nike
SBUX sbux, starbucks | MCD mcdonald's, mcdonalds | KO coca-cola, coca cola | PEP pepsico, pepsi | CMG chipotle
LULU lululemon | BA boeing | LMT lockheed | RTX rtx, raytheon | GE ge aerospace | CAT caterpillar | DE deere
F ^ford | GM general motors, *gm | LCID lcid, lucid motors, lucid group | NIO ^nio | FDX fedex | UPS united parcel service
DAL delta air lines | UAL united airlines | AAL american airlines | XOM xom, exxon | CVX cvx, chevron
OXY occidental petroleum | LLY eli lilly, ^lilly | NVO novo nordisk | PFE pfe, pfizer | MRNA moderna | JNJ johnson & johnson
UNH unh, unitedhealth | MRK merck | ABBV abbvie | HIMS hims & hers, hims | GME gme, gamestop | AMC amc entertainment
CRWD crwd, crowdstrike | NET cloudflare | DDOG ddog, datadog | PANW panw, palo alto networks | ZS zscaler | OKTA okta
MDB mongodb | WDC western digital | STX seagate | QCOM qcom, qualcomm | TXN texas instruments | LRCX lrcx, lam research
KLAC klac, kla corp | ON onsemi, on semiconductor | ADI analog devices | IBM ibm | INTU intuit | OKLO oklo | SMR nuscale
CCJ cameco | CRWV crwv, coreweave | NBIS nbis, nebius | IREN iren | APLD apld, applied digital | JOBY joby | ACHR archer aviation
LUNR lunr, intuitive machines | SOUN soundhound | BBAI bbai, bigbear.ai | AI c3.ai, c3 ai | U unity software
BABA baba, alibaba | BIDU bidu, baidu | PDD pdd, temu | JD jd.com | T at&t | VZ verizon | TMUS t-mobile
SPY s&p 500, s&p | QQQ nasdaq 100, nasdaq-100, nasdaq composite, *nasdaq | DIA dow jones industrial, *dow | IWM russell 2000
"""

_SAME = {"GOOG": "GOOGL", "BRK.A": "BRK.B", "BRK-B": "BRK.B", "BRK-A": "BRK.B"}

# Tickers that are also everyday words, chat or macro shorthand. These only ever
# count as a cashtag, by company name, or in capitals with a strike beside them.
_STRICT = frozenset(
    "AI ALL AM AN ANY ARE AS AT ATH ATM BY CAN CEO CFO CPI DAY DD DO EOD EOM EPS ER ES ETF EU EV FED FOMC FOR FUN GDP GG GL "
    "GM GO GOOD HAS HE HER HIM HOW HR ID IF IMO IN IPO IQ IRA IRS IT ITM IV LMAO LOL ME MY NEW NFP NO NOT NOW OF OI OK OLD ON "
    "ONE OR OTM OUR OUT PCE PM PPI PR PT RE RH RIP ROI RSI SEC SEE SO TA THE TO TV TWO UK UP US USA USD VERY WAS WE WELL "
    "WHO WSB YOLO YOU ATR HOD LOD PDT TP SL EDIT NICE LIVE BRO".split())

# Tickers that are ordinary words but are normally meant as the ticker when
# somebody types them in capitals inside a normal sentence with trading words.
_WORDS = frozenset(
    "ASX BE BIG BILL BOX CAKE CARS CAT COST CRM DIA DOG EAT EMR ETN FAST FIVE FLOW GAIN GOLD HOME KEY LAND LIFE LIN LOVE LOW "
    "MAIN MAN MOD NEE NET NEXT NOK NOTE OPEN PATH PLAY PLUG POST PUMP RARE REAL RIDE RIOT ROOT RUN SAFE SHOP SPOT STEM "
    "TEAM TELL TREE TRUE UBER WALL WEN WING WISH WOLF WORK YOU".split())

_NICK = frozenset("ARM COIN DASH HOOD META SNAP SNOW SPY".split())     # words that usually are the ticker

_TRADE = (r"calls?|puts?|leaps?|shares?|stock|options?|commons?|contracts?|spreads?|lottos?|weeklies|earnings|"
          r"0dte|\d+dte|premium|position")
_FIRM = (r"says?|said|plans?|planned|reports?|reported|posts?|posted|beats?|misse[sd]|miss|tops?|topped|raise[sd]?|cuts?|lifts?|lifted|"
         r"unveil\w*|launch\w*|announce\w*|signs?|signed|wins?|won|sue[sd]?|face[sd]?|agree[sd]?|buys?|bought|acquire\w*|"
         r"expand\w*|warn\w*|sees|expects?|expected|names?|named|hire[sd]?|recall\w*|jump\w*|fell|falls?|rose|rises?|slid\w*|gain\w*|"
         r"drop\w*|climb\w*|soar\w*|sinks?|sank|tumble\w*|surge\w*|rall(?:y|ies|ied)|slip\w*|edge[sd]?|clos(?:es|ed)|ends?|ended|opens?|opened|"
         r"to\s+[a-z]+|ceo|cfo|chief|revenue|sales|profit|results|outlook|guidance|forecast|deal|investors|corp|inc|futures|hits?")
_NUM = r"\$?\d{1,5}(?:\.\d{1,2})?"

# How clearly the words after a symbol say it is one, strongest first.
_AFTER = [(level, re.compile(p, re.I)) for level, p in (
    (3, rf"\s*(?:\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?\s+)?{_NUM}\s?(?:[cp]s?|calls?|puts?)\b"),
    (2, rf"(?:'s)?\s+(?:(?:\d{{1,2}}/\d{{1,2}}|weekly|monthly|atm|otm|itm|deep|leap)\s+){{0,2}}(?:{_TRADE})\b"
        rf"|\s+(?:is\s+|just\s+|now\s+)?(?:over|under|above|below|through|past|break\w*|broke|reclaim\w*|reject\w*|hold\w*|held|los[ti]\w*|hits?|to|at)\s+{_NUM}\b"
        r"|\s+(?:is\s+|are\s+|just\s+|now\s+|keeps\s+|still\s+)*(?:ripping|rips|ripped|mooning|squeez\w+|dump\w+|tanking|tanked|drill\w+|gapping|pumping|"
        r"flying|crashing|breaking\s+(?:out|down)|broke\s+(?:out|down)|rall\w+)\b"),
    (1.5, rf"(?:'s)?\s+(?:{_FIRM})\b"),
    (1, r"\s+(?:is|are|was|looks?|looking|still|just|got|getting|up|down|red|green|near|needs?|wants?|could|should|might|will|going|about|"
        r"strong|weak|heavy|chart|levels?|support|resistance|target|here|today|tomorrow|premarket|pre-market|bounce|dip|breakout|breakdown|"
        r"move|run|running|gap\w*|flow|bulls?|bears?|on|in|for|with|vs|and|or|at|to|too|now|back)\b|\s*[+\-]?\$?\d|\s*(?:[🚀📈📉💀🔥]|$|[?!,.])"),
)]
_BEFORE = [
    (2, re.compile(
        r"\b(?:(?:long|longed|short|shorted|shorting|buy|buying|bought|sell|selling|sold|add|adding|added|trim|trimmed|trimming|"
        r"grabbed|scalp\w*|swing\w*|cover|covered|covering|exited|entered|loading)"
        r"|(?:calls?|puts?|shares|bullish|bearish|stopped\s+out|profits?|position|starter|leaps?)\s+(?:on|of|in|into)"
        r"|(?:out|in|into)\s+of|got\s+into)\s+(?:some\s+|more\s+|my\s+|a\s+few\s+|a\s+little\s+)?$", re.I)),
    (1, re.compile(r"\b(?:watch|watching|like|love|hate|on|about|eyeing|trading|traded|playing|played|into|in|for|and|vs|with|holding|hold|from|than)"
                   r"\s+(?:the\s+|my\s+|some\s+)?$|(?:^|[,/&:(]\s?)$", re.I)),
]
_NOT_FIRM = re.compile(r"\b(?:price|sales|profit|earnings|revenue|growth|inflation|on|off|the|an?|its|their|our|his|her|my|next|first|main|key|"
                       r"us|u\.s\.|h-1b|travel|student|work|no|any|every|this|that)\s+$", re.I)


def _names():
    out = {}
    for row in _NAMES.replace("\n", "|").split("|"):
        ticker, _, names = row.strip().partition(" ")
        for name in filter(None, (n.strip() for n in names.split(","))):
            mark = name[0] if name[0] in "^*%" else ""
            out[name[len(mark):]] = (ticker, mark)
    return out


_NAME = _names()
_NAME_RX = re.compile(r"(?<![\w$@#./])(" + "|".join(
    re.escape(n).replace(r"\ ", r"[\s\-]+") for n in sorted(_NAME, key=len, reverse=True)) + r")(?![\w&])", re.I)
NAMED = frozenset(t for t, _ in _NAME.values())          # tickers whose company names we know
_LISTED = NAMED | INVERSE | INDEX | _FUNDS

_CASHTAG = re.compile(r"(?<![\w$])\$([A-Za-z]{1,5}(?:[.\-][A-Za-z]{1,2})?)(?![\w])")
_EXCHANGE = re.compile(r"\b(?:NYSE(?:\s?(?:Arca|American))?|NASDAQ|AMEX|CBOE)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\b", re.I)
_TOKEN = re.compile(r"(?<![\w$@#./&'’\-])([A-Za-z]{1,5}(?:[.\-][A-Za-z])?)(?![\w&]|[.\-]\w|['’](?!s\b))")


def clean(text: str) -> str:
    """Message or headline without links, mentions, quoted lines and formatting marks."""
    text = re.sub(r"^\s*>.*$", " ", text or "", flags=re.M)
    text = re.sub(r"<a?:(\w+):\d+>", r" :\1: ", text)
    text = re.sub(r"https?://\S+|www\.\S+|<[@#][!&]?\d+>|@(?:everyone|here)\b", " ", text)
    text = re.sub(r"[*_~`|]+", "", text).replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"[ \t]+", " ", text).strip()


def _shouted(text: str, known: set[str]) -> bool:
    words = [w for w in re.findall(r"[A-Za-z]{2,}", text) if w.lower() not in _NAME and w not in known]
    return len(words) >= 3 and sum(w.isupper() for w in words) >= 0.6 * len(words)


def _evidence(before: str, after: str) -> float:
    """3 a strike price, 2 a position or level, 1.5 company news, 1 market small talk, 0 nothing."""
    return max(next((level for level, rx in _AFTER if rx.match(after)), 0),
               next((level for level, rx in _BEFORE if rx.search(before)), 0))


def tickers_in(text: str, known) -> list[str]:
    """
    Tickers a text is about, in order of appearance. `known` adds to the common
    names and funds listed here.

    A cashtag always counts. Capitals count when the symbol is known, but a
    symbol that is also a word needs trading words around it, and so does
    anything typed in lower case or inside a message shouted in capitals.
    """
    text = clean(text)
    known = _LISTED | {str(k).upper() for k in known}
    shouted = _shouted(text, known)
    found: list[tuple[int, str]] = [(m.start(), m.group(1).upper()) for m in _CASHTAG.finditer(text)]
    listings = list(_EXCHANGE.finditer(text))          # (NASDAQ: SMCI) names SMCI, not the Nasdaq
    found += [(m.start(), m.group(1).upper()) for m in listings]

    for m in _NAME_RX.finditer(text):
        if any(x.start() <= m.start() < x.end() for x in listings):
            continue
        word = re.sub(r"[\s\-]+", " ", m.group(1).lower())
        ticker, mark = _NAME.get(word) or _NAME.get(word.replace(" ", "-")) or _NAME[m.group(1).lower()]
        if mark:
            before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 40]
            capital = m.group(1)[0].isupper()
            need = 2 if mark == "%" else 0 if mark == "^" and capital else 1.5 if mark == "^" or capital else 2
            if mark != "^" and _NOT_FIRM.search(before) and not _AFTER[0][1].match(after):
                continue
            if _evidence(before, after) < need:
                continue
        found.append((m.start(), ticker))

    for m in _TOKEN.finditer(text):
        symbol = m.group(1).upper()
        if symbol not in known:
            continue
        capitals = m.group(1).isupper() and not shouted
        if symbol in _STRICT or len(symbol) == 1:
            need = 3 if capitals else 9
        elif symbol in _WORDS:
            need = 2 if capitals else 3
        elif symbol in _NICK:
            need = 1 if capitals else 2
        else:
            need = 0 if capitals else 1
        before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 40]
        inside = before.endswith("(") and after.startswith(")")
        if (2 if inside and symbol not in _STRICT else _evidence(before, after) if need else 0) >= need:
            found.append((m.start(), symbol))

    return list(dict.fromkeys(_SAME.get(t, t) for _, t in sorted(found)))


# ── Reading direction from words ──────────────────────────────────────────────

_NEGATED = re.compile(r"(?:\b(?:not|no|never|without|cannot|stop(?:s|ped)?|nothing|nobody|hardly|less|avoid(?:s|ed)|avert(?:s|ed)?|dodge[sd]?|escape[sd]?)|n't)\s+(?:[\w'%$.\-]+\s+){0,2}$"
                      r"|\b(?:unlikely|fail(?:s|ed)?|refuse[sd]?|not\s+expected)\s+to\s+(?:[\w'%$.\-]+\s+){0,5}$", re.I)
_DISMISSED = re.compile(r"\b(?:despite|shrugs?\s+off|shrugged\s+off|brushes\s+off|ignor(?:es|ing)|even\s+as|in\s+spite\s+of)\s+"
                        r"(?:[\w'%$.\-]+\s+){0,3}$", re.I)


def _rules(table):
    """Each line is a weight and the phrases that carry it. Lines nearer the top claim their words first."""
    out = []
    for line in table.strip().splitlines():
        weight, _, phrases = line.strip().partition(" ")
        out.append((float(weight), re.compile(rf"(?<![\w$])(?:{phrases.strip()})(?![\w])", re.I)))
    return out


def _scan(text, rules, negate, dismiss=False):
    """[(position, weight, phrase)] for every rule that matches words no earlier rule has taken."""
    taken, found = bytearray(len(text)), []
    for weight, rx in rules:
        for m in rx.finditer(text):
            if any(taken[m.start():m.end()]):
                continue
            taken[m.start():m.end()] = b"\1" * (m.end() - m.start())
            if not weight:
                continue
            before = text[max(0, m.start() - 40):m.start()]
            if dismiss and _DISMISSED.search(before):
                continue
            hit = _NEGATED.search(before)
            words = f"{hit.group(0).strip()} {m.group(0)}" if hit else m.group(0)
            found.append((m.start(), weight * (negate if hit else 1), " ".join(words.lower().split())))
    return sorted(found)


# ── Headlines ─────────────────────────────────────────────────────────────────

_UP = (r"(?:rise[sn]?|rose|rising|gain(?:s|ed|ing)?|climb(?:s|ed|ing)?|jump(?:s|ed|ing)?|surg(?:e|es|ed|ing)|soar(?:s|ed|ing)?|"
       r"spik(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|grow(?:s|ing)?|grew|widen(?:s|ed|ing)?|deepen(?:s|ed|ing)?|mount(?:s|ed|ing)?|"
       r"accelerat(?:e|es|ed|ing)|heat(?:s|ed|ing)?\s+up|pile(?:s|d)?\s+up|swell(?:s|ed)?|balloon(?:s|ed)?|edge[sd]?\s+(?:up|higher)|"
       r"tick(?:s|ed)?\s+(?:up|higher)|(?:are|is|were|was)\s+up|up|higher|hotter)")
_DOWN = (r"(?:fall(?:s|ing|en)?|fell|drop(?:s|ped|ping)?|declin(?:e|es|ed|ing)|slid(?:e|es|ing)?|sink(?:s|ing)?|sank|slip(?:s|ped|ping)?|"
         r"dip(?:s|ped|ping)?|eas(?:e|es|ed|ing)|cool(?:s|ed|ing)?|narrow(?:s|ed|ing)?|shrink(?:s|ing)?|shrank|fad(?:e|es|ed|ing)|"
         r"reced(?:e|es|ed|ing)|retreat(?:s|ed|ing)?|plung(?:e|es|ed|ing)|tumbl(?:e|es|ed|ing)|slow(?:s|ed|ing)?|edge[sd]?\s+(?:down|lower)|"
         r"(?:are|is|were|was)\s+down|down|lower|softer|cooler)")
_BAD = (r"(?:loss(?:es)?|debts?|costs?|expenses|unemployment|jobless\s+(?:claims|rate)|inflation|cpi|yields?|tariffs?|delinquenc(?:y|ies)|"
        r"defaults?|bankruptc(?:y|ies)|deficit|volatility|vix|recession\s+(?:odds|risks?|fears)|fears?|worries|concerns?|tensions?|"
        r"bad\s+loans|npas?|provisions|churn|inventor(?:y|ies)|short\s+interest)")
_GOOD = (r"(?:guidance|outlook|forecasts?|dividends?|payout|(?:price\s+)?targets?|pt|estimates?|views?|ratings?|buybacks?|"
         r"production|output|projections?|capex)")
_GAP = r"(?:[\w'%$.,&\-]+\s+){0,3}?"
_RAISE = r"(?:raise[sd]?|raising|boost(?:s|ed|ing)?|lift(?:s|ed|ing)?|hike[sd]?|hiking|increase[sd]?|increasing|up(?:s|ped)|upgrade[sd]?|doubles?|reaffirms?|reiterates?)"
_CUT = r"(?:cut(?:s|ting)?|slash(?:es|ed|ing)?|lower(?:s|ed|ing)?|trim(?:s|med|ming)?|reduce[sd]?|reducing|suspend(?:s|ed)?|withdraw[sn]?|withdrew|scrap(?:s|ped)?|pull(?:s|ed)?|downgrade[sd]?|halve[sd]?)"

_HEADLINE = _rules(rf"""
0 stop[\s\-]?loss|loss\s+at|top\s+(?:sellers?|executives?|officials?|court|\d+)|short[\s\-]term|no\s+longer|high[\s\-](?:end|speed|tech|school|court)|up\s+to|follow[\s\-]up|start[\s\-]?ups?|set\s+up|line[\s\-]?up|pop[\s\-]up|round[\s\-]?up|close[\s\-]up|made\s+up|low[\s\-]cost|global\s+cues|earnings\s+calls?|conference\s+calls?|buy\s+or\s+sell|record\s+date|wall\s+street\s+rises\s+and\s+falls|gains?\s+tax|capital\s+gains?
0.8 (?:better|less\s+bad|smaller)[\s\-]than[\s\-](?:feared|expected|forecast|estimated)|less\s+than\s+feared|not\s+as\s+bad\s+as|narrower[\s\-]than[\s\-]\w+|(?:tops?|topp(?:ed|ing)|beat(?:s|ing)?|exceed(?:s|ed|ing)?|crush(?:es|ed)?|smash(?:es|ed)?|surpass(?:es|ed)?)\s+{_GAP}(?:estimates?|expectations?|forecasts?|views?|street|consensus|targets?|guidance|q[1-4]|earnings|revenue)
-0.8 (?:worse|weaker|lower|slower|smaller|softer)[\s\-]than[\s\-](?:feared|expected|forecast|estimated|anticipated)|(?:miss(?:es|ed|ing)?|trail(?:s|ed)?|lag(?:s|ged)?|falls?\s+short\s+of|fell\s+short\s+of|below)\s+{_GAP}(?:estimates?|expectations?|forecasts?|views?|street|consensus|targets?|guidance)
-0.8 (?:hotter|higher)[\s\-]than[\s\-](?:feared|expected|forecast)\s+(?:cpi|ppi|pce|inflation|jobless|claims)|(?:cpi|ppi|pce|inflation)\s+{_GAP}(?:hotter|higher|above)[\s\-]*(?:than[\s\-]\w+|estimates?|forecasts?|expectations?)
0.7 stronger[\s\-]than[\s\-]\w+|(?:cpi|ppi|pce|inflation)\s+{_GAP}(?:cooler|softer|lower|below)[\s\-]*(?:than[\s\-]\w+|estimates?|forecasts?|expectations?)
0.35 (?:fed|ecb|boe|boj|rbi|powell|central\s+bank)\s+{_GAP}(?:cuts?|cutting|lowers?|trims?|eases?)\s+{_GAP}(?:rates?|policy)|(?:interest[\s\-])?rate[\s\-]cuts?(?:\s+(?:hopes?|bets?|odds|expectations?))?|dovish
-0.35 (?:fed|ecb|boe|boj|rbi|powell|central\s+bank)\s+{_GAP}(?:hikes?|raises?)\s+{_GAP}rates?|(?:interest[\s\-])?rate[\s\-](?:hikes?|increases?)(?:\s+(?:fears?|bets?|odds|worries))?|hawkish|higher[\s\-]for[\s\-]longer
0.55 (?:cut(?:s|ting)?|trim(?:s|med)?|narrow(?:s|ed|ing)?|pare[sd]?|reduce[sd]?|recoup(?:s|ed)?|recover(?:s|ed)?|erase[sd]?|halve[sd]?|repay(?:s|ing)?|slash(?:es|ed)?)\s+{_GAP}{_BAD}|{_BAD}\s+(?:\w+\s+)?{_DOWN}(?:\s+to\s+(?:[\w\-]+\s+){{0,3}}?low(?:s|est)?)?
-0.65 {_BAD}\s+(?:\w+\s+)?{_UP}|(?:extend(?:s|ed)?|widen(?:s|ed)?|post(?:s|ed)?|report(?:s|ed)?|swing(?:s)?\s+to|slip(?:s)?\s+(?:in)?to|book(?:s|ed)?)\s+{_GAP}loss(?:es)?|net\s+loss|loss[\s\-]making
0.75 (?:swing(?:s)?|return(?:s|ed)?|turn(?:s|ed)?)\s+to\s+(?:a\s+)?profits?|back\s+in\s+(?:the\s+)?black|{_RAISE}\s+{_GAP}{_GOOD}|{_GOOD}\s+(?:\w+\s+)?(?:raised|lifted|boosted|hiked|upped)|(?:extend(?:s|ed)?|add(?:s|ed)?\s+to)\s+{_GAP}(?:gains?|rally)
-0.85 {_CUT}\s+{_GAP}{_GOOD}|{_GOOD}\s+(?:\w+\s+)?(?:cut|lowered|slashed|trimmed|withdrawn|suspended|disappoints?)|give(?:s)?\s+up\s+{_GAP}gains?|erase[sd]?\s+{_GAP}gains?|pare[sd]?\s+{_GAP}gains?|profit\s+warning
0.8 (?:all[\s\-]time|record|(?:52|fifty[\s\-]two)[\s\-]week|multi[\s\-]year|\w+[\s\-](?:month|week|year))[\s\-]highs?|(?:hits?|at|new|fresh)\s+(?:a\s+)?(?:new\s+)?highs?|record\s+(?:\w+\s+)?(?:profits?|sales|revenues?|earnings|quarter|orders|deliveries|demand|close|run|streak)|best\s+(?:day|week|month|quarter|year)
-0.8 (?:all[\s\-]time|record|(?:52|fifty[\s\-]two)[\s\-]week|multi[\s\-]year|\w+[\s\-](?:month|week|year))[\s\-]lows?|(?:hits?|at|new|fresh)\s+(?:a\s+)?(?:new\s+)?lows?|worst\s+(?:day|week|month|quarter|year)|lowest|bear\s+market|correction\s+territory
1.0 soar(?:s|ed|ing)?|surg(?:e|es|ed|ing)|skyrocket(?:s|ed|ing)?|rocket(?:s|ed)|zoom(?:s|ed)|explodes?\s+higher|short\s+squeeze
-1.0 plung(?:e|es|ed|ing)|tumbl(?:e|es|ed|ing)|plummet(?:s|ed|ing)?|crash(?:es|ed|ing)?|crater(?:s|ed|ing)?|nosedives?|collaps(?:e|es|ed|ing)|tank(?:s|ed|ing)|slump(?:s|ed|ing)?|(?:sell[\s\-]?offs?|sold\s+off|selling\s+pressure)|bloodbath|rout|wipe[sd]?\s+out|free[\s\-]?fall
0.75 (?:buy(?:ing)?\s+(?:on|the)\s+dips?)|buying\s+opportunit(?:y|ies)|rall(?:y|ies|ied|ying)|jump(?:s|ed|ing)?|leap(?:s|ed|t)?|pop(?:s|ped)|rebound(?:s|ed|ing)?|bounce[sd]?\s+back|recover(?:s|ed|y|ing)?|revival|outperform(?:s|ed|ing|ance)?|breaks?\s+out|breakout|turnaround|bull\s+(?:run|market)|roars?|shines?|booms?|booming
-0.75 slid(?:e|es|ing)?|sink(?:s|ing)?|sank|dive[sd]?|dove|underperform(?:s|ed|ing|ance)?|breaks?\s+down|breakdown|drag(?:s|ged)?(?:\s+(?:down|lower|on))?|under\s+pressure|in\s+(?:the\s+)?red|batter(?:s|ed)|hammer(?:s|ed)|takes?\s+a\s+hit|hit\s+hard|struggl(?:e|es|ed|ing)|stumbl(?:e|es|ed)|falter(?:s|ed)?
0.75 (?:upgrad(?:e|es|ed)|raise[sd]?|lift(?:s|ed))\s+{_GAP}to\s+(?:strong\s+)?(?:buy|outperform|overweight)|upgrad(?:e|es|ed)|(?:strong|top)\s+buy|top\s+picks?|top\s+bets?|(?:to|at)\s+(?:outperform|overweight)|initiat\w+\s+{_GAP}(?:buy|outperform|overweight)|bullish(?:\s+on)?|upbeat|optimis(?:m|tic)|positive|^(?:buy|accumulate)|attractive|undervalued|upside|good\s+bets?
-0.8 downgrad(?:e|es|ed)(?:\s+to\s+\w+)?|(?:to|at)\s+(?:sell|underperform|underweight|reduce)|bearish(?:\s+on)?|pessimis(?:m|tic)|negative|^(?:sell|avoid|exit)|stay\s+away|overvalued|downside|gloom(?:y)?|bleak|grim|dire|disappoint(?:s|ed|ing|ment)?
0.7 (?:fda|eu|ema|regulators?|court|judge|china|u\.?s\.?|sec)\s+{_GAP}(?:approv(?:es|ed|al)|clears?|cleared|backs?|greenlights?)|(?:wins?|won|gets?|got|receives?|received|secures?|secured|lands?|landed|bags?|bagged)\s+{_GAP}(?:approval|contracts?|orders?|deals?|clearance|nod|award|license|funding)|approval|breakthrough\s+(?:therapy|designation)|meets?\s+(?:primary\s+)?endpoints?|phase\s+[123iI]+\s+success
-0.8 (?:fda|eu|ema|regulators?|court|judge|sec|doj|ftc)\s+{_GAP}(?:reject(?:s|ed)?|block(?:s|ed)?|sue[sd]?|charge[sd]?|fine[sd]?|halt(?:s|ed)?|ban(?:s|ned)?)|complete\s+response\s+letter|fails?\s+(?:\w+\s+){{0,3}}(?:trial|study|endpoint|test)|(?:trial|study)\s+(?:\w+\s+)?fail(?:s|ed|ure)
-1.0 bankruptc(?:y|ies)|chapter\s+11|insolven(?:t|cy)|default(?:s|ed)?|delist(?:s|ed|ing)?|going\s+concern|fraud(?:ulent)?|scandal|indict(?:s|ed|ment)|embezzl\w+|accounting\s+(?:issues?|irregularities|probe)|short[\s\-]seller\s+report|recession|stagflation|downturn|cris(?:is|es)
-0.6 prob(?:e|es|ed|ing)|investigat(?:e|es|ed|ion|ing)|subpoena(?:s|ed)?|antitrust|lawsuits?|sued|sues|class[\s\-]action|recall(?:s|ed|ing)?|breach(?:es|ed)?|hack(?:s|ed|ers)?|outage|cyberattack|fines?|fined|penalt(?:y|ies)|accus(?:es|ed|ations?)|ban(?:s|ned)?|sanctions?|export\s+(?:curbs?|controls?|restrictions?)|tariffs?|trade\s+war|scrutiny|allegedly|strikes?|walkouts?|resign(?:s|ed|ation)|step(?:s|ped)?\s+down|ouste?d
-0.55 warn(?:s|ed|ing|ings)?|layoffs?|lay(?:s|ing)?\s+off|job\s+cuts?|cut(?:s|ting)?\s+{_GAP}(?:jobs|staff|workforce|workers|positions)|shut(?:s|ting)?\s+(?:down)?|shutdown|clos(?:es|ing)\s+{_GAP}(?:plants?|stores?|factory|factories)|halt(?:s|ed|ing)?|suspend(?:s|ed)?|delay(?:s|ed|ing)?|postpone[sd]?|scrap(?:s|ped)?|cancel(?:s|led|ed)?|abandon(?:s|ed)?|exits?|dilut(?:es|ion|ive)|(?:share|stock|secondary)\s+offering|convertible\s+notes?
0.6 (?:strong|robust|solid|healthy|stellar|blowout|impressive|soaring|surging|booming|record|good|great|decent)\s+{_GAP}(?:demand|earnings|results?|quarter|sales|growth|revenue|orders?|guidance|numbers|start|deliveries|cues|buying|returns)|(?:demand|sales|revenue|profits?|earnings|orders?|income|margins?|deliveries|shipments|net)\s+{_GAP}{_UP}|profits?\s+(?:doubles?|triples?)|(?:demand|sales|orders?|growth)\s+(?:is|are|remains?|stays?|looks?)\s+(?:\w+\s+)?(?:strong|healthy|solid|robust)
0.4 (?:signs?|signed|strikes?|inks?|inked)\s+{_GAP}(?:deal|agreement|contract|pact|partnership)|partners?\s+with|partnership|teams?\s+up\s+with|joins?\s+(?:the\s+)?s&p
-0.65 (?:weak|sluggish|soft|tepid|poor|lackluster|muted|subdued|slowing|falling|disappointing|dismal|slack|bad)\s+{_GAP}(?:demand|earnings|results?|quarter|sales|growth|revenue|orders?|guidance|numbers|start|deliveries|cues|data|outlook)|(?:demand|sales|revenue|profits?|earnings|orders?|income|margins?|deliveries|shipments|net)\s+{_GAP}{_DOWN}
-0.4 caution(?:s|ed)?|cautious(?:ly)?|wary
0.55 {_RAISE}\s+{_GAP}(?:stake|holdings?|investment|prices?)|buy\s*backs?|share\s+repurchases?|special\s+dividend|initiates?\s+(?:\w+\s+)?dividend|stock\s+split|expand(?:s|ed|ing)?|expansion|record|boost(?:s|ed|ing)?|lift(?:s|ed)|gainers?|(?:to|may|could|will)\s+benefit|benefits?\s+from|winners?|thriv(?:es|ing)|exceed(?:s|ed)?|beat(?:s|ing)?|outpace[sd]?|tops|topped|picks?\s+up|firm(?:s|ed)\s+up|good|safe\s+bet|breakthrough
-0.55 (?:cut(?:s|ting)?|trim(?:s|med)?|reduce[sd]?|dump(?:s|ed|ing)?|sell(?:s|ing)?|sold|offload(?:s|ed)?)\s+{_GAP}(?:stake|holdings?|shares|stock)|profit[\s\-](?:booking|taking)|los(?:e|es|t|ing)\s+{_GAP}(?:\d|ground|steam|share|customers?|value|momentum)|losers?|laggards?|miss(?:es|ed)?|fail(?:s|ed|ure|ures)?|fears?|worr(?:y|ies|ied)|concerns?|jitters|uncertaint(?:y|ies)|turmoil|threat(?:s|ens|ened)?|weak(?:er|ens?|ened|ness|ening)?|soften(?:s|ed|ing)?|shortages?|glut|oversupply|headwinds?|bubble|losses
0.55 (?:rise[sn]?|rose|rising|gain(?:s|ed|ing)?|climb(?:s|ed|ing)?|advanc(?:e|es|ed|ing)|add(?:s|ed)\s+\$?\d[\d.]*%?|up\s+(?:by\s+|over\s+|nearly\s+|about\s+|more\s+than\s+|as\s+much\s+as\s+)?\$?\d[\d.,]*\s*(?:%|percent|per\s*cent|pc|points?)?|(?:end|close|open|trade|finish|start|move|head|push|inch|settle)(?:s|ed|es|ing)?\s+(?:\w+\s+)?(?:up|higher|in\s+(?:the\s+)?green|with\s+gains)|higher|hopes?|cheers?|cheered|recoups?)|{_UP}
-0.55 (?:fall(?:s|ing|en)?|fell|drop(?:s|ped|ping)?|declin(?:e|es|ed|ing)|slip(?:s|ped|ping)?|dip(?:s|ped|ping)?|retreat(?:s|ed|ing)?|shed(?:s|ding)?|eas(?:e|es|ed)|down\s+(?:by\s+|over\s+|nearly\s+|about\s+|more\s+than\s+|as\s+much\s+as\s+)?\$?\d[\d.,]*\s*(?:%|percent|per\s*cent|pc|points?)?|(?:end|close|open|trade|finish|start|move|head|inch|settle)(?:s|ed|es|ing)?\s+(?:\w+\s+)?(?:down|lower|in\s+(?:the\s+)?red|with\s+losses|flat[\s\-]to[\s\-]negative)|lower|below|choppy)|{_DOWN}
""")

# "Airlines fall as crude surges" is about the airlines. The cause counts less than the news.
_CAUSE = re.compile(r"\b(?:as|after|amid|while|on|following)\b", re.I)


def headline_score(title: str, summary: str = "", tone: int | None = None) -> tuple[float, str]:
    """
    (-1..1, the phrases that decided it). The summary counts less than the title.
    `tone` is the provider's own label: 1, 0, -1 or None when it gives none.
    """
    title, summary = clean(title), clean(summary)
    hits = []
    for start, weight, phrase in _scan(title, _HEADLINE, negate=-0.6, dismiss=True):
        led = hits and _CAUSE.search(title, hits[0][0], start)
        hits.append((start, weight * (0.45 if led else 1), phrase))
    total = sum(w for _, w, _ in hits)
    if summary and not summary.lower().startswith(title.lower()[:60].rstrip(" .")):
        more = _scan(summary, _HEADLINE, negate=-0.6, dismiss=True)
        total += 0.4 * max(-1.5, min(1.5, sum(w for _, w, _ in more)))
        hits += [(0, 0.4 * w, phrase) for _, w, phrase in more]
    if title.endswith("?"):
        total *= 0.5
    why = [phrase for _, _, phrase in sorted(hits, key=lambda h: -abs(h[1]))]
    if tone:
        total += 0.6 * tone
        why.append("rated positive by the source" if tone > 0 else "rated negative by the source")
    return round(math.tanh(0.9 * total), 3) + 0.0, ", ".join(list(dict.fromkeys(why))[:4])


# ── Trading room ──────────────────────────────────────────────────────────────

_LEVEL = r"\$?\d{1,5}(?:\.\d+)?"
_MINE = r"(?:(?:my|the|these|all|half|some|most|last|rest|of|on|out|a|few|little|remaining|\$?[a-z]{1,5}|\d+)\s+){0,4}?"
_SYMBOL = r"\$?(?!(?:my|the|these|all|half|some|most|last|rest|of|on|out|a|few|this|that|into|and|puts?|calls?|longs?|shorts?|early)\b)[a-z]{2,5}\b(?!\s+(?:\S+\s+)?(?:calls?|puts?|shares|commons?|longs?|shorts?)\b)"
_CLOSE = r"(?:sold|closed|exited|flattened|(?:all\s+)?out\s+of|(?:took|taking|take)\s+(?:some\s+)?profits?|(?:took|taking|take)\s+gains?|cashed\s+out|unloaded|dumped)"
_TRIMMED = r"(?:trim(?:med|ming|s)?|scal(?:ed|ing)\s+out|sold\s+half|took\s+half|(?:taking|took)\s+(?:some|partial(?:s)?)(?:\s+off)?|lock(?:ed|ing)\s+in\s+some|letting\s+(?:the\s+)?(?:rest|runners?)\s+(?:run|ride)|runners?\s+(?:left|on))"

# Ordinary uses of trading words come first with weight 0, so "long weekend" is never a position.
_ROOM = _rules(rf"""
0 long[\s\-]?(?:term|weekend|day|time|night|way|story|list|run|ago|enough|hours?)|(?:as|so|how|too|all\s+day|before|no)\s+long(?:er)?(?:\s+as)?|short[\s\-]?(?:term|ly|cut|age|list)|in\s+short|(?:good|great|bad|nice|earnings|conference|close|phone|wake[\s\-]up|margin|tough|judg\w+)\s+calls?(?!\s+(?:on|for)\s+\$?[a-z]{{1,5}}\b\s+(?:over|above))|calls?\s+(?:it|me|him|her|them|you|that|this|out|in|for\s+(?:a|the)|with|at\s+\d)|put(?:ting)?\s+(?:in|it|on|out|up|together|down|a|the|that|this|your|my|some|more)|for\s+(?:the\s+)?(?:bulls|bears)|stop[\s\-]loss(?:es)?|set\s+(?:my\s+)?stops?|(?:buy|sell)[\s\-]side|calls\s+(?:or|vs\.?|and)\s+puts|puts\s+(?:or|vs\.?|and)\s+calls|long\s+or\s+short|bulls?\s+(?:or|vs\.?)\s+bears?|bears?\s+(?:or|vs\.?)\s+bulls?|green\s+or\s+red|red\s+or\s+green|buy\s+or\s+sell|hold\s+on|follow[\s\-]up|what'?s\s+up|sign(?:ed)?\s+up|wake\s+up|woke\s+up|set[\s\-]?ups?|line\s+up|look(?:ing)?\s+up|catch\s+up|up\s+early|give\s+up|heads\s+up|break\s+even|buying\s+power|low\s+volume|high\s+volume|over\s+(?:the|there|here|this|it|my|a)|under\s+the
0.9 short\s+squeeze|squeez(?:e|es|ed|ing)|shorts?\s+(?:are\s+|getting\s+)?(?:covering|cooked|trapped|squeezed|rekt|burned)|bear\s+trap|to\s+the\s+moon|moon(?:ing|s)?|rip\s+(?:to\s+)?(?:bears?|puts?|shorts?|put\s+holders)|bears?\s+(?:are\s+)?(?:trapped|cooked|dead|rekt)|🚀
-0.9 bull\s+trap|rug(?:[\s\-]?pull(?:ed)?|ged)?|rip\s+(?:to\s+)?(?:my\s+)?(?:bulls?|calls?|longs?|account|port(?:folio)?|call\s+holders)|bulls?\s+(?:are\s+)?(?:trapped|cooked|dead|rekt)|dead\s+cat(?:\s+bounce)?|crash(?:ing|ed|es)?|capitulat\w+|blood(?:bath|y)?|nuk(?:e|ed|ing)|📉
0.2 {_TRIMMED}\s+{_MINE}(?:calls?|longs?|shares|commons?|{_LEVEL}\s?c)|stopped\s+(?:out\s+)?{_MINE}(?:puts?|shorts?|{_LEVEL}\s?p)|(?:puts?|shorts?)\s+(?:got\s+)?(?:stopped(?:\s+out)?|burned|cooked|died|expired\s+worthless)
-0.2 {_TRIMMED}\s+{_MINE}(?:puts?|shorts?|{_LEVEL}\s?p)|stopped\s+(?:out|on)(?:\s+{_MINE}(?:calls?|longs?|{_LEVEL}\s?c|{_SYMBOL}))?|got\s+stopped|(?:calls?|longs?)\s+(?:got\s+)?(?:stopped(?:\s+out)?|burned|cooked|died|expired\s+worthless)|(?:lost|losing|loss|down)\s+(?:[\w%.$]+\s+){{0,2}}?on\s+{_MINE}(?:calls?|longs?)|(?:made|up|\+)\s*(?:[\w%.$]+\s+){{0,2}}?on\s+{_MINE}(?:puts?|shorts?)
0 {_TRIMMED}
0 {_CLOSE}\s+{_MINE}(?:puts?|shorts?|{_LEVEL}\s?p)|cover(?:ed|ing)?\s+{_MINE}(?:shorts?|puts?)|{_CLOSE}\s+{_MINE}(?:calls?|longs?|shares|commons?|position|everything|{_LEVEL}\s?c|{_SYMBOL})
-0.25 hedg(?:e|es|ed|ing)(?:\s+(?:with|using|some|my|via)\s+{_MINE}(?:puts?)?)?
0.7 (?:sell(?:ing)?|wrote|writing|sold)\s+(?:some\s+|naked\s+|cash[\s\-]secured\s+)puts?|csps?|bull\s+(?:put|call)\s+spreads?|put\s+credit\s+spreads?|call\s+debit\s+spreads?
-0.6 bear\s+(?:put|call)\s+spreads?|call\s+credit\s+spreads?|put\s+debit\s+spreads?
0.8 (?:calls?|longs?)\s+(?:are\s+|just\s+)?(?:printing|paying|flying|ripping|cashing)|(?:buy(?:ing)?|bought|btfd?|btd|grabb(?:ed|ing)|scoop(?:ed|ing)|add(?:ed|ing)?|load(?:ed|ing)?|nibbl(?:ed|ing)|accumulat(?:e|ed|ing))\s+{_MINE}(?:dips?|calls?|leaps?|shares|commons?|weakness|{_LEVEL}\s?c)|dip\s+buy(?:s|ing|ers)?|btfd|back\s+up\s+the\s+truck
-0.8 (?:puts?|shorts?)\s+(?:are\s+|just\s+)?(?:printing|paying|flying|ripping|cashing)|(?:buy(?:ing)?|bought|grabb(?:ed|ing)|add(?:ed|ing)?|load(?:ed|ing)?|nibbl(?:ed|ing))\s+{_MINE}(?:puts?|shorts?|{_LEVEL}\s?p)|(?:sell(?:ing)?|short(?:ing)?|fad(?:e|ing))\s+{_MINE}(?:rips?|pops?|bounces?|rall(?:y|ies)|strength)|add(?:ed|ing)?\s+to\s+(?:my\s+)?shorts?
0.7 red\s+to\s+green|r2g|higher\s+(?:lows?|highs?)|(?:hold(?:s|ing)?|held|bounc(?:e|es|ed|ing)\s+(?:off|at|from))\s+(?:\w+\s+){{0,2}}?(?:support|{_LEVEL}|vwap|the\s+\d+|ema|trend(?:line)?)|support\s+(?:is\s+)?(?:hold(?:s|ing)|held)|reclaim(?:s|ed|ing)?|bottom(?:\s+is\s+in|ed|ing)|oversold|break(?:s|ing)?[\s\-]?out(?:s)?|broke\s+out|breakout|new\s+(?:highs?|aths?|hod)|(?:hits?|at|hod|ath)\s+(?:break|new\s+high)|gap(?:s|ped|ping)?\s+up|cup\s+and\s+handle|bull\s+flag|golden\s+cross
-0.7 green\s+to\s+red|g2r|lower\s+(?:lows?|highs?)|(?:los(?:e|es|ing|t)|broke|break(?:s|ing)?|fail(?:s|ed|ing)?|below|under|cracked)\s+(?:\w+\s+){{0,2}}?(?:support|vwap|the\s+\d+|ema|trend(?:line)?)|reject(?:s|ed|ion|ing)?(?:\s+(?:at|off)\s+{_LEVEL})?|top(?:\s+is\s+in|ping|ped)|overbought|break(?:s|ing)?[\s\-]?down(?:s)?|broke\s+down|breakdown|new\s+(?:lows?|lod)|gap(?:s|ped|ping)?\s+down|bear\s+flag|death\s+cross|head\s+and\s+shoulders|failed\s+(?:breakout|bounce)
0.65 long(?:ed|ing|s)?|calls?|leaps?|{_LEVEL}\s?c(?:s|alls?)?|bull(?:s|ish)?|buy(?:ing|ers?|s)?|bought|load(?:ed|ing)\s+up|accumulat(?:e|ed|ing|ion)|starter|diamond\s+hands|undervalued|send\s+it|send(?:ing|s)\b|let'?s\s+(?:go+|ride)|let\s+it\s+(?:rip|run|ride)|rip(?:s|ping|ped|per)?|fly(?:ing)?|pump(?:ed|ing|s)?|run(?:ning)?\s+(?:hard|hot|up)|ramp(?:ing|ed)?|explod(?:e|es|ed|ing)|popp(?:ed|ing)|strong|strength|beast|printing|🐂|📈|🟢|💚
-0.65 short(?:ed|ing|s)?|puts?|{_LEVEL}\s?p(?:s|uts?)?|bear(?:s|ish)?|sell(?:ing|ers?|s)?(?:[\s\-]?off)?|dump(?:ed|ing|s)?|tank(?:ed|ing|s)?|drill(?:ed|ing|s)?|bleed(?:s|ing)?|bled|plung\w+|puk(?:e|ed|ing)|fad(?:e|es|ed|ing)|weak(?:ness|er)?|overvalued|overextended|bag\s?hold(?:er|ers|ing)?|cooked|toast|dead\s+money|trash|garbage|heavy|🐻|🔴|💀|🩸
0.5 (?:over|above|through|past|clear(?:s|ed)?|break(?:s|ing)?|broke|cross(?:es|ed)?)\s+{_LEVEL}|(?:going|heading|goes|headed|grind(?:ing|s)?|push(?:ing|es)?|edg(?:ing|es))\s+(?:much\s+|way\s+)?(?:up|higher)|higher|green|bounc(?:e|es|ed|ing)|up\s+(?:big|nicely|\d+(?:\.\d+)?\s?%)|\+\s?\d+(?:\.\d+)?\s?%|rall(?:y|ies|ied|ying)|upside|catch(?:ing)?\s+a\s+bid|bid\s+up
-0.5 (?:under|below|los(?:e|es|ing|t))\s+{_LEVEL}|(?:going|heading|goes|headed|grind(?:ing|s)?)\s+(?:much\s+|way\s+)?(?:down|lower)|lower|red|down\s+(?:big|bad|\d+(?:\.\d+)?\s?%)|-\s?\d+(?:\.\d+)?\s?%|ugly|nasty|brutal|painful|flush(?:ed|ing)?|pull(?:s|ed|ing)?\s?back|downside|drop(?:s|ped|ping)?|fall(?:s|ing)?|fell
""")
_CONDITION = re.compile(r"\b(?:if|unless|once|until|when|needs?\s+to|has\s+to|might|maybe|could|would|watching|waiting)\b", re.I)
_CLAUSE = re.compile(r"[\n;,]+|(?<=[a-z!?)])[.!?]+(?:\s|$)|\s+(?:and|but|while|then|or)\s+|\s+[/|]\s+|\s[-\u2013\u2014]\s", re.I)


def _lean(text: str) -> float | None:
    """How one stretch of a message leans, or None when nothing in it is a market opinion."""
    hits = _scan(text, _ROOM, negate=-0.5)
    if not hits:
        return None
    total = sum(w for _, w, _ in hits)
    if "?" in text:
        total *= 0.4
    elif _CONDITION.search(text):
        total *= 0.6
    return math.tanh(total)


def room_score(text: str) -> float | None:
    """How bullish a message is, -1..1. None means it carries no market opinion, which is not the same as neutral."""
    lean = _lean(clean(text))
    return None if lean is None else round(lean, 3) + 0.0


def room_by_ticker(text: str, tickers: list[str]) -> dict[str, float]:
    """
    What a message says about each ticker it names. In "long NVDA, short AMD" each
    ticker takes the opinion standing next to it, not the average of both.
    """
    whole = room_score(text)
    if len(tickers) < 2:
        return {t: whole for t in tickers if whole is not None}
    own: dict[str, list[float]] = {}
    leans, apart = [], set()
    for part in filter(None, _CLAUSE.split(clean(text))):
        named, lean = tickers_in(part, tickers), _lean(part)
        if lean is not None:
            leans.append(lean)
            for t in named:
                own.setdefault(t, []).append(lean)
        elif len(part.split()) > len(named) + 1:
            apart.update(named)        # "out of TSLA, into PLTR" is not a list like "TSLA, PLTR ripping"
    mixed = any(x > 0 for x in leans) and any(x < 0 for x in leans)
    out = {t: round(sum(v) / len(v), 3) for t, v in own.items() if t in tickers}
    if whole is not None and not mixed:
        out = {**{t: whole for t in tickers if t not in apart}, **out}
    return out
