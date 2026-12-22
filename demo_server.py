"""
LA CENTRAL SRT web server.

Serves the www/ folder and the same endpoints the Eel desktop app exposes, on
this machine only (127.0.0.1). jarvis_boot.py starts it and opens the window.
"""
import json, os, sys, threading, traceback
from urllib.parse import urlsplit
from flask import Flask, abort, jsonify, request as flask_req, send_from_directory

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")        # a Windows console cannot print every name

# Resolve paths relative to this file so it runs on any machine / OS.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WWW_DIR = os.path.join(BASE_DIR, 'www')
sys.path.insert(0, BASE_DIR)
# jarvis.db is opened by relative path; the Discord bot opens the same file.
os.chdir(os.environ.get("CENTRAL_HOME") or BASE_DIR)

from engine.trading import central_agent, discord_client
from engine.trading.central_api import HANDLERS as CENTRAL_HANDLERS
from engine.trading.db_schema import init_trading_db
from engine.trading.market_data import ensure_quote, start_background_refresh
from engine.trading.sentiment import score_reddit, score_news, get_sector_sentiment
from engine.trading.tickers import SECTOR_MAP, get_all_tickers
from engine.trading.regime import compute_regime_score, detect_rotation
from engine.trading.alerts import generate_full_briefing, get_dca_candidates
from engine.trading.flow_tracker import get_recent_alerts, map_flow_ripple, run_full_scan
from engine.trading.opportunities import (
    get_top_opportunities, get_options_ideas, get_sector_heatmap, score_ticker,
)

init_trading_db()


def _warm_up():
    """First scans. They call rate-limited services, so the window must not wait for them."""
    for step in (score_reddit, score_news, run_full_scan):
        try:
            step()
        except Exception as e:
            print(f"[startup] {step.__name__} skipped: {e}")


def start_engine():
    """Everything that runs in the background for as long as the app is open."""
    start_background_refresh()       # quotes
    discord_client.start()           # the bot, or plain channel reading without it
    central_agent.start()            # headlines, scores and the comparison
    threading.Thread(target=_warm_up, daemon=True, name="central-warmup").start()


app = Flask(__name__, static_folder=None)

# ── Local use only ────────────────────────────────────────────────────────────
_LOCAL = {"localhost", "127.0.0.1", "::1"}


@app.before_request
def _only_this_machine():
    """
    Any website open in the same browser can send requests to localhost. Accept
    calls only when they are addressed to this machine and come from its own pages.
    """
    if (urlsplit("//" + flask_req.host).hostname or "") not in _LOCAL:
        abort(403)
    if flask_req.method == "POST":
        origin = flask_req.headers.get("Origin")
        if origin and urlsplit(origin).netloc != flask_req.host:
            abort(403)
        if flask_req.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            abort(403)
        if not flask_req.is_json:
            abort(415)


# Headlines and chat messages are escaped where they are drawn. This is the second
# lock: scripts run only from here and from TradingView, for its chart.
_POLICY = "; ".join((
    "default-src 'self'", "script-src 'self' https://s3.tradingview.com", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:", "frame-src https://*.tradingview.com https://*.tradingview-widget.com",
    "object-src 'none'", "base-uri 'none'", "frame-ancestors 'self'",
))


@app.after_request
def _guard_pages(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"          # no other site may frame these pages
    if flask_req.path.startswith(("/command", "/widget")):
        response.headers["Content-Security-Policy"] = _POLICY
    return response


# ── Serve static files ────────────────────────────────────────────────────────
@app.route('/')
def index():
    return send_from_directory(WWW_DIR, 'index.html')

@app.route('/trading/')
@app.route('/trading/index.html')
def trading():
    return send_from_directory(os.path.join(WWW_DIR, 'trading'), 'index.html')

@app.route('/trading/<path:path>')
def trading_static(path):
    return send_from_directory(os.path.join(WWW_DIR, 'trading'), path)

@app.route('/widget/')
def widget():
    return send_from_directory(os.path.join(WWW_DIR, 'widget'), 'index.html')

@app.route('/command/')
@app.route('/command/index.html')
def command():
    return send_from_directory(os.path.join(WWW_DIR, 'command'), 'index.html')

@app.route('/command/<path:path>')
def command_static(path):
    return send_from_directory(os.path.join(WWW_DIR, 'command'), path)

@app.route('/<path:path>')
def static_files(path):
    return send_from_directory(WWW_DIR, path)

# ── Mock eel.js ───────────────────────────────────────────────────────────────
@app.route('/eel.js')
def eel_js():
    """
    Shim matching Eel's actual double-call pattern:
      eel.functionName(arg1, arg2)()   → Promise<result>
      eel.functionName(arg1)(callback) → calls callback(result)
    """
    js = r"""
window.eel = new Proxy({}, {
  get(_, name) {
    // First call: capture the Python-side arguments
    return (...args) => {
      // Second call: optional callback, returns Promise
      return (callback) => {
        const p = fetch('/api/' + name, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(args)
        })
        .then(r => r.json())
        .then(data => data.result)
        .catch(e => { console.error('[central]', name, e); return null; });

        if (typeof callback === 'function') p.then(callback);
        return p;
      };
    };
  }
});
"""
    from flask import Response
    return Response(js, mimetype='application/javascript')

# ── API dispatcher ────────────────────────────────────────────────────────────
HANDLERS = dict(CENTRAL_HANDLERS)

def api(name):
    def decorator(fn):
        HANDLERS[name] = fn
        return fn
    return decorator

@app.route('/api/<name>', methods=['POST'])
def api_handler(name):
    handler = HANDLERS.get(name)
    if not handler:
        return jsonify({"result": None, "error": f"unknown endpoint {name}"}), 404
    args = flask_req.get_json(silent=True)
    try:
        return jsonify({"result": handler(*(args if isinstance(args, list) else []))})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"result": None, "error": type(e).__name__}), 500

# ── API handlers ──────────────────────────────────────────────────────────────

@api('getSectorMap')
def getSectorMap():
    return json.dumps(SECTOR_MAP)

@api('getAllTickers')
def getAllTickers():
    return json.dumps(get_all_tickers())

@api('computeRegime')
def computeRegime():
    return json.dumps(compute_regime_score())

@api('getCurrentRegime')
def getCurrentRegime():
    return json.dumps(compute_regime_score())

@api('detectRotation')
def detectRotation():
    return json.dumps(detect_rotation())

@api('getFullBriefing')
def getFullBriefing():
    return json.dumps(generate_full_briefing())

@api('getDcaCandidates')
def getDcaCandidates():
    regime = compute_regime_score()
    return json.dumps(get_dca_candidates(regime))

@api('getSectorSentiment')
def getSectorSentiment(sector_key='compute_silicon'):
    return json.dumps(get_sector_sentiment(sector_key))

@api('getSectorSnapshot')
def getSectorSnapshot(sector_key='compute_silicon'):
    from engine.trading.market_data import get_sector_snapshot
    return json.dumps(get_sector_snapshot(sector_key))

@api('getRecentAlerts')
def getRecentAlerts(hours=24):
    return json.dumps(get_recent_alerts(hours))

@api('getFlowRipple')
def getFlowRipple(ticker='NVDA'):
    return json.dumps(map_flow_ripple(ticker))

@api('getAccelerationAlerts')
def getAccelerationAlerts():
    from engine.trading.sentiment import get_acceleration_alerts
    return json.dumps(get_acceleration_alerts())

@api('getRegimeHistory')
def getRegimeHistory(days=7):
    from engine.trading.regime import get_regime_history
    return json.dumps(get_regime_history(days))

@api('refreshMarketData')
def refreshMarketData():
    from engine.trading.market_data import start_background_refresh
    start_background_refresh()
    return json.dumps({"status": "refresh_started"})

@api('triggerBackgroundRefresh')
def triggerBackgroundRefresh():
    return refreshMarketData()

@api('runRedditSentiment')
def runRedditSentiment():
    return json.dumps(score_reddit())

@api('runNewsSentiment')
def runNewsSentiment(key=''):
    return json.dumps(score_news(key))

@api('getTickerSentiment')
def getTickerSentiment(ticker='NVDA'):
    from engine.trading.sentiment import get_aggregate_sentiment
    return json.dumps(get_aggregate_sentiment(ticker))

@api('getOpportunities')
def getOpportunities(limit=12):
    return json.dumps(get_top_opportunities(limit))

@api('getOptionsIdeas')
def getOptionsIdeas(limit=24):
    return json.dumps(get_options_ideas(limit))

@api('getSectorHeatmap')
def getSectorHeatmap():
    return json.dumps(get_sector_heatmap())

@api('getTickerAssessment')
def getTickerAssessment(ticker='NVDA'):
    ensure_quote(ticker)
    return json.dumps(score_ticker(ticker.upper()))

@api('runFlowScan')
def runFlowScan(tradier_token='', unusual_whales_key=''):
    return json.dumps(run_full_scan(tradier_token, unusual_whales_key))

@api('getCompanyNews')
def getCompanyNews(ticker='NVDA', limit=12):
    from engine.trading import news_aggregator as na
    return json.dumps(na.get_company_news(ticker, limit))

@api('getMarketNews')
def getMarketNews(limit=20):
    from engine.trading import news_aggregator as na
    return json.dumps(na.get_market_news(limit))

@api('getPowerNews')
def getPowerNews(limit=15):
    from engine.trading import news_aggregator as na
    return json.dumps(na.get_power_news(None, limit))

@api('getNewsStatus')
def getNewsStatus():
    from engine.trading import news_aggregator as na
    return json.dumps(na.status())

@api('searchTicker')
def searchTicker(query='', limit=15):
    from engine.trading.tickers import search_ticker
    return json.dumps(search_ticker(query, limit))

if __name__ == '__main__':
    start_engine()
    app.run(host='127.0.0.1', port=8765, debug=False, threaded=True)
