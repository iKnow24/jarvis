"""Offline tests for the Discord bot: no Discord connection, no API calls, a throwaway vault.
Run:  .venv/bin/python -m unittest discover -s tests -v
"""
import asyncio
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

import discord

from jarvis_agent import discord_core as D
from jarvis_agent.config import Config
from jarvis_agent.vault import VaultError

TZ = ZoneInfo("America/New_York")
NOW = dt.datetime(2026, 11, 15, 9, 30, tzinfo=TZ)
HIDDEN = ["30 Friends", "90 Sources", "60 Career/Outreach/People"]
FAKE_KEY = "sk-ant-api03-" + "x" * 40
PERSONAL_DOCS = "10 Personal/Important_Docs"   # any spelling the vault's block pattern catches

FILES = {
    "AGENTS.md": "# Agents\nentry file",
    "CONTEXT.md": "# Routing",
    "_config/conventions.md": "# Conventions",
    "_config/privacy.md": "# Privacy",
    "Home.md": "# Home\n## Up next\n- **Tue 11/17:** Chem exam [[Fall 2026]]\n\n## Other\nx\n",
    "20 Thoughts/Daily/2026-11-15.md": "---\ntype: daily\n---\n# Sunday\n← [[Thoughts]]\n## 🎯 Top 3\n- [ ] Study chem\n- [x] Laundry\n",
    "40 School & Research/Classes/Fall 2026.md": "---\ntype: note\ntags: [school, classes]\nupdated: 2026-11-14\n---\n"
        "# Fall 2026\n← [[School & Research]]\n## Exams\n| Class | Date |\n|---|---|\n| Chem | Nov 17 |\n"
        "Chem exam on [[Home|the home page]] and ![[photo.png]]\n- [ ] review stoichiometry\n",
    "40 School & Research/Learning AI/Claude tricks.md": f"# Claude tricks\nhooks are neat\napi key: {FAKE_KEY}\n",
    "30 Friends/Alex Doe.md": "# Alex Doe\nchem study partner, private stuff",
    "90 Sources/Claude Sessions/chem chat.md": "# chem chat\nraw chem transcript",
    "60 Career/Outreach/People/Pat Lee.md": "# Pat Lee\nchem recruiter",
    "60 Career/Jobs.md": "# Jobs\nchem companies list",
    f"{PERSONAL_DOCS}/passport.md": "# passport chem",
    "99 System/Archive/old chem.md": "# old chem",
    "70 Ventures & Clubs/Long.md": "# Long\n" + "\n".join(f"line {i} " + "word " * 30 for i in range(200)),
}


def make_vault():
    tmp = tempfile.mkdtemp()
    for rel, text in FILES.items():
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    os.makedirs(os.path.join(tmp, "00 Inbox"), exist_ok=True)
    return tmp


class VaultPrivacy(unittest.TestCase):
    def setUp(self):
        self.root = make_vault()
        self.v = D.DiscordVault(self.root, HIDDEN)

    def test_hidden_folders_refused_everywhere(self):
        for rel in ("30 Friends/Alex Doe.md", "90 Sources/Claude Sessions/chem chat.md",
                    "60 Career/Outreach/People/Pat Lee.md", "30 Friends"):
            with self.assertRaises(VaultError, msg=rel):
                self.v.read_note(rel)
        with self.assertRaises(VaultError):
            self.v.note("30 Friends/Alex Doe")
        self.assertIsNone(self.v.find_note("Alex Doe"))
        with self.assertRaises(VaultError):
            self.v.note("Alex Doe")
        out = self.v.search("chem")
        for leak in ("Alex", "chem chat", "Pat Lee", "passport", "old chem"):
            self.assertNotIn(leak, out)
        self.assertIn("Fall 2026", out)
        self.assertIn("Jobs", out)
        self.assertNotIn("30 Friends", self.v.list_folder(""))
        self.assertNotIn("90 Sources", self.v.list_folder(""))
        self.assertNotIn("People", self.v.list_folder("60 Career/Outreach"))
        names = [n for n, _ in D.NoteIndex(self.v).all()]
        for hidden in ("Alex Doe", "Pat Lee", "passport", "old chem"):
            self.assertNotIn(hidden, names)

    def test_personal_documents_still_blocked(self):
        with self.assertRaises(VaultError):
            self.v.note(f"{PERSONAL_DOCS}/passport.md")
        with self.assertRaises(VaultError):
            self.v.search("passport", PERSONAL_DOCS)

    def test_note_by_name_and_path(self):
        rel, text = self.v.note("Fall 2026")
        self.assertEqual(rel, "40 School & Research/Classes/Fall 2026.md")
        self.assertEqual(self.v.note("40 School & Research/Classes/Fall 2026")[0], rel)
        with self.assertRaises(VaultError):
            self.v.note("../../etc/passwd")
        with self.assertRaises(VaultError):
            self.v.note("no such note")

    def test_autocomplete(self):
        found = D.NoteIndex(self.v).match("fall")
        self.assertEqual(found[0][1], "40 School & Research/Classes/Fall 2026.md")
        self.assertTrue(all(len(a) <= 100 and len(b) <= 100 for a, b in found))
        self.assertLessEqual(len(D.NoteIndex(self.v).match("")), 25)


class Formatting(unittest.TestCase):
    def test_redact(self):
        text = (f"key {FAKE_KEY} and mongodb+srv://u:p@host/db\npassword: hunter2\n"
                "feed https://calendar.google.com/calendar/ical/abc/private-123abc/basic.ics\n"
                "canvas https://webcourses.ucf.edu/feeds/calendars/x.ics?token=abc123 ok")
        out = D.redact(text)
        for leak in ("x" * 40, "u:p@host", "hunter2", "private-123abc", "abc123"):
            self.assertNotIn(leak, out)
        self.assertIn("ok", out)

    def test_to_discord(self):
        out = D.to_discord(FILES["40 School & Research/Classes/Fall 2026.md"])
        self.assertNotIn("type: note", out)
        self.assertNotIn("[[", out)
        self.assertIn("**Exams**", out)
        self.assertIn("Chem · Nov 17", out)
        self.assertNotIn("|---", out)
        self.assertIn("the home page", out)
        self.assertIn("🖼 photo.png", out)
        self.assertIn("☐ review stoichiometry", out)

    def test_chunk_and_pack(self):
        text = "\n".join("x" * 300 for _ in range(60))
        parts = D.chunk(text, 3900)
        self.assertTrue(all(len(p) <= 3900 for p in parts))
        self.assertEqual("\n".join(parts).replace("\n", ""), text.replace("\n", ""))
        self.assertTrue(all(len(p) <= 100 for p in D.chunk("y" * 1000, 100)))
        msgs = D.pack(D.embeds_for(text, title="t", footer="f"))
        for group in msgs:
            self.assertLessEqual(len(group), 10)
            self.assertLessEqual(sum(D.embed_len(e) for e in group), 6000)
            for e in group:
                self.assertLessEqual(len(discord.Embed.from_dict(e)), 6000)
                self.assertLessEqual(len(e["description"]), 4096)


class Renderers(unittest.TestCase):
    def setUp(self):
        self.root = make_vault()
        self.v = D.DiscordVault(self.root, HIDDEN)

    def test_search(self):
        [e] = D.render_search("chem", self.v.search("chem"))
        self.assertIn("match", e["description"])
        names = [f["name"] for f in e["fields"]]
        self.assertTrue(any("Fall 2026" in n for n in names))
        self.assertLessEqual(len(discord.Embed.from_dict(e)), 6000)
        [none] = D.render_search("zzzz", self.v.search("zzzz"))
        self.assertIn("No notes match", none["description"])

    def test_note_short_and_long(self):
        embeds, file = D.render_note(*self.v.note("Fall 2026"))
        self.assertIsNone(file)
        self.assertIn("Fall 2026", embeds[0]["title"])
        self.assertIn("updated 2026-11-14", embeds[0]["footer"]["text"])
        embeds, file = D.render_note(*self.v.note("Long"))
        self.assertEqual(file[0], "Long.md")
        self.assertIn("attached", embeds[0]["description"])
        self.assertLessEqual(len(embeds[0]["description"]), 4096)

    def test_note_redacts(self):
        embeds, _ = D.render_note(*self.v.note("Claude tricks"))
        self.assertNotIn("x" * 40, embeds[0]["description"])
        self.assertIn("[redacted]", embeds[0]["description"])

    def test_today(self):
        [e] = D.render_today(NOW, self.v.today(NOW))
        self.assertEqual(e["title"], "📅 Sunday, Nov 15")
        self.assertIn("**Today's note**", e["description"])
        self.assertIn("**Up next**", e["description"])
        self.assertIn("Chem exam", e["description"])

    def test_answer(self):
        r = {"text": "## Due\n- Chem exam Tue [[Fall 2026]]", "model_name": "Haiku 5.5", "cost_usd": 0.0004,
             "month_usd": 0.12}
        [e] = D.render_answer("what's due?", r)
        self.assertIn("**Due**", e["description"])
        self.assertNotIn("[[", e["description"])
        self.assertIn("Haiku 5.5 · $0.0004", e["footer"]["text"])
        self.assertIn("what's due?", e["author"]["name"])
        [err] = D.render_answer("q", {"error": "No Claude API key"})
        self.assertEqual(err["color"], D.BAD)
        long = D.render_answer("q", {"text": "z " * 5000, "model_name": "Haiku 5.5"})
        self.assertGreater(len(long), 1)


class BrainSetup(unittest.TestCase):
    def setUp(self):
        self.root = make_vault()
        self.cfg = Config(vault_path=self.root)

    def test_tools_and_prompt(self):
        names = [t["name"] for t in D.DISCORD_TOOLS]
        self.assertNotIn("draft_text", names)
        self.assertNotIn("draft_call", names)
        self.assertIn("save_note", names)
        with mock.patch("jarvis_agent.keychain.first", return_value=(None, None)):
            b = D.DiscordBrain(self.cfg, HIDDEN)
        self.assertIs(b.tools, D.DISCORD_TOOLS)
        self.assertIn("Discord stores everything you post", b.system_text)
        self.assertIn("entry file", b.system_text)               # the vault's AGENTS.md is still in there
        self.assertIsInstance(b.vault, D.DiscordVault)
        out, err = b.box.run("read_note", {"path": "30 Friends/Alex Doe.md"})
        self.assertTrue(err)
        out, err = b.box.run("draft_text", {"to": "Mom", "message": "hi"})
        self.assertIn("Not available from Discord", out)
        out, err = b.box.run("save_note", {"title": "idea", "body": "a thought"})
        self.assertFalse(err)
        saved = open(os.path.join(self.root, "00 Inbox", "idea.md"), encoding="utf-8").read()
        self.assertIn("source: discord", saved)
        self.assertIn("tags: [discord]", saved)
        self.assertIn("No Claude API key", b.ask("hello")["error"])

    def test_cap(self):
        with mock.patch("jarvis_agent.usage.month_to_date", return_value=6.0):
            self.assertIn("cap", D.cap_message(5.0))
        with mock.patch("jarvis_agent.usage.month_to_date", return_value=1.0):
            self.assertEqual(D.cap_message(5.0), "")

    def test_settings(self):
        p = os.path.join(self.root, "config.json")
        with open(p, "w") as f:
            f.write('{"vault_path": "x", "discord": {"monthly_cap_usd": 2, "bogus": 1}}')
        s = D.settings(p)
        self.assertEqual(s["monthly_cap_usd"], 2)
        self.assertNotIn("bogus", s)
        self.assertEqual(s["hidden_folders"], D.DEFAULTS["hidden_folders"])
        self.assertEqual(D.settings("/nonexistent")["token_service"], "brain-discord-bot")


# ---------------------------------------------------------------- the Discord layer, with fake interactions

class FakeResponse:
    def __init__(self, log):
        self.log, self.done = log, False

    async def defer(self, thinking=False):
        self.done = True
        self.log.append(("defer", thinking))

    async def send_message(self, content=None, ephemeral=False, **kw):
        self.done = True
        self.log.append(("send_message", content, ephemeral))

    def is_done(self):
        return self.done


class FakeFollowup:
    def __init__(self, log):
        self.log = log

    async def send(self, **kw):
        self.log.append(("followup", kw))


class FakeInteraction:
    def __init__(self, user_id=42, channel_id=7):
        self.log = []
        self.user = mock.Mock(id=user_id, bot=False)
        self.channel_id = channel_id
        self.response = FakeResponse(self.log)
        self.followup = FakeFollowup(self.log)
        self.type = discord.InteractionType.application_command
        self.command = mock.Mock()
        self.command.name = "x"

    async def edit_original_response(self, **kw):
        self.log.append(("edit", kw))


class BotLayer(unittest.TestCase):
    def setUp(self):
        from jarvis_agent import discord_bot as B
        self.root = make_vault()
        cfg = Config(vault_path=self.root)
        self.bot = B.BrainBot(cfg, {**D.DEFAULTS, "owner_ids": [42]})
        self.cmds = {c.name: c for c in self.bot.tree.get_commands()}

    def run_cmd(self, cmd, inter=None, **kw):
        inter = inter or FakeInteraction()
        asyncio.run(self.cmds[cmd].callback(inter, **kw))
        return inter

    @staticmethod
    def embeds_sent(inter):
        out = []
        for entry in inter.log:
            if entry[0] in ("edit", "followup"):
                out += entry[1].get("embeds") or []
        return out

    def test_commands_registered_with_contexts(self):
        self.assertEqual(set(self.cmds), {"ask", "search", "note", "today", "save", "new", "gpt", "grok"})
        for c in self.cmds.values():
            self.assertTrue(c.allowed_contexts.guild and c.allowed_contexts.dm_channel)
            self.assertFalse(c.allowed_contexts.private_channel)
            self.assertTrue(len(c.description) <= 100)
        payload = [c.to_dict(self.bot.tree) for c in self.cmds.values()]
        self.assertTrue(all(p["name"] for p in payload))

    def test_owner_lock(self):
        self.assertTrue(self.bot.allowed(mock.Mock(id=42, bot=False)))
        self.assertFalse(self.bot.allowed(mock.Mock(id=99, bot=False)))
        stranger = FakeInteraction(user_id=99)
        self.assertFalse(asyncio.run(self.bot.tree.interaction_check(stranger)))
        self.assertEqual(stranger.log[0], ("send_message", "🔒 This bot is private.", True))
        auto = FakeInteraction(user_id=99)
        auto.type = discord.InteractionType.autocomplete
        self.assertFalse(asyncio.run(self.bot.tree.interaction_check(auto)))
        self.assertEqual(auto.log, [])                       # autocomplete: refuse silently
        self.assertTrue(asyncio.run(self.bot.tree.interaction_check(FakeInteraction())))

    def test_search_note_today_save(self):
        [e] = self.embeds_sent(self.run_cmd("search", words="chem"))
        self.assertIn("match", e.description)
        self.assertNotIn("Alex", str(e.to_dict()))
        inter = self.run_cmd("note", name="Long")
        edit = [x for x in inter.log if x[0] == "edit"][0][1]
        self.assertEqual(edit["attachments"][0].filename, "Long.md")
        inter = self.run_cmd("note", name="30 Friends/Alex Doe")
        self.assertEqual(self.embeds_sent(inter)[0].title, "Couldn't do that")
        self.assertTrue(self.embeds_sent(self.run_cmd("today"))[0].title.startswith("📅"))
        inter = self.run_cmd("save", text="buy a whiteboard for the dorm", title=None)
        self.assertIn("Saved", self.embeds_sent(inter)[0].title)
        saved = [f for f in os.listdir(os.path.join(self.root, "00 Inbox")) if f.startswith("buy a whiteboard")]
        self.assertEqual(len(saved), 1)
        text = open(os.path.join(self.root, "00 Inbox", saved[0]), encoding="utf-8").read()
        self.assertIn("source: discord", text)
        self.assertIn("discord-save", text)

    def test_autocomplete_callback(self):
        param = self.cmds["note"]._params["name"]
        choices = asyncio.run(param.autocomplete(FakeInteraction(), "fall"))
        self.assertTrue(any("Fall 2026" in c.name for c in choices))
        self.assertEqual(asyncio.run(param.autocomplete(FakeInteraction(user_id=99), "fall")), [])

    def test_ask_with_fake_brain(self):
        class FakeBrain:
            def __init__(self):
                self.emit, self.calls = None, []

            def ask(self, text, strong, ask_id):
                self.calls.append((text, strong))
                self.emit({"type": "status", "text": "Searching notes"})
                return {"text": f"Answer about {text}. key {FAKE_KEY}", "model_name": "Haiku 5.5",
                        "cost_usd": 0.0003, "month_usd": 0.05}

        fake = FakeBrain()
        self.bot.brains[7] = fake
        with mock.patch("jarvis_agent.usage.month_to_date", return_value=0.05):
            inter = self.run_cmd("ask", question="what's due", strong=True)
        self.assertEqual(fake.calls, [("what's due", True)])
        [e] = self.embeds_sent(inter)
        self.assertIn("Answer about what's due", e.description)
        self.assertNotIn("x" * 40, e.description)
        self.assertIn("Haiku 5.5", e.footer.text)
        final = [x for x in inter.log if x[0] == "edit"][-1][1]
        self.assertIsNone(final["content"])                   # the "⏳ Searching notes" status was replaced
        with mock.patch("jarvis_agent.usage.month_to_date", return_value=99.0):
            inter = self.run_cmd("ask", question="again")
        self.assertIn("cap", self.embeds_sent(inter)[0].description)
        self.assertEqual(len(fake.calls), 1)                  # over the cap: the brain wasn't called

    def test_new_resets(self):
        self.bot.brains[7] = object()
        inter = self.run_cmd("new")
        self.assertNotIn(7, self.bot.brains)
        self.assertTrue(inter.log[0][2])                      # ephemeral


if __name__ == "__main__":
    unittest.main()
