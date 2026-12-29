"""
The LA CENTRAL SRT bot for Discord.

It streams the channels you chose into the dashboard, answers slash commands with
what the dashboard knows, and posts what the dashboard sends. The dashboard starts
and stops it by itself.

    python central_bot.py             run it alone, next to jarvis.db
    python central_bot.py --invite    print the link that adds it to a server

It uses a bot token only, and only sees servers that invited it.
"""
import asyncio
import hashlib
import json
import os
import sys
import threading
import time
from datetime import timedelta

import aiohttp
import discord
from discord import app_commands

from engine.trading import discord_client as dc
from engine.trading import store
from engine.trading.db_schema import init_trading_db

BEAT_EVERY, OUTBOX_EVERY = 10, 2
BACKFILL, BACKFILL_FOR = 200, dc.DAY
RETRY = (15, 30, 60, 120, 300)
K_COMMANDS = "__central_commands__"

_beat = {"name": "", "guilds": 0, "channels": [], "error": dc.CONNECTING, "note": ""}


def report(**changes) -> None:
    """Tell the dashboard how the bot is doing."""
    _beat.update(changes)
    store.set_setting(dc.K_BEAT, {**_beat, "at": time.time(), "pid": os.getpid()})


async def _keep_reporting() -> None:
    while True:
        await asyncio.to_thread(report)
        await asyncio.sleep(BEAT_EVERY)


# ── What the dashboard knows ──────────────────────────────────────────────────

def picture() -> dict | None:
    """The agent's latest state, up to a day old, or None."""
    return store.cache_get("central:state", dc.DAY)


def quotes() -> dict:
    return store.cache_get("central:board", dc.DAY) or {}


def _age_note(ts: float | None) -> str:
    """Says so when the dashboard has not refreshed something for a while."""
    if ts and time.time() - ts > 2400:
        return f"This is from <t:{int(ts)}:R>. Open the dashboard to refresh it."
    return ""


NO_PICTURE = "The dashboard has not finished a pass today. Open LA CENTRAL SRT and try again in a minute."


# ── Answers ───────────────────────────────────────────────────────────────────

def answer_pulse() -> dict | str:
    state = picture()
    if not state:
        return NO_PICTURE
    card = dc.pulse_embed(state)
    note = _age_note(state["generated_at"])
    if note:
        card["description"] = f"{note}\n{card.get('description', '')}"
    return card


def _quote_line(q: dict) -> str:
    line = f"**{dc.dollars(q.get('price'))}** {dc.percent(q.get('chg_pct'))}"
    ext = q.get("ext") or {}
    if ext.get("price"):
        when = {"pre": "pre-market", "post": "after hours", "overnight": "overnight"}.get(ext.get("session"), "extended")
        line += f"\n{dc.dollars(ext['price'])} {dc.percent(ext.get('chg_pct'))} {when}"
    return line


def _side_words(score, n: int, one: str, extra: str = "") -> str:
    return f"**{dc.figure(score)}** from {dc.counted(n, one)}{extra}" if n else f"No {one}s"


def answer_split(ticker: str) -> dict | str:
    ticker, state = ticker.strip().upper().lstrip("$"), picture()
    if not state:
        return NO_PICTURE
    t = next((x for x in state["tickers"] if x["ticker"] == ticker), None)
    if not t:
        return f"Neither the news nor the room has mentioned {dc.plain(ticker, 12)} in the last day."
    people = f", {dc.counted(t['authors'], 'person', 'people')}" if t["room_n"] else ""
    fields = [("News", _side_words(t["news"], t["news_n"], "headline")), ("Room", _side_words(t["room"], t["room_n"], "opinion", people))]
    q = quotes().get(ticker)
    if q and q.get("price"):
        fields.append(("Price", _quote_line(q)))
    if t["headline"]:
        fields.append(("Strongest headline", f"{dc.linked(t['headline']['headline'], t['headline']['url'])}\n"
                                             f"{dc.plain(t['headline']['source'], 40)}, <t:{int(t['headline']['ts'])}:R>", False))
    text = "\n".join(filter(None, [dc.split_text(t["news"], t["room"], t["gap"]), _age_note(state["generated_at"])]))
    return dc.embed(f"{ticker}: {dc.VERDICT[t['state']].lower()}", text, fields, state["generated_at"])


def answer_quote(ticker: str) -> dict | str:
    ticker = ticker.strip().upper().lstrip("$")
    q = quotes().get(ticker)
    if not q or not q.get("price"):
        return f"The dashboard has no price for {dc.plain(ticker, 12)}. Add it to your watchlist in Keys."
    source = {"webull": "Webull", "finnhub": "Finnhub"}.get(q.get("source"), "")
    return dc.embed(ticker, f"{_quote_line(q)}\n{source}, <t:{int(q.get('ts') or q['at'])}:R>")


def answer_headlines(ticker: str = "") -> dict | str:
    ticker, state = ticker.strip().upper().lstrip("$"), picture()
    if not state:
        return NO_PICTURE
    rows = [h for h in state["headlines"] if not ticker or ticker in h["tickers"]][:6]
    if not rows:
        return f"No headlines about {dc.plain(ticker, 12)} in the last day." if ticker else state["message"] or "No headlines yet."
    lines = [f"`{dc.figure(h['score']):>4}` {dc.linked(h['headline'], h['url'], 160)}\n{dc.plain(h['source'], 40)}, <t:{int(h['ts'])}:R>"
             for h in rows]
    return dc.embed(f"Headlines about {ticker}" if ticker else "Headlines", "\n\n".join(lines), ts=state["generated_at"])


def answer_room() -> dict | str:
    state = picture()
    if not state:
        return NO_PICTURE
    room = state["room"]
    if not room["connected"] or not room["messages"]:
        return dc.plain(room["message"]) or "The room has been quiet for a day."
    talked = sorted((t for t in state["tickers"] if t["mentions"]), key=lambda t: -t["mentions"])[:8]
    rows = [f"{'':<7}{'mood':>5}{'said':>6}{'news':>7}"] + [
        f"{t['ticker']:<7}{dc.figure(t['room']):>5}{t['mentions']:>6}{dc.figure(t['news']):>7}" for t in talked]
    fields = [("Talked about", "```\n" + "\n".join(rows) + "\n```", False)] if talked else []
    return dc.embed(f"The room: {room['label'].lower()}", dc.room_words(room), fields, state["generated_at"])


def answer_health(reading: list[dict]) -> dict:
    state = picture() or {}
    sources = state.get("sources") or []
    good = [f"{s['name']} ({s['count']})" for s in sources if s["state"] in ("ok", "empty")]
    bad = [f"{s['name']}: {s['message']}" for s in sources if s["state"] == "error"]
    fields = [
        ("Last pass", f"<t:{int(state['generated_at'])}:R>" if state.get("generated_at") else "None today"),
        ("Reading", ", ".join(f"<#{c['id']}>" for c in reading) or "No channel chosen"),
        ("News sources", dc.plain(", ".join(good), 900) or "None answered", False),
    ]
    if bad:
        fields.append(("Not answering", dc.plain("; ".join(bad), 900), False))
    return dc.embed("LA CENTRAL SRT is connected", _age_note(state.get("generated_at")), fields)


# ── Slash commands ────────────────────────────────────────────────────────────

async def _reply(interaction: discord.Interaction, answer: dict | str) -> None:
    """Cards go to the channel. A plain sentence means it did not work, and only the person who asked sees it."""
    if isinstance(answer, str):
        await interaction.response.send_message(answer, ephemeral=True)
    else:
        await interaction.response.send_message(embed=discord.Embed.from_dict(answer))


async def _suggest(_interaction: discord.Interaction, typed: str) -> list[app_commands.Choice[str]]:
    typed = typed.upper().lstrip("$ ")
    state = await asyncio.to_thread(picture)
    names = [t["ticker"] for t in (state or {}).get("tickers", [])] + sorted(await asyncio.to_thread(quotes))
    return [app_commands.Choice(name=t, value=t) for t in dict.fromkeys(names) if t.startswith(typed)][:25]


def add_commands(tree: app_commands.CommandTree, bot: "CentralBot") -> None:
    @tree.command(description="Where the news and this room agree or split right now")
    async def pulse(interaction: discord.Interaction):
        await _reply(interaction, await asyncio.to_thread(answer_pulse))

    @tree.command(description="News against the room for one ticker")
    @app_commands.describe(ticker="A symbol, such as NVDA")
    @app_commands.autocomplete(ticker=_suggest)
    async def split(interaction: discord.Interaction, ticker: app_commands.Range[str, 1, 12]):
        await _reply(interaction, await asyncio.to_thread(answer_split, ticker))

    @tree.command(description="The latest price on the dashboard")
    @app_commands.describe(ticker="A symbol, such as NVDA")
    @app_commands.autocomplete(ticker=_suggest)
    async def quote(interaction: discord.Interaction, ticker: app_commands.Range[str, 1, 12]):
        await _reply(interaction, await asyncio.to_thread(answer_quote, ticker))

    @tree.command(description="The latest headlines and how they read")
    @app_commands.describe(ticker="Only headlines about this symbol")
    @app_commands.autocomplete(ticker=_suggest)
    async def headlines(interaction: discord.Interaction, ticker: app_commands.Range[str, 1, 12] | None = None):
        await _reply(interaction, await asyncio.to_thread(answer_headlines, ticker or ""))

    @tree.command(description="What this room is talking about")
    async def room(interaction: discord.Interaction):
        await _reply(interaction, await asyncio.to_thread(answer_room))

    @tree.command(description="Send a note straight to the dashboard")
    @app_commands.describe(text="What to show on the dashboard")
    @app_commands.checks.cooldown(5, 60)
    async def note(interaction: discord.Interaction, text: app_commands.Range[str, 1, 500]):
        who = interaction.user
        await asyncio.to_thread(dc.ingest, {
            "id": str(interaction.id), "channel_id": str(interaction.channel_id), "channel": "note", "author_id": str(who.id),
            "author": who.display_name, "bot": False, "content": text, "ts": dc.message_time(interaction.id)})
        await interaction.response.send_message("Your note is on the dashboard.", ephemeral=True)

    @tree.command(description="Whether the dashboard and its news sources are working")
    async def central(interaction: discord.Interaction):
        await _reply(interaction, await asyncio.to_thread(answer_health, bot.reading()))

    @tree.error
    async def failed(interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CommandOnCooldown):
            text = f"That was quick. Try again in {error.retry_after:.0f} seconds."
        else:
            print(f"[discord] /{interaction.command.name if interaction.command else ''}: {type(error).__name__}")
            text = "That did not work. Try again in a minute."
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(text, ephemeral=True)


# ── The bot ───────────────────────────────────────────────────────────────────

def as_api(m: discord.Message) -> dict:
    """The parts of a message that discord_client.from_api() reads, in the API's own shape."""
    def person(u):
        return {"id": u.id, "username": u.name, "global_name": u.display_name, "bot": u.bot}
    return {
        "id": m.id, "type": m.type.value, "author": person(m.author), "content": m.content, "mentions": [person(u) for u in m.mentions],
        "webhook_id": m.webhook_id, "flags": m.flags.value,
        "message_reference": {"guild_id": m.reference.guild_id, "channel_id": m.reference.channel_id} if m.reference else None,
        "attachments": [{"content_type": a.content_type} for a in m.attachments],
        "embeds": [{"title": e.title, "description": e.description} for e in m.embeds],
        "sticker_items": [{"name": s.name} for s in m.stickers],
        "message_snapshots": [{"message": {"content": s.content}} for s in getattr(m, "message_snapshots", [])],
        "poll": {"question": {"text": str(m.poll.question)}} if getattr(m, "poll", None) else None,
    }


class CentralBot(discord.Client):
    def __init__(self, read_messages: bool):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = True
        intents.message_content = read_messages
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none(), max_messages=None)
        self.read_messages = read_messages
        self.tree = app_commands.CommandTree(self)
        self.filled: set[str] = set()           # channels whose history has been read since this start
        add_commands(self.tree, self)

    async def setup_hook(self) -> None:
        self._jobs = [asyncio.create_task(self._forever(self._send_waiting, OUTBOX_EVERY)),
                      asyncio.create_task(self._forever(self._look_after_channels, BEAT_EVERY))]

    async def close(self) -> None:
        for job in getattr(self, "_jobs", []):
            job.cancel()
        await super().close()

    async def _forever(self, step, every: float) -> None:
        await self.wait_until_ready()
        while True:
            try:
                await step()
            except (discord.DiscordException, aiohttp.ClientError, OSError) as e:
                print(f"[discord] {step.__name__.strip('_')}: {type(e).__name__}")
            await asyncio.sleep(every)

    # ── Servers ──────────────────────────────────────────────────────────────

    async def on_ready(self) -> None:
        print(f"[discord] {self.user} is online in {dc.counted(len(self.guilds), 'server')}")
        for guild in self.guilds:
            await self._offer_commands(guild)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._offer_commands(guild, again=True)

    async def _offer_commands(self, guild: discord.Guild, again: bool = False) -> None:
        """Per server, so they show at once. Skipped when this server already has exactly these."""
        mark = hashlib.sha1(json.dumps([c.to_dict(self.tree) for c in self.tree.get_commands()], sort_keys=True,
                                       default=str).encode()).hexdigest()
        known = store.get_setting(K_COMMANDS, default={})
        key = f"{self.application_id}:{guild.id}"
        if known.get(key) == mark and not again:
            return
        self.tree.copy_global_to(guild=guild)
        try:
            await self.tree.sync(guild=guild)
            store.set_setting(K_COMMANDS, {**known, key: mark})
        except discord.HTTPException as e:
            print(f"[discord] {guild.name} did not accept the slash commands ({e.status}). Use the invite link again.")

    # ── Reading ──────────────────────────────────────────────────────────────

    def _chosen(self, channel) -> tuple[str, str] | None:
        """(id to file it under, name) when a channel, or the channel a thread hangs off, was chosen."""
        ids = dc.channel_ids()
        for candidate in (channel.id, getattr(channel, "parent_id", None)):
            if candidate and str(candidate) in ids:
                return str(candidate), getattr(channel, "name", "") or str(channel.id)
        return None

    def _visible(self, channel_id: str) -> discord.abc.GuildChannel | None:
        channel = self.get_channel(int(channel_id))
        if channel is None:
            return None
        can = channel.permissions_for(channel.guild.me)
        return channel if can.view_channel and can.read_message_history else None

    def reading(self) -> list[dict]:
        channels = [self._visible(i) for i in dc.channel_ids()] if self.read_messages else []
        return [{"id": str(c.id), "name": c.name, "guild": c.guild.name} for c in channels if c]

    async def _look_after_channels(self) -> None:
        ids = await asyncio.to_thread(dc.channel_ids)
        reading = self.reading()
        seen = {c["id"] for c in reading}
        hidden = [i for i in ids if i not in seen] if self.read_messages else []
        report(name=str(self.user), guilds=len(self.guilds), channels=reading, error="" if self.read_messages else dc.INTENT,
               note=dc.explain(403, {"code": 50001}, hidden[0]) if hidden else "")
        for channel_id in seen - self.filled:
            await self._read_back(self._visible(channel_id))
            self.filled.add(channel_id)

    async def _read_back(self, channel) -> None:
        """What was said while the bot was away, up to a day."""
        since = discord.utils.utcnow() - timedelta(seconds=BACKFILL_FOR)
        for place in [channel, *getattr(channel, "threads", [])]:
            if not hasattr(place, "history"):
                continue
            found = [m async for m in place.history(limit=BACKFILL, after=since, oldest_first=False)]
            rows = [dc.from_api(as_api(m), str(channel.id), place.name) for m in found]
            await asyncio.to_thread(dc.ingest, *[r for r in rows if r])
            await asyncio.to_thread(dc.reconcile, str(channel.id), place.name, [m.id for m in found])

    async def on_message(self, message: discord.Message) -> None:
        place = self._chosen(message.channel) if self.read_messages else None
        row = place and dc.from_api(as_api(message), *place)
        if row:
            await asyncio.to_thread(dc.ingest, row)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        channel = self.get_channel(payload.channel_id)
        place = self._chosen(channel) if channel and self.read_messages else None
        row = place and payload.data.get("author") and dc.from_api(payload.data, *place)
        if row:
            await asyncio.to_thread(dc.ingest, row)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        await asyncio.to_thread(dc.forget, payload.message_id)

    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        await asyncio.to_thread(dc.forget, *payload.message_ids)

    # ── Posting ──────────────────────────────────────────────────────────────

    async def _send_waiting(self) -> None:
        for job in await asyncio.to_thread(dc.outbox_take):
            target = await asyncio.to_thread(dc.post_channel)
            error, final = "", False
            try:
                channel = self.get_channel(int(target or 0)) or await self.fetch_channel(int(target or 0))
                await channel.send(content=job.get("content"), embeds=[discord.Embed.from_dict(e) for e in job.get("embeds") or []])
            except discord.HTTPException as e:
                error, final = dc.explain(e.status, {"code": e.code, "message": e.text}, target), 400 <= e.status < 500 and e.status != 429
            except (aiohttp.ClientError, OSError):
                error = dc.UNREACHABLE
            except AttributeError:
                error, final = f"Nobody can write in channel {target}. Choose a text channel.", True
            await asyncio.to_thread(dc.outbox_done, job["id"], error, final)


# ── Running ───────────────────────────────────────────────────────────────────

def _stop_with_parent(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    """The dashboard holds the other end of stdin. When it goes away, so do we."""
    def wait():
        try:
            while sys.stdin.buffer.read(1024):
                pass
        except (OSError, ValueError):
            pass
        loop.call_soon_threadsafe(stop.set)
    threading.Thread(target=wait, daemon=True, name="parent").start()


async def _stay_connected(token: str) -> int:
    """Until the token is refused. Comes back by itself after a lost connection."""
    read_messages, tries = True, 0
    while True:
        bot, began = CentralBot(read_messages), time.monotonic()
        try:
            async with bot:
                await bot.start(token)
            error = dc.UNREACHABLE
        except discord.LoginFailure:
            report(error=dc.REJECTED, channels=[], note="")
            return dc.EXIT_REJECTED
        except discord.PrivilegedIntentsRequired:
            read_messages = False           # commands and posting work without it
            report(error=dc.INTENT, channels=[], note="")
            continue
        except (aiohttp.ClientError, OSError, discord.DiscordException) as e:
            print(f"[discord] {type(e).__name__}")
            error = dc.UNREACHABLE
        tries = 0 if time.monotonic() - began > 600 else tries + 1
        report(error=error, channels=[], note="")
        await asyncio.sleep(RETRY[min(tries, len(RETRY)) - 1])


async def run(token: str, child: bool) -> int:
    stop = asyncio.Event()
    if child:
        _stop_with_parent(asyncio.get_running_loop(), stop)
    beat = asyncio.create_task(_keep_reporting())
    work = asyncio.create_task(_stay_connected(token))
    ended = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({work, ended}, return_when=asyncio.FIRST_COMPLETED)
        return work.result() if work.done() else 0
    finally:
        for task in (work, beat, ended):
            task.cancel()
        await asyncio.gather(work, beat, ended, return_exceptions=True)
        store.set_setting(dc.K_BEAT, {**_beat, "at": time.time(), "pid": None})        # gone, so another may start


def main(args: list[str]) -> int:
    child = "--child" in args
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")        # a Windows console cannot print every name
    if not child:
        os.chdir(os.environ.get("CENTRAL_HOME") or os.path.dirname(os.path.abspath(__file__)))
    init_trading_db(store.DB_PATH)
    if "--invite" in args:
        print(dc.invite_url() or "Save a bot token first, in the dashboard under Keys, Discord.")
        return 0
    token = dc.bot_token()
    if not token:
        print("No bot token yet. Add one in the dashboard under Keys, Discord.")
        return 2
    if not child and dc.heartbeat()["fresh"]:
        print("The bot is already running with the dashboard.")
        return 0
    try:
        code = asyncio.run(run(token, child))
    except KeyboardInterrupt:
        return 0
    if code == dc.EXIT_REJECTED:
        print(f"[discord] {dc.REJECTED}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
