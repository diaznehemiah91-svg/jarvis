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

# ── Social / news feeds (optional) ────────────────────────────────────────────
# X / Twitter requires a paid API plan. When you have a Bearer token, set the
# X_BEARER_TOKEN env var and JARVIS will pull instant headlines from the handles
# in X_NEWS_HANDLES (e.g. Walter Bloomberg, breaking-news accounts). Until then
# the social source stays dormant and the free sources (Finnhub, Reddit, RSS)
# carry the news feed.
X_BEARER_TOKEN = os.environ.get("X_BEARER_TOKEN", "")
X_NEWS_HANDLES = ["DeItaone", "FirstSquawk", "Reuters", "realDonaldTrump"]

# Keyless RSS news sources scanned daily for market + per-ticker headlines.
RSS_FEEDS = [
    ("Reuters Markets", "https://www.reutersagency.com/feed/?best-topics=business-finance"),
    ("CNBC Markets", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("MarketWatch Top", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex"),
]

# ── Broker quote feeds: Webull (free/keyless) + Robinhood (login) ─────────────
# JARVIS can pull live quotes straight from the brokers you already use.
#
#   QUOTE_PROVIDER controls the quote source priority:
#     "auto"      → prefer Webull (free, no login), else Robinhood if logged in,
#                   else fall back to Finnhub / yfinance / simulation (default)
#     "webull"    → force the free keyless Webull feed
#     "robinhood" → force Robinhood (needs the credentials below)
#     "finnhub"   → ignore brokers, use the Finnhub key only
#     "off"       → no broker feed
#
# Webull needs NO account or key — it uses the public quote gateway.
# Robinhood needs your own login. Prefer setting these via the ⚙ KEYS panel
# (stored locally in jarvis.db) rather than hardcoding them here. If you do use
# env vars, never commit real credentials to source control.
QUOTE_PROVIDER = os.environ.get("JARVIS_QUOTE_PROVIDER", "auto")
ROBINHOOD_USERNAME = os.environ.get("ROBINHOOD_USERNAME", "")
ROBINHOOD_PASSWORD = os.environ.get("ROBINHOOD_PASSWORD", "")
# TOTP secret (the base32 string from RH's authenticator-app setup), only if 2FA is on.
ROBINHOOD_MFA_SECRET = os.environ.get("ROBINHOOD_MFA_SECRET", "")

# ── Optional premium flow APIs (add later if you want) ────────────────────────
UNUSUAL_WHALES_KEY = os.environ.get("UNUSUAL_WHALES_KEY", "")
TRADIER_TOKEN = os.environ.get("TRADIER_TOKEN", "")
ALPHA_VANTAGE_KEY = os.environ.get("ALPHA_VANTAGE_KEY", "")

# ── Webull OpenAPI (read-only: accounts, positions, balance, quotes) ─────────
# Set these as environment variables — never hardcode them in this file.
WEBULL_APP_KEY = os.environ.get("WEBULL_APP_KEY", "")
WEBULL_APP_SECRET = os.environ.get("WEBULL_APP_SECRET", "")
WEBULL_REGION = os.environ.get("WEBULL_REGION", "us")        # us | hk | jp
WEBULL_ACCOUNT_ID = os.environ.get("WEBULL_ACCOUNT_ID", "")  # optional; defaults to first account
