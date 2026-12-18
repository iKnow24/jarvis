# Jarvis

Sharan's always-available assistant in the macOS menu bar. Press **⌃⌥J**, type or talk, and it answers from the Obsidian vault (the "second brain"). It can tell you what's due, read today's list, save notes to the Inbox, and draft texts and calls that only go out when you click.

It runs on the **Claude API** (pay per use, billed by Anthropic separately from the Claude Pro plan), not on `claude -p`, so it doesn't use up Pro's limits.

```
 menu bar ✦  ──  SwiftUI app (app/Sources)            Python brain (agent/jarvis_agent)
                 • hotkey + prompt panel               • Claude API (official `anthropic` SDK)
                 • mic (Apple on-device speech)  ⇄     • vault tools: today, due, search, read, save
                 • speaks replies                JSON  • routes Haiku ↔ Sonnet, logs tokens + cost
                 • Confirm cards → Messages / tel:      • can only *ask* for a confirmation
```

## What it does

| Ask | What happens |
|---|---|
| "what's due this week?" | Reads your **Webcourses calendar feed** live. With no feed saved, it reads the Canvas block in `40 School & Research/Classes/Fall 2026.md` and says how old that is. |
| "what's on my list today?" | Reads today's daily note (`20 Thoughts/Daily/<date>.md`) plus **Home › Up next**. With no note yet for today, it says so and shows yesterday's open to-dos. |
| "take a note: …" / "remind me Friday to …" | Writes a new note to **`00 Inbox/`** in the vault's format (`source: jarvis`). A dated item gets a `due:` line, and your next daily run moves it onto the to-do list and Up next. |
| "text Gokul I'm running late" / "text me …" | Shows a **Confirm card** with the recipient (looked up in Contacts) and the exact text. **Nothing sends until you click Send.** |
| "call Mom" | Confirm card, then your Mac opens the iPhone call prompt. You tap **Call** there. |
| anything about your notes | Follows the vault's own path: `AGENTS.md`, then `CONTEXT.md`, then the room's `CONTEXT.md`, then only the notes it needs. |

**Rules it keeps:** These are the vault's rules plus the ones from the Jarvis brief.
- Facts only, nothing invented. If two notes disagree, it says so and stops.
- It writes only to `00 Inbox/`, never overwrites a note, and never deletes one.
- It never opens the personal-documents folder: the path check refuses any spelling of it.
- It never sends a text or starts a call on its own. The Python side can't send at all; only the app's Send and Call buttons can.
- It tells you what's due, but won't help do Chem, Calc or Intro to C coursework.

## Setup (one time)

You need the Command Line Tools and `uv`. Both are already on this Mac; you don't need Xcode.

1. **API key → Keychain.** In the Claude Console (platform.claude.com), go to **API Keys → Create Key**, then run this in Terminal and paste the key when it asks. The key never shows on screen:
   ```bash
   security add-generic-password -U -a "$USER" -s jarvis-anthropic-api-key -w
   ```
   Jarvis also accepts the service name `jarvis-anthropic`.
2. **Webcourses feed → Keychain** (for live due dates). In Webcourses, open **Calendar → Calendar Feed** (bottom right) and copy the link. Then run this and paste the link:
   ```bash
   security add-generic-password -U -a "$USER" -s jarvis-canvas-feed -w
   ```
   The link contains a private token. That's why it lives in Keychain, never in the vault or this repo.
3. **Install and build:**
   ```bash
   cd ~/Documents/Code/jarvis && scripts/setup.sh
   ```
4. **Start it:**
   ```bash
   open ~/Documents/Code/jarvis/build/Jarvis.app
   ```
   A ✦ appears in the menu bar and the panel opens once.

The first time you use each feature, macOS asks once: access to your **Documents** and **Downloads** folders (the vault lives in Downloads), **Contacts** (finding who to text), **Automation → Messages** (sending after you click Send), and **Microphone + Speech Recognition** (the mic button). The app is ad-hoc signed, so after a rebuild macOS may ask again.

**Start at login (optional):** System Settings → General → Login Items → **+** → `build/Jarvis.app`.

## Using it

- **⌃⌥J** opens or hides the panel. **Esc** hides it. **⌘L** (or the mic) listens and sends after a short pause.
- Start an ask with **`!`** to use the stronger model, e.g. `!help me plan my week`.
- Replies are spoken. Turn that off with the menu's **Speak replies**, or stop one with **Stop talking**.
- The menu shows **This month: $x.xx (estimate)** and has **New conversation**, **Always use Sonnet 5.5**, **Open usage log**, **Restart brain** and **Quit**.
- A conversation carries over between asks and starts fresh after 30 minutes idle, or with **New chat**.

## Cost

Prices are per million tokens (Claude API, checked 2026-11-11):

| Model | Used for | Input | Output | Cache read |
|---|---|---|---|---|
| `claude-haiku-5-5` | everything by default (effort `low`) | $0.10 | $0.50 | $0.01 |
| `claude-sonnet-5-5` | asks starting with `!`, "help me decide / compare / plan my week…", asks over 400 characters (effort `medium`) | $2.00 | $10.00 | $0.10 |

The fixed prompt (Jarvis rules, `AGENTS.md`, `CONTEXT.md`, conventions, privacy, tool list) is about 7.3K tokens. It's **prompt-cached**, so repeat asks within 5 minutes pay about a tenth of the input price for it. Measured on 2026-11-11:
- Haiku asks cost **$0.0002–0.0013** each. The higher number is the first ask, which writes the cache.
- The first Sonnet ask cost **$0.02** (cache write). Later Sonnet asks within 5 minutes cost far less.
- At about 20 asks a day, mostly Haiku, that comes to **well under $1/month**. Heavy Sonnet use adds roughly $0.01–0.02 per ask.

Every API call is logged, with tokens, model, router reason and cost, to `~/Library/Application Support/Jarvis/usage.jsonl`. The menu's month-to-date figure adds up that log using the prices in `agent/jarvis_agent/config.py`. It's an estimate: the **Claude Console → Usage / Billing** page is the real bill.

## Changing models

Copy `config.example.json` to `config.json` (it is gitignored) and set `vault_path`. Edit `config.json`, then choose **Restart brain** from the menu:

```json
"default_model": "claude-haiku-5-5",
"strong_model": "claude-sonnet-5-5",
"effort": { "claude-haiku-5-5": "low", "claude-sonnet-5-5": "medium", "claude-opus-5-5": "medium" }
```

- To use Opus for hard asks, set `"strong_model": "claude-opus-5-5"` ($4/$20 per M tokens).
- If you add a model that isn't listed, also add its prices to `PRICES` in `agent/jarvis_agent/config.py`, or the cost estimate prices it like Sonnet.
- The router's trigger words are `STRONG_HINTS` in `agent/jarvis_agent/brain.py`.
- Sonnet and Opus requests turn on the API's server-side refusal fallback (`fallbacks: "default"`). Haiku 5.5 has no fallback.
- The hotkey is `"hotkey"` in `config.json` (e.g. `"ctrl+option+space"`). Quit and reopen Jarvis to apply a change.

## How it's built

- **`app/Sources/`**: SwiftUI `MenuBarExtra` with a floating panel. The global hotkey uses Carbon `RegisterEventHotKey`, which needs no Accessibility permission. It also handles Apple speech (`SFSpeechRecognizer`, on-device), `AVSpeechSynthesizer` for spoken replies, Contacts lookup, and sending through Messages (`osascript`, with the recipient and text passed as arguments). `scripts/build_app.sh` compiles it with `swiftc` and ad-hoc signs it.
- **`agent/jarvis_agent/`**: the brain, which the app runs as a child process. They talk in JSON lines over stdin and stdout; `server.py` documents the protocol.
  - `brain.py`: the tool loop on `client.beta.messages.create`.
    - It's hand-written rather than the SDK's beta tool runner. Jarvis keeps one running conversation, so every turn has to land in history exactly once. The text and call tools block on your click and must never run twice.
    - History is append-only, and thinking blocks are passed back unchanged.
    - The system prompt has a cache breakpoint, and automatic caching covers the conversation tail. The time of day goes in a mid-conversation system message, so the cached prefix never changes.
  - `tools.py`: the eight tools. `vault.py` holds the path safety, search, the today view and Inbox writing. `canvas.py` parses the iCal feed and falls back to the vault.
  - `usage.py`: the cost log.
- **Secrets** come from the Keychain at startup and never touch disk or logs.

Brain logs go to `~/Library/Logs/Jarvis/agent.log`.

## Jarvis on Discord

The same brain also answers in Sharan's private Discord server and in DMs with the bot, so the vault is reachable from the phone. It's a separate always-on process (`agent/jarvis_agent/discord_bot.py`, logic in `discord_core.py`), kept running by launchd as `com.sharan.brain-discord-bot`. It doesn't need the menu-bar app.

| Command | What it does | Cost |
|---|---|---|
| `/ask <question>` (or a plain DM / @mention) | Claude answers from the vault. `strong` or a leading `!` uses Sonnet | API credits, like the panel |
| `/search <words> [room]` | Top matching notes with snippets | free |
| `/note <name>` | Opens a note, with autocomplete. Long notes come as an attached `.md` | free |
| `/today` | Today's daily note plus Home › Up next | free |
| `/save <text> [title]` | New note in `00 Inbox/` (`source: discord`); the next daily run files it | free |
| `/new` | Fresh `/ask` conversation in this channel | free |
| #today (no command) | A live life board: one message the bot edits every hour and after each #meals post. A picture (headline, finals countdown, key numbers; HTML rendered by headless Chrome) plus cards: still today, to-do, finals (dates only, no grades), waiting on you, next 2 weeks, research plan, gym & food (🔥 streak, 7-day view, calories + protein). #gym → `10 Personal/Gym.md` (no Claude). `life.py` reads the vault, `board.py` draws it, and it re-runs the vault's `gcal_sync.py` first | free |
| a plain post in a room channel (#meals, #ideas, #money, #school, #research, #robotics, #career, #ventures) | Filed into the vault within a minute (`filer.py`): #meals → `10 Personal/Meals.md` with no Claude; other rooms → Haiku picks an existing note or a new one, the code appends Sharan's words under `## From Discord`. ✅ + a reply = filed, 📥 = left for the daily run | #meals free; others ≈ $0.0005 a post |

**Rules it keeps:**
- **Owner only.** It answers only the bot's owner in the Developer Portal; anyone else gets "This bot is private."
- **Everything it posts is stored on Discord's servers.** So it never reads, searches or lists the hidden folders: by default `30 Friends`, `90 Sources` and `60 Career/Outreach/People`. On top of that, the personal-documents folder is always refused.
- **Secrets are stripped.** Anything that looks like a key, a token or a secret link is replaced with `[redacted]` before it's sent.
- **No sending.** It has no text or call tools. `/ask` and `/save` write only new notes to `00 Inbox/`.
- **Room filing writes only inside that channel's room** (photos → `90 Sources/Attachments`), and only appends or creates: it never changes or deletes a line, and never touches hubs, daily notes, archives or the hidden folders. Haiku never writes text, it only picks from the notes it was offered (checked in code). Filed message ids go to `~/.sharans-brain/discord_filed.txt` so the vault's 3×/day capture skips them. Spend counts toward the same cap.
- **Spend cap.** `/ask` pauses once this month's estimated API spend (Jarvis + Discord) reaches `discord.monthly_cap_usd` (default $5). The other commands keep working.
- **Settings.** All of these live under `"discord"` in `config.json`. After a change, restart the bot (command below).

**Setup:** the bot is the one made for the vault's #inbox capture (vault note *Discord Inbox*). Its token is in Keychain `brain-discord-bot`. Until a token is there, the service just waits; once it appears, the bot signs in within a minute and registers its slash commands.

```bash
launchctl kickstart -k gui/$(id -u)/com.sharan.brain-discord-bot   # restart (after a config change)
launchctl bootout gui/$(id -u)/com.sharan.brain-discord-bot        # turn it off
tail -f ~/Library/Logs/Jarvis/discord.log                          # what it's doing (no message text is logged)
```

## Testing

```bash
cd ~/Documents/Code/jarvis/agent
.venv/bin/python -m unittest discover -s tests          # offline: vault safety, today view, Inbox notes, iCal, costs, router, Discord bot
.venv/bin/python -m jarvis_agent.cli "what's due this week?"   # one live ask from Terminal (text/call cards auto-cancel)
```

## Not in v1 (ideas for v2)

- Due dates from email (Gmail or Knights email), and Amgen Camp tasks.
- Writing dated items straight into the daily note To-do and Home › Up next. Today they go through the Inbox and the daily run.
- SMS fallback for numbers without iMessage. Today it sends as iMessage only.
- An offline local model (Ollama) when there's no internet. Small local models are unreliable at multi-step tool use, so this is a fallback idea only.
- A properly signed build, so macOS stops asking for permissions again after each rebuild.
