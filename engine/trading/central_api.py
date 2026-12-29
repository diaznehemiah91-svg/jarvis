"""
LA CENTRAL SRT endpoints.

One table of handlers used by both servers: demo_server.py serves them at
POST /api/<name>, and api.py exposes the same functions to Eel. Every handler
returns a JSON string, takes plain JSON arguments and never raises to the page.
"""
import json

HANDLERS: dict = {}


def endpoint(fn):
    HANDLERS[fn.__name__] = fn
    return fn


# ── Market clock, quotes, watchlist ───────────────────────────────────────────

@endpoint
def getMarketClock():
    from engine.trading.clock import market_clock
    return json.dumps(market_clock())


@endpoint
def getDataStatus():
    from engine.trading.market_data import data_status
    return json.dumps(data_status())


@endpoint
def getWatchQuotes():
    from engine.trading import watchlist
    return json.dumps(watchlist.quotes())


@endpoint
def setWatchSymbols(text: str = ""):
    from engine.trading import market_data, watchlist
    out = watchlist.set_symbols(text)
    market_data.start_background_refresh()
    return json.dumps(out)


@endpoint
def setWatchList(list_id: str = ""):
    from engine.trading import market_data, watchlist
    out = watchlist.set_list(list_id)
    market_data.start_background_refresh()
    return json.dumps(out)


# ── Webull (read-only) ────────────────────────────────────────────────────────

@endpoint
def getWebullStatus():
    from engine.trading import webull_client as wb
    return json.dumps(wb.status())


@endpoint
def setWebullKeys(app_key: str = "", app_secret: str = "", region: str = ""):
    from engine.trading import market_data, webull_client as wb
    out = wb.set_credentials(app_key, app_secret, region)
    market_data.start_background_refresh()
    return json.dumps(out)


@endpoint
def getWebullPortfolio():
    from engine.trading import webull_client as wb
    return json.dumps(wb.get_portfolio())


@endpoint
def setWebullAccount(account_id: str = ""):
    from engine.trading import webull_client as wb
    return json.dumps(wb.set_account(account_id))


# ── Central agent ─────────────────────────────────────────────────────────────

@endpoint
def getCentralState():
    from engine.trading import central_agent
    return json.dumps(central_agent.get_state())


@endpoint
def runCentralPass():
    from engine.trading import central_agent
    return json.dumps(central_agent.request_pass())


# ── Discord ───────────────────────────────────────────────────────────────────

@endpoint
def getDiscordStatus():
    from engine.trading import discord_client as dc
    return json.dumps(dc.status())


@endpoint
def getDiscordFeed(limit: int = 30):
    from engine.trading import discord_client as dc
    return json.dumps(dc.get_feed(limit))


@endpoint
def postToDiscord(text: str = ""):
    from engine.trading import discord_client as dc
    return json.dumps(dc.post_message(text))


@endpoint
def sendDiscordTest():
    from engine.trading import discord_client as dc
    return json.dumps(dc.send_test())


@endpoint
def sendCentralDigest():
    from engine.trading import central_agent, discord_client as dc
    return json.dumps(dc.post_digest(central_agent.get_state()))


@endpoint
def relayAlertsToDiscord():
    from engine.trading import discord_client as dc
    from engine.trading.alerts import generate_full_briefing
    return json.dumps(dc.relay_alerts(generate_full_briefing().get("alerts", [])))


# ── Voice ─────────────────────────────────────────────────────────────────────

@endpoint
def getVoiceStatus():
    from engine.trading import voice_client
    return json.dumps(voice_client.status())


@endpoint
def speakText(text: str = ""):
    from engine.trading import voice_client
    return json.dumps(voice_client.synthesize(text))


# ── Keys panel ────────────────────────────────────────────────────────────────

@endpoint
def setApiKey(provider: str = "", key: str = ""):
    """Save one key from the Keys panel on this machine and report its new status."""
    if provider == "finnhub":
        from engine.trading import finnhub_client, market_data
        out = finnhub_client.set_key(key)
        market_data.start_background_refresh()
        return json.dumps(out)
    if provider == "x":
        from engine.trading import news_aggregator
        return json.dumps(news_aggregator.set_x_token(key))
    if provider == "elevenlabs":
        from engine.trading import voice_client
        return json.dumps(voice_client.set_key(key))
    if provider == "anthropic":
        from engine.trading import central_brain
        return json.dumps(central_brain.set_key(key))
    if provider.startswith("discord_"):
        from engine.trading import discord_client
        return json.dumps(discord_client.set_setting(provider[len("discord_"):], key))
    return json.dumps({"error": "Unknown key type."})


@endpoint
def getConnections():
    """
    Every outside service in one list for the header and the Keys panel:
    {id, name, state, message} with state in off | saved | waiting | live | error.
    """
    from engine.trading import (
        central_brain, discord_client, finnhub_client, market_data, news_aggregator, voice_client, webull_client,
    )
    data = market_data.data_status()
    fh_live = any(q.get("source") == "finnhub" for q in market_data._board.values())
    fh_on = finnhub_client.is_configured()
    x_on = news_aggregator.x_configured()
    rows = [
        {"id": "webull", "name": "Webull", **{k: webull_client.status()[k] for k in ("state", "message")}},
        {"id": "finnhub", "name": "Finnhub",
         "state": "live" if fh_live else "saved" if fh_on else "off",
         "message": "Receiving Finnhub quotes." if fh_live else
                    "Key saved. No quote received yet." if fh_on else
                    "Free key for live quotes and company news."},
        {"id": "x", "name": "X", "state": "saved" if x_on else "off",
         "message": "Token saved. Posts join the headlines when X allows the request." if x_on else
                    "Optional. Adds posts from the accounts you follow."},
        {"id": "discord", "name": "Discord", **{k: discord_client.status()[k] for k in ("state", "message")}},
        {"id": "elevenlabs", "name": "ElevenLabs", **{k: voice_client.status()[k] for k in ("state", "message")}},
        {"id": "anthropic", "name": "Claude", **{k: central_brain.status()[k] for k in ("state", "message")}},
    ]
    return json.dumps({"connections": rows, "data": {k: data[k] for k in ("mode", "label", "provider",
                                                                         "live_tickers", "tracked", "last_quote_at")}})
