# LA CENTRAL SRT

A market command center that runs on your own computer. It reads the news, reads your Discord trading room, scores both, and shows where they agree and where they split. *La central* is Spanish for the exchange: the place every line runs into.

- **Central screen:** a live 3D globe with day and night, open exchanges and the companies you follow, next to the news vs Discord score, the headlines and your room.
- **Its own agent:** every 10 minutes while the app is open, it collects headlines, works out which tickers they are about and how bullish or bearish they are, does the same for your Discord messages, and writes a short read.
- **A Discord bot:** streams the channels you choose into the dashboard, answers slash commands, and posts what you type.
- **A widget:** a small window that floats above every other program.
- **A voice:** ElevenLabs reads your briefings, or your browser's own voice if you have no key.
- **Your Webull account, read only:** quotes, watchlists and positions. There is no code here that can place an order.

It is research software, not financial advice.

## Start it

You need Python 3.10 or newer and Chrome or Edge.

```bash
pip install flask requests
python jarvis_boot.py
```

On Windows you can double-click `start_jarvis.bat` instead, and run `install_autostart.bat` once to start it with Windows. The window opens at <http://localhost:8765/command/>.

It works right away with news from public feeds. Prices, your watchlist and Discord appear once you connect them.

## Connect your accounts

Open **Keys** in the top bar. Everything you paste there is stored in `jarvis.db` on your computer, and each key is sent only to its own service.

| Service | What you get | Where the key comes from |
|---|---|---|
| Finnhub | Live quotes, company news, insider filings. Free. | [finnhub.io/register](https://finnhub.io/register) |
| Webull | Quotes, your watchlists, news, positions | Webull website, OpenAPI Management. Webull reviews the request first. |
| Discord | Your room on the dashboard, slash commands, posting | [Discord Developer Portal](https://discord.com/developers/applications) |
| ElevenLabs | A natural voice | An API key with access to Text to Speech |
| X | Posts from the accounts in the list | X Developer Portal. The free plan may refuse reads. |
| Claude | Writes the read in full sentences. Optional, billed by Anthropic. | [Claude Console](https://platform.claude.com/settings/keys) |

Without a price feed, the Overview, Sectors, Ideas, Options and Flow screens show made-up figures and say so. The news and Discord scores never use made-up data.

You can use environment variables instead: `FINNHUB_API_KEY`, `WEBULL_APP_KEY`, `WEBULL_APP_SECRET`, `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID`, `DISCORD_POST_CHANNEL_ID`, `DISCORD_WEBHOOK_URL`, `DISCORD_ADMINS`, `ELEVENLABS_API_KEY`, `X_BEARER_TOKEN`, `CENTRAL_ANTHROPIC_KEY`. Never write a key into a file in this folder: the repository is public.

## Set up the Discord bot

1. In the Discord Developer Portal, create an application named LA CENTRAL SRT and open its **Bot** page.
2. Turn on **Message Content Intent**. Reset and copy the token.
3. Paste the token under Keys, Discord. Use the invite link that appears to add the bot to your server. You need the Manage Server permission there.
4. In Discord, turn on Developer Mode, right-click a channel and choose **Copy Channel ID**. Paste the channels to read and the channel to post in.
5. For slash commands, run `pip install discord.py`. Without it the dashboard still reads your channels.

### A room where you can't add bots

If you only read a trading room, you can't invite a bot there. Make your own server instead:

1. Create a server and a text channel in it, such as `#room-feed`.
2. In the room, open each announcement channel you want and press **Follow**, choosing your server and that channel. Only announcement channels show Follow, and only new posts come through.
3. Invite the bot to your own server and read `#room-feed`.

Discord delivers followed posts under the source channel's name, not the person who wrote them. Under Keys, Discord, list the admins' names (or set `DISCORD_ADMINS`) and a post that names one is credited to them, such as "Mike via Room #alerts". Followed posts count toward the room score.

The bot starts and stops with the dashboard. Commands: `/pulse`, `/split`, `/quote`, `/headlines`, `/room`, `/note`, `/central`.

It only sees servers it was invited to. Messages are kept for 7 days on your computer.

## The widget

Open it from the top bar or at <http://localhost:8765/widget/>. **Float** keeps it above every other window in Chrome and Edge. You can also install it as an app from the address bar.

## How the scores work

- Scores run from −100 (bearish) to +100 (bullish) and come from the words used: "beats" and "raises outlook" push up, "misses" and "probe" push down. In Discord, "calls", "long" and "over 772" push up, "puts" and "stopped out" push down.
- Newer items count more. One ticker or one loud member cannot decide the result.
- With little evidence the score is pulled toward zero, and below a minimum the two sides are not compared at all.
- Point at a headline's score to see which words drove it.

On 4,767 labelled financial headlines it had not seen ([SEntFiN](https://github.com/pyRis/SEntFiN), mostly from the Indian press), it called a direction on 77% of the clear ones and was right 95% of the time. The Discord scoring has only been checked against hand-written examples, because no public set of labelled trading-room messages was available.

Word scoring misses irony and context. Treat a wide split as a reason to look, not a signal to trade.

## Keyboard

`Ctrl K` finds a ticker or command. `1` to `8` switch screens, `B` reads a briefing, `V` listens for a command, `R` refreshes, `Esc` closes.

## For developers

```bash
python -m unittest discover -s tests
```

| Path | What it is |
|---|---|
| `demo_server.py` | Web server, on this computer only |
| `engine/trading/central_agent.py`, `lexicon.py` | The agent and the word scoring |
| `engine/trading/discord_client.py`, `central_bot.py` | Discord, both directions |
| `engine/trading/webull_client.py` | Webull OpenAPI, read only |
| `engine/trading/voice_client.py` | ElevenLabs, with an on-disk cache and a daily limit |
| `www/command`, `www/widget` | The dashboard and the widget |
| `www/shared` | What both use: the globe, the voice, styles and Earth imagery |

Image and font credits are in [`www/shared/CREDITS.md`](www/shared/CREDITS.md).

---

<details>
<summary>The original voice assistant</summary>

This project began as a desktop voice assistant called Jarvis, and that part still works. It listens for the word "jarvis", opens programs, plays YouTube and Spotify, checks the weather and makes calls through an Android phone.

```bash
pip install -r requirements.txt
python run.py
```

It also understands "market regime", "flow scan", "sector sentiment" and "refresh market data". The older, lighter dashboard is at `/trading/`.

</details>
