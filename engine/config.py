import os

ASSISTANT_NAME = "jarvis"

# ── LLM (optional, add later) ─────────────────────────────────────────────────
# Gemini / other LLM key. Leave blank until you wire it up.
LLM_KEY = os.environ.get("GEMINI_API_KEY", "")

# ── Market data: Finnhub (free tier) ──────────────────────────────────────────
# Get a free key at https://finnhub.io/register.
#
# Two ways to provide it (either works):
#   1) Set the FINNHUB_API_KEY environment variable (recommended), OR
#   2) Paste your key directly between the quotes on the _HARDCODED line below.
#
# IMPORTANT: only put your key in the quotes on the _HARDCODED line. Do NOT
# change the os.environ.get("FINNHUB_API_KEY", ...) part — that name is the
# environment-variable lookup, not your key.
_FINNHUB_KEY_HARDCODED = ""   # e.g. "d8cit31r01qidic84es0..."
FINNHUB_KEY = os.environ.get("FINNHUB_API_KEY", "") or _FINNHUB_KEY_HARDCODED

# ── News ──────────────────────────────────────────────────────────────────────
# X posts need a bearer token (Keys panel or this variable). X decides whether
# your plan may read posts, and may charge for it.
X_BEARER_TOKEN = os.environ.get("X_BEARER_TOKEN", "")

# Public feeds that need no key. Each one answered when last checked, 22 December 2026.
RSS_FEEDS = [
    ("CNBC Markets", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("CNBC Top News", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("MarketWatch Pulse", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse"),
    ("Seeking Alpha", "https://seekingalpha.com/market_currents.xml"),
]
# Headlines for the symbols added at the end, separated by commas.
YAHOO_SYMBOL_FEED = "https://feeds.finance.yahoo.com/rss/2.0/headline?region=US&lang=en-US&s="

# ── Optional premium flow APIs (add later if you want) ────────────────────────
UNUSUAL_WHALES_KEY = os.environ.get("UNUSUAL_WHALES_KEY", "")
TRADIER_TOKEN = os.environ.get("TRADIER_TOKEN", "")
ALPHA_VANTAGE_KEY = os.environ.get("ALPHA_VANTAGE_KEY", "")

# ── Webull OpenAPI (read-only: quotes, watchlists, news, positions) ──────────
# Paste the App Key + Secret in the Keys panel, or set these environment
# variables. Never hardcode them in this file: the repository is public.
WEBULL_APP_KEY = os.environ.get("WEBULL_APP_KEY", "")
WEBULL_APP_SECRET = os.environ.get("WEBULL_APP_SECRET", "")
WEBULL_REGION = os.environ.get("WEBULL_REGION", "us")        # us | hk | jp
WEBULL_ACCOUNT_ID = os.environ.get("WEBULL_ACCOUNT_ID", "")  # optional; defaults to first account

# ── LA CENTRAL SRT ───────────────────────────────────────────────────────────
APP_NAME = "LA CENTRAL SRT"

# ElevenLabs voice (optional). Without a key the browser's own voice speaks.
ELEVENLABS_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "onwK4e9ZLuTAKqWW03F9")  # Daniel, British newsreader
ELEVENLABS_MODEL = os.environ.get("ELEVENLABS_MODEL", "eleven_flash_v2_5")

# Minutes between passes of the Central agent (news vs Discord sentiment).
CENTRAL_INTERVAL_MIN = int(os.environ.get("CENTRAL_INTERVAL_MIN", "10") or 10)
