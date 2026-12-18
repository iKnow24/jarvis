"""Jarvis on Discord: Sharan's second brain from the phone.

Slash commands (anywhere the bot is: Sharan's private server or a DM with the bot):
  /ask <question> [strong]   Claude answers from the vault (API credits; Haiku by default, `strong` or "!" = Sonnet)
  /search <words> [room]     free: top matching notes with snippets
  /note <name>               free: a note, with autocomplete; long notes come as an attached .md
  /today                     free: today's daily note + Home › Up next
  /save <text> [title]       free: a new note in 00 Inbox (source: discord), filed by the next daily run
  /new                       start a fresh /ask conversation in this channel
  /gpt <question>            ChatGPT (OpenAI API, Keychain `brain-openai`); only the question is sent
  /grok <question>           Grok (xAI API, Keychain `brain-xai`); only the question is sent
A plain DM to the bot (or an @mention in the server) works like /ask.

Room channels (#meals, #gym, #ideas, #money, #school, #research, #robotics, #career, #ventures): a plain post is filed
into the vault within a minute by filer.py (#meals → Meals.md with calorie + protein totals, #gym → Gym.md with a streak: no Claude; the others: Haiku picks the note, the code writes
Sharan's words as typed). ✅ + a reply say where it went; 📥 = left for the daily run (the 3×/day capture takes it).

#today: one live life board (board.py + life.py): a rendered picture (headline, finals countdown, key numbers) and
cards for today, finals & grades, waiting on you, the next 2 weeks, research, health. Edited every hour on the hour
and after each #meals post. Free (no Claude); an edit never notifies.

Locked to the bot's owner in the Discord Developer Portal (or `discord.owner_ids` in config.json); anyone else
gets nothing. Hidden folders, redaction and the no-send rule live in discord_core.py.

Run:  .venv/bin/python -m jarvis_agent.discord_bot      (launchd keeps it running: com.sharan.brain-discord-bot)
Token: Keychain `brain-discord-bot` (the same bot as the vault's #inbox capture). With no token yet, it waits.
Log:  ~/Library/Logs/Jarvis/discord.log (commands, timings and costs only, never message text).
"""
import asyncio
import datetime as dt
import hashlib
import io
import logging
import logging.handlers
import os
import re
import time

# The venv's Python (python.org build) ships without CA certificates, so TLS to discord.com fails with
# CERTIFICATE_VERIFY_FAILED. aiohttp builds its SSL context at import time, so point at macOS's built-in
# bundle before importing discord/aiohttp.
if not os.environ.get("SSL_CERT_FILE") and os.path.exists("/etc/ssl/cert.pem"):
    os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"

import discord
from discord import app_commands

from . import board as B
from . import life as L
from . import config as C
from . import discord_core as D
from . import filer as F
from . import keychain
from . import other_models
from .brain import friendly
from .vault import VaultError

LOG_DIR = os.path.expanduser("~/Library/Logs/Jarvis")
PYTHON = "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"   # what the vault's scripts run on
log = logging.getLogger("jarvis.discord")


def embeds(dicts):
    return [discord.Embed.from_dict(d) for d in dicts]


class OwnerTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.client.allowed(interaction.user):
            return True
        if interaction.type is not discord.InteractionType.autocomplete:
            log.warning("refused /%s from a user who isn't the owner",
                        interaction.command.name if interaction.command else "?")
            await interaction.response.send_message("🔒 This bot is private.", ephemeral=True)
        return False


class BrainBot(discord.Client):
    def __init__(self, cfg: C.Config, s: dict):
        intents = discord.Intents.default()
        intents.message_content = True            # same switch the #inbox capture needs
        super().__init__(intents=intents, activity=discord.Activity(type=discord.ActivityType.watching,
                                                                    name="your second brain"))
        self.cfg, self.s = cfg, s
        self.vault = D.DiscordVault(cfg.vault_path, s["hidden_folders"])
        self.index = D.NoteIndex(self.vault)
        self.owners = {int(i) for i in s.get("owner_ids") or []}
        self.brains: dict = {}
        self.locks: dict = {}
        self.filer = F.Filer(self.vault, cfg, s)
        self.pending: dict = {}                   # channel id → (messages waiting to be filed, timer task)
        self.file_lock = asyncio.Lock()           # one filing at a time: they edit the same notes
        self.board_msg = None                     # the live #today board message, once found or posted
        self.board_lock = asyncio.Lock()
        self.said_no_board = False
        self.cal_checked = None                   # when the bot last pulled Google Calendar for the board
        self.tree = OwnerTree(self)
        register(self)

    # ----- set-up -----
    async def setup_hook(self):
        if not self.owners:
            app = await self.application_info()
            if app.team:
                self.owners = {app.team.owner_id} if app.team.owner_id else {m.id for m in app.team.members}
            else:
                self.owners = {app.owner.id}
        synced = await self.tree.sync()
        log.info("signed in; %d commands synced; locked to %d owner account(s)", len(synced), len(self.owners))
        asyncio.create_task(self.board_loop())

    # ----- the live #today board (board.py): edited every hour, never a new ping -----
    async def board_loop(self):
        await self.wait_until_ready()
        while not self.is_closed():
            await self.pull_calendar()
            await self.update_board()
            now = self.now()
            nxt = (now + dt.timedelta(hours=1)).replace(minute=0, second=5, microsecond=0)
            await asyncio.sleep((nxt - now).total_seconds())

    async def pull_calendar(self):
        """Re-run the vault's gcal_sync.py so the board is at most an hour behind Google Calendar."""
        script = os.path.join(self.cfg.vault_path, "99 System", "Scripts", "gcal_sync.py")
        py = PYTHON if os.path.exists(PYTHON) else "/usr/bin/python3"
        if not os.path.isfile(script):
            return
        try:
            proc = await asyncio.create_subprocess_exec(py, script, stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL)
            try:
                if await asyncio.wait_for(proc.wait(), 90) == 0:
                    self.cal_checked = self.now()
            except asyncio.TimeoutError:
                proc.kill()
                log.warning("board: calendar pull timed out")
        except OSError:
            log.warning("board: couldn't run the calendar pull")

    def board_channel(self):
        for g in self.guilds:
            for c in g.text_channels:
                if c.name == B.CHANNEL:
                    return c
        return None

    async def update_board(self):
        ch = self.board_channel()
        if ch is None:
            if not self.said_no_board:
                log.info("board: no #%s channel yet", B.CHANNEL)
                self.said_no_board = True
            return
        async with self.board_lock:
            data = await asyncio.to_thread(L.collect, self.cfg.vault_path, self.now())
            png = await asyncio.to_thread(B.render_png, B.hero_html(data))
            embeds = [discord.Embed.from_dict(e) for e in B.cards(data, self.cal_checked, with_image=bool(png))]
            files = [discord.File(io.BytesIO(png), filename=B.IMAGE_NAME)] if png else []
            try:
                msg = self.board_msg if self.board_msg and self.board_msg.channel.id == ch.id else None
                if msg is None:
                    async for m in ch.history(limit=50):
                        if (m.author.id == self.user.id and m.embeds
                                and (m.embeds[0].title or "").startswith(B.TITLE_PREFIX)):
                            msg = m
                            break
                if msg:
                    await msg.edit(content=None, embeds=embeds, attachments=files)
                else:
                    msg = await ch.send(embeds=embeds, files=files, silent=True)
                self.board_msg = msg
                log.info("board: updated")
            except discord.NotFound:
                self.board_msg = None             # deleted: the next update posts a new one
            except discord.HTTPException:
                log.warning("board: couldn't post or edit")

    def allowed(self, user) -> bool:
        return bool(user) and not getattr(user, "bot", False) and user.id in self.owners

    def now(self) -> dt.datetime:
        return dt.datetime.now(self.cfg.tz)

    # ----- /ask -----
    def brain_for(self, key: int) -> D.DiscordBrain:
        if key not in self.brains:
            self.brains[key] = D.DiscordBrain(self.cfg, self.s["hidden_folders"])
        return self.brains[key]

    async def ask(self, key: int, question: str, strong: bool = False, status=None) -> dict:
        over = D.cap_message(float(self.s.get("monthly_cap_usd") or 0))
        if over:
            return {"error": over}
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            brain = self.brain_for(key)
            brain.emit = status or (lambda event: None)
            started = time.monotonic()
            try:
                result = await asyncio.to_thread(brain.ask, question, strong, f"discord-{key}-{int(time.time())}")
            except Exception as e:                # the brain catches API errors; this is anything else
                log.exception("ask failed")
                result = {"error": friendly(e)}
            log.info("ask: %.1fs, %s, $%.4f%s", time.monotonic() - started, result.get("model_name", "-"),
                     result.get("cost_usd", 0.0), " (error)" if result.get("error") else "")
            return result

    # ----- room channels → filed into the vault -----
    def queue_filing(self, m: discord.Message):
        msgs, timer = self.pending.get(m.channel.id, ([], None))
        if timer:
            timer.cancel()                        # a follow-up within the wait joins the same post
        msgs.append(m)
        self.pending[m.channel.id] = (msgs, asyncio.create_task(self.file_later(m.channel.id)))

    async def file_later(self, channel_id: int):
        try:
            await asyncio.sleep(F.WAIT_SECONDS)
        except asyncio.CancelledError:
            return
        msgs, _ = self.pending.pop(channel_id, ([], None))
        if msgs:
            await self.file_posts(msgs)

    async def file_posts(self, msgs: list):
        channel = getattr(msgs[0].channel, "name", "")
        text = "\n".join(m.content for m in msgs if (m.content or "").strip())
        photos = []
        for m in msgs:
            for a in m.attachments:
                if (a.content_type or "").startswith("image/") and (a.size or 0) <= F.IMAGE_MAX:
                    try:
                        photos.append((a.filename, await a.read()))
                    except discord.HTTPException:
                        log.warning("file: couldn't download a photo")
        when = msgs[0].created_at.astimezone(self.cfg.tz)
        async with self.file_lock:
            try:
                r = await asyncio.to_thread(self.filer.file, channel, text, photos, when, str(msgs[0].id))
            except Exception:
                log.exception("file: failed")
                r = {"status": "inbox", "reason": "something went wrong on the Mac", "cost": 0.0}
            if r["status"] == "filed":
                F.mark_filed(str(m.id) for m in msgs)
        log.info("file: #%s → %s%s, $%.5f", channel, r["status"],
                 f" ({r['action']})" if r.get("action") else "", r.get("cost", 0.0))
        try:
            if r["status"] == "filed":
                for m in msgs:
                    await m.add_reaction(F.FILED_EMOJI)
                if channel == "meals":
                    d = r.get("day") or {}
                    count = f"{d.get('meals', 0)} meal{'s' * (d.get('meals', 0) != 1)}"
                    note = f", {d['no_number']} with no calorie number" if d.get("no_number") else ""
                    protein = f" · **{d['protein']}g protein**" if d.get("protein") else ""
                    await msgs[-1].reply(f"🍽️ Logged · today: **{d.get('cal', 0):,} cal**{protein} ({count}{note})",
                                         mention_author=False, silent=True)
                    asyncio.create_task(self.update_board())   # the board's meal total
                elif channel == "gym":
                    g = r.get("gym") or {}
                    s, n = g.get("streak", 0), g.get("count7", 0)
                    await msgs[-1].reply(f"💪 Logged · 🔥 **{s}-day streak** · {n} workout{'s' * (n != 1)} in the last "
                                         "7 days", mention_author=False, silent=True)
                    asyncio.create_task(self.update_board())
                else:
                    await msgs[-1].reply(f"Filed → `{r['rel']}`", mention_author=False, silent=True)
            else:
                await msgs[-1].add_reaction(F.INBOX_EMOJI)
                await msgs[-1].reply(f"Left for the daily run: {r.get('reason') or 'unsure where it goes'}",
                                     mention_author=False, silent=True)
        except discord.HTTPException:
            log.warning("file: couldn't react or reply")

    # ----- plain DMs and @mentions → /ask -----
    async def on_message(self, m: discord.Message):
        if m.author.bot or not self.allowed(m.author) or not self.user:
            return
        is_dm = m.guild is None
        if not is_dm and getattr(m.channel, "name", "") in F.ROOM_CHANNELS and self.user not in m.mentions:
            self.queue_filing(m)
            return
        if not is_dm and (self.user not in m.mentions or getattr(m.channel, "name", "") == "inbox"):
            return                                # #inbox is the capture channel: never answer there
        text = re.sub(rf"<@!?{self.user.id}>", "", m.content or "").strip()
        if not text:
            return
        async with m.channel.typing():
            result = await self.ask(m.channel.id, text)
        for i, group in enumerate(D.pack(D.render_answer(text, result))):
            if i == 0:
                await m.reply(embeds=embeds(group), mention_author=False)
            else:
                await m.channel.send(embeds=embeds(group))


async def send(interaction: discord.Interaction, groups, file=None, edit_first=True):
    """First group replaces the deferred "thinking…" message; the rest follow. The file rides on the last."""
    for i, group in enumerate(groups):
        last = i == len(groups) - 1
        f = discord.File(io.BytesIO(file[1]), filename=file[0]) if (file and last) else None
        if i == 0 and edit_first:
            kwargs = {"content": None, "embeds": embeds(group)}
            if f:
                kwargs["attachments"] = [f]
            await interaction.edit_original_response(**kwargs)
        else:
            kwargs = {"embeds": embeds(group)}
            if f:
                kwargs["file"] = f
            await interaction.followup.send(**kwargs)


def register(bot: BrainBot):
    tree = bot.tree
    where = app_commands.allowed_contexts(guilds=True, dms=True, private_channels=False)
    how = app_commands.allowed_installs(guilds=True, users=False)
    rooms = [app_commands.Choice(name=r, value=r) for r in D.SEARCH_ROOMS]

    @tree.command(name="ask", description="Ask your second brain (Claude, from the vault)")
    @app_commands.describe(question="What do you want to know? Start with ! for the stronger model.",
                           strong="Use Sonnet: smarter, about 1-2¢ an ask instead of a fraction of a cent")
    @where
    @how
    async def ask(interaction: discord.Interaction, question: str, strong: bool = False):
        await interaction.response.defer(thinking=True)
        loop, pending, last = asyncio.get_running_loop(), [], [0.0]

        def status(event):                        # runs on the brain's thread
            if event.get("type") != "status" or time.monotonic() - last[0] < 1.2:
                return
            last[0] = time.monotonic()
            pending.append(asyncio.run_coroutine_threadsafe(
                interaction.edit_original_response(content=f"⏳ {event.get('text', '')}"), loop))

        result = await bot.ask(interaction.channel_id, question, strong, status)
        if pending:
            await asyncio.gather(*(asyncio.wrap_future(p) for p in pending), return_exceptions=True)
        await send(interaction, D.pack(D.render_answer(question, result)))

    @tree.command(name="search", description="Search your notes (free, no Claude)")
    @app_commands.describe(words="Words that must all appear in the note", room="Only search one room")
    @app_commands.choices(room=rooms)
    @where
    @how
    async def search(interaction: discord.Interaction, words: str, room: app_commands.Choice[str] | None = None):
        await interaction.response.defer(thinking=True)
        try:
            out = await asyncio.to_thread(bot.vault.search, words, room.value if room else "")
            groups = D.pack(D.render_search(words, out))
        except VaultError as e:
            groups = [D.render_error(str(e))]
        log.info("search: %s", "room" if room else "all")
        await send(interaction, groups)

    @tree.command(name="note", description="Open a note (free, no Claude)")
    @app_commands.describe(name="Start typing a note's name")
    @where
    @how
    async def note(interaction: discord.Interaction, name: str):
        await interaction.response.defer(thinking=True)
        file = None
        try:
            rel, text = await asyncio.to_thread(bot.vault.note, name)
            dicts, file = D.render_note(rel, text)
            groups = D.pack(dicts)
        except VaultError as e:
            groups = [D.render_error(str(e))]
        log.info("note: %s", "attached" if file else "inline")
        await send(interaction, groups, file)

    @note.autocomplete("name")
    async def note_names(interaction: discord.Interaction, current: str):
        if not bot.allowed(interaction.user):
            return []
        found = await asyncio.to_thread(bot.index.match, current)
        return [app_commands.Choice(name=label, value=value) for label, value in found]

    @tree.command(name="today", description="Today's daily note and what's up next (free, no Claude)")
    @where
    @how
    async def today(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        now = bot.now()
        text = await asyncio.to_thread(bot.vault.today, now)
        log.info("today")
        await send(interaction, D.pack(D.render_today(now, text)))

    @tree.command(name="save", description="Save a note to your Inbox (free; the daily run files it)")
    @app_commands.describe(text="What to save, in your words", title="Optional title (default: the first words)")
    @where
    @how
    async def save(interaction: discord.Interaction, text: str, title: str | None = None):
        await interaction.response.defer(thinking=True)
        name = title or " ".join(text.split()[:8])
        try:
            rel = await asyncio.to_thread(bot.vault.save_inbox_note, name, text, bot.now(),
                                          tags=["discord-save"], source="discord")
            groups = [D.render_saved(rel)]
        except VaultError as e:
            groups = [D.render_error(str(e))]
        log.info("save")
        await send(interaction, groups)

    @tree.command(name="new", description="Start a fresh /ask conversation in this channel")
    @where
    @how
    async def new(interaction: discord.Interaction):
        bot.brains.pop(interaction.channel_id, None)
        await interaction.response.send_message("🆕 Fresh conversation. Earlier messages here are forgotten.",
                                                ephemeral=True)

    async def other_model(interaction: discord.Interaction, which: str, question: str):
        await interaction.response.defer(thinking=True)
        result = await asyncio.to_thread(other_models.ask, which, question, bot.s)
        name = other_models.PROVIDERS[which]["name"]
        log.info("%s: %s%s", which, result.get("model", "-"), " (error)" if result.get("error") else "")
        if result.get("error"):
            await interaction.edit_original_response(content=f"⚠️ {result['error']}")
            return
        parts = other_models.chunks(f"**{name}** · `{result['model']}`\n{result['text']}")
        await interaction.edit_original_response(content=parts[0])
        for part in parts[1:]:
            await interaction.followup.send(part)

    @tree.command(name="gpt", description="Ask ChatGPT (OpenAI). Only your question is sent, never your notes")
    @app_commands.describe(question="What do you want to ask ChatGPT?")
    @where
    @how
    async def gpt(interaction: discord.Interaction, question: str):
        await other_model(interaction, "gpt", question)

    @tree.command(name="grok", description="Ask Grok (xAI). Only your question is sent, never your notes")
    @app_commands.describe(question="What do you want to ask Grok?")
    @where
    @how
    async def grok(interaction: discord.Interaction, question: str):
        await other_model(interaction, "grok", question)

    @tree.error
    async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CheckFailure):
            return
        log.exception("command failed", exc_info=error)
        msg = embeds(D.render_error("Something went wrong on the Mac. The log has details."))
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embeds=msg)
            else:
                await interaction.response.send_message(embeds=msg, ephemeral=True)
        except discord.HTTPException:
            pass

    return {"ask": ask, "search": search, "note": note, "note_names": note_names, "today": today,
            "save": save, "new": new, "gpt": gpt, "grok": grok}


# ---------------------------------------------------------------- run forever (launchd)

def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(os.path.join(LOG_DIR, "discord.log"), maxBytes=1_000_000, backupCount=2)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for name, level in (("jarvis.discord", logging.INFO), ("discord", logging.WARNING)):
        lg = logging.getLogger(name)
        lg.setLevel(level)
        lg.addHandler(h)


def main():
    setup_logging()
    cfg, s = C.load(), D.settings()
    bad_token, retry_at, said_waiting = None, 0.0, False
    while True:
        token = keychain.read(s["token_service"])
        digest = hashlib.sha256(token.encode()).hexdigest() if token else None
        if not token or digest == bad_token or time.time() < retry_at:
            if not said_waiting:
                log.info("waiting for a bot token in Keychain `%s` (checks every minute)", s["token_service"])
                said_waiting = True
            time.sleep(60)
            continue
        said_waiting = False
        bot = BrainBot(cfg, s)
        try:
            bot.run(token, log_handler=None)
            log.info("disconnected; reconnecting in 10 s")
            time.sleep(10)
        except discord.LoginFailure:
            bad_token = digest
            log.error("Discord rejected the bot token. Store a fresh one: "
                      "security add-generic-password -U -a \"$USER\" -s %s -w", s["token_service"])
        except discord.PrivilegedIntentsRequired:
            retry_at = time.time() + 300
            log.error("Turn on Message Content Intent (Developer Portal › Bot); trying again in 5 minutes")
        except Exception:
            log.exception("bot stopped; restarting in 30 s")
            time.sleep(30)


if __name__ == "__main__":
    main()
