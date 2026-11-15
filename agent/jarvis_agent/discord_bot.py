"""Jarvis on Discord: Sharan's second brain from the phone.

Slash commands (anywhere the bot is: Sharan's private server or a DM with the bot):
  /ask <question> [strong]   Claude answers from the vault (API credits; Haiku by default, `strong` or "!" = Sonnet)
  /search <words> [room]     free: top matching notes with snippets
  /note <name>               free: a note, with autocomplete; long notes come as an attached .md
  /today                     free: today's daily note + Home › Up next
  /save <text> [title]       free: a new note in 00 Inbox (source: discord), filed by the next daily run
  /new                       start a fresh /ask conversation in this channel
A plain DM to the bot (or an @mention in the server) works like /ask.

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

import discord
from discord import app_commands

from . import config as C
from . import discord_core as D
from . import keychain
from .brain import friendly
from .vault import VaultError

LOG_DIR = os.path.expanduser("~/Library/Logs/Jarvis")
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

    # ----- plain DMs and @mentions → /ask -----
    async def on_message(self, m: discord.Message):
        if m.author.bot or not self.allowed(m.author) or not self.user:
            return
        is_dm = m.guild is None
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
            "save": save, "new": new}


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
