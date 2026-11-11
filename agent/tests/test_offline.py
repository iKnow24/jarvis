"""Offline tests: no API calls, no network, a throwaway vault in a temp folder.
Run:  .venv/bin/python -m unittest discover -s tests -v
"""
import datetime as dt
import os
import tempfile
import unittest
from zoneinfo import ZoneInfo

from jarvis_agent import canvas, usage
from jarvis_agent.brain import route
from jarvis_agent.config import Config
from jarvis_agent.vault import Vault, VaultError

TZ = ZoneInfo("America/New_York")
NOW = dt.datetime(2026, 11, 11, 9, 30, tzinfo=TZ)

DAILY = """---
type: daily
date: 2026-11-11
---
# Wednesday, Nov 11
← [[Thoughts]] · [[Planner]]

## 🎯 Top 3
*The three things that make today a win.*
- [ ] Finish NREIP essay
- [ ]
- [ ]

## 📅 Schedule
| Time | Plan |
|---|---|
| 9:00 | |
| 10:00 | Calc lecture |

## ✅ To do
### Must (today)
- [ ]

### Should (if there's time)
- [ ] Email advisor

## 🌙 Night check-in
- **Mood (1-5):**
- **Wins:**
"""

HOME = """# Home
## Up next
- **Nov 17**: Chem Exam 4. [[Fall 2026]]
- NREIP due **Nov 30**

## How this works
stuff
"""

CANVAS_NOTE = """# Fall 2026
<!-- canvas:start -->
## From Canvas
*Pulled Mon Nov 9, 4:34 PM. Say "daily run" to refresh.*

### Due soon
*Next 14 days, from Canvas.*
- Tue Nov 10, 11:59 PM · MAC2311C 00401 · 4.7 Antiderivatives (100 pts)
- Fri Nov 13, 11:59 PM · COP3223C 0004 · Assignment 6 (100 pts)
- Sun Nov 22, 11:59 PM · CHM2045C 0031 · Far Lab (100 pts)

### Missing (Canvas flags these)
- nothing
<!-- canvas:end -->
"""

ICS = "\r\n".join([
    "BEGIN:VCALENDAR", "VERSION:2.0",
    "BEGIN:VEVENT", "DTSTART:20261114T045900Z", "SUMMARY:Assignment 6 [COP3223C-26Fall 0004]",
    "UID:event-assignment-111", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261112", "SUMMARY:Reading quiz\\, ch 11 [CHM2045C-26Fall 0", " 0288]",
    "UID:event-assignment-222", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART:20261201T150000Z", "SUMMARY:Far future [X-1]", "UID:event-assignment-333", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;TZID=America/New_York:20261111T140000", "SUMMARY:Office hours [EGS1006C-26Fall]",
    "UID:event-calendar-event-9", "END:VEVENT",
    "END:VCALENDAR", ""])


def w(path, text):
    with open(path, "w") as f:
        f.write(text)


def make_vault():
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "20 Thoughts", "Daily"))
    os.makedirs(os.path.join(d, "00 Inbox"))
    os.makedirs(os.path.join(d, "40 School & Research", "Classes"))
    os.makedirs(os.path.join(d, "10 Personal", "Important" + " Documents"))
    os.makedirs(os.path.join(d, "90 Sources"))
    w(os.path.join(d, "20 Thoughts", "Daily", "2026-11-11.md"), DAILY)
    w(os.path.join(d, "20 Thoughts", "Daily", "2026-11-10.md"), DAILY.replace("Email advisor", "Old task"))
    w(os.path.join(d, "Home.md"), HOME)
    w(os.path.join(d, "40 School & Research", "Classes", "Fall 2026.md"), CANVAS_NOTE)
    w(os.path.join(d, "10 Personal", "Important" + " Documents", "passport.md"), "SECRET chem")
    w(os.path.join(d, "90 Sources", "raw.md"), "chem raw import")
    w(os.path.join(d, "40 School & Research", "Chem notes.md"), "Chem exam 4 on Nov 17")
    return d


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.root = make_vault()
        self.v = Vault(self.root)

    def test_blocks_personal_documents(self):
        for p in ["10 Personal/Important" + " Documents/passport.md",
                  "10 Personal/important_docs", "../etc/passwd", "/etc/passwd"]:
            with self.assertRaises(VaultError, msg=p):
                self.v.read_note(p)
        self.assertNotIn("Important", self.v.list_folder("10 Personal"))
        self.assertNotIn("SECRET", self.v.search("chem"))

    def test_search_skips_sources_unless_asked(self):
        self.assertIn("Chem notes.md", self.v.search("chem exam"))
        self.assertNotIn("raw.md", self.v.search("chem"))
        self.assertIn("raw.md", self.v.search("chem", folder="90 Sources"))

    def test_read_by_name(self):
        self.assertIn("Chem exam 4", self.v.read_note("Chem notes"))
        self.assertIn("Chem exam 4", self.v.read_note("[[Chem notes]]"))

    def test_today_cleans_note(self):
        out = self.v.today(NOW)
        self.assertIn("Finish NREIP essay", out)
        self.assertIn("Calc lecture", out)
        self.assertIn("Email advisor", out)
        self.assertNotIn("Must (today)", out)      # empty section dropped
        self.assertNotIn("Night check-in", out)    # only empty fields
        self.assertNotIn("| 9:00 | |", out)
        self.assertIn("Chem Exam 4", out)          # Home › Up next
        self.assertNotIn("How this works", out)

    def test_today_missing_note_falls_back(self):
        out = self.v.today(NOW + dt.timedelta(days=1))
        self.assertIn("No daily note for today (2026-11-12)", out)
        self.assertIn("2026-11-11.md", out)
        self.assertIn("Email advisor", out)

    def test_save_note_inbox_only_never_overwrites(self):
        p1 = self.v.save_inbox_note("Idea: ../../Home", "my words", NOW)
        p2 = self.v.save_inbox_note("Idea: ../../Home", "again", NOW, room="Career", due="2026-11-13")
        self.assertTrue(p1.startswith("00 Inbox/") and p2.startswith("00 Inbox/"))
        self.assertNotEqual(p1, p2)
        t2 = open(os.path.join(self.root, p2)).read()
        self.assertIn("source: jarvis", t2)
        self.assertIn("due: 2026-11-13", t2)
        self.assertIn("← [[Career]]", t2)
        self.assertIn("**Fri 11/13:**", t2)
        self.assertEqual(open(os.path.join(self.root, "Home.md")).read(), HOME)
        t1 = open(os.path.join(self.root, p1)).read()
        self.assertIn("TODO: where does this go?", t1)
        with self.assertRaises(VaultError):
            self.v.save_inbox_note("x", "y", NOW, due="Friday")


class CanvasTests(unittest.TestCase):
    def test_parse_ical(self):
        ev = {e["uid"]: e for e in canvas.parse_ical(ICS, TZ)}
        a6 = ev["event-assignment-111"]
        self.assertEqual(a6["course"], "COP3223C")
        self.assertEqual(a6["title"], "Assignment 6")
        self.assertEqual(a6["start"].astimezone(TZ).strftime("%a %b %d %I:%M %p"), "Fri Nov 13 11:59 PM")
        rq = ev["event-assignment-222"]
        self.assertTrue(rq["all_day"])
        self.assertEqual(rq["title"], "Reading quiz, ch 11")   # unfolded + unescaped
        self.assertEqual(rq["course"], "CHM2045C")
        self.assertEqual(ev["event-calendar-event-9"]["kind"], "event")

    def test_feed_window(self):
        import unittest.mock as m

        class R:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return ICS.encode()
        with m.patch("urllib.request.urlopen", return_value=R()):
            out = canvas.due_from_feed("https://example.invalid/feed.ics", NOW, 7, TZ)
        self.assertIn("Fri Nov 13, 11:59 PM · COP3223C · Assignment 6", out)
        self.assertIn("Thu Nov 12 · CHM2045C · Reading quiz, ch 11", out)
        self.assertIn("(calendar event)", out)
        self.assertNotIn("Far future", out)

    def test_vault_fallback(self):
        root = make_vault()
        out = canvas.due_from_vault(root, NOW, 7, TZ)
        self.assertIn("last pulled Mon Nov 9, 4:34 PM", out)
        self.assertIn("Fri Nov 13, 11:59 PM · COP3223C 0004 · Assignment 6", out)
        self.assertNotIn("Antiderivatives", out)    # already past
        self.assertNotIn("Far Lab", out)            # outside 7 days


class CostAndRouting(unittest.TestCase):
    def test_cost(self):
        t = {"input": 50_000, "cache_write": 0, "cache_read": 0, "output": 50_000}
        self.assertAlmostEqual(usage.cost("claude-haiku-5-5", t), 0.03)
        self.assertAlmostEqual(usage.cost("claude-sonnet-5-5", t), 0.60)
        big = {"input": 200_000, "cache_write": 0, "cache_read": 0, "output": 1000}   # Haiku's >100K rate card
        self.assertAlmostEqual(usage.cost("claude-haiku-5-5", big), (200_000 * .50 + 1000 * 2.5) / 1e6)
        cached = {"input": 100, "cache_write": 0, "cache_read": 5000, "output": 50}
        self.assertAlmostEqual(usage.cost("claude-haiku-5-5", cached), (100 * .10 + 5000 * .01 + 50 * .5) / 1e6)

    def test_month_to_date(self):
        f = tempfile.mktemp()
        usage.log({"ts": "2026-11-02T10:00:00-05:00", "cost_usd": 0.5}, f)
        usage.log({"ts": "2026-10-30T10:00:00-05:00", "cost_usd": 9}, f)
        usage.log({"ts": "2026-11-10T10:00:00-05:00", "cost_usd": 0.25}, f)
        self.assertAlmostEqual(usage.month_to_date(NOW, f), 0.75)

    def test_route(self):
        cfg = Config(vault_path="/tmp")
        self.assertEqual(route("what's due this week", cfg)[0], "claude-haiku-5-5")
        self.assertEqual(route("!what's due", cfg)[:2], ("claude-sonnet-5-5", "what's due"))
        self.assertEqual(route("help me decide between BNY and Citi", cfg)[0], "claude-sonnet-5-5")
        self.assertEqual(route("hi", cfg, always_strong=True)[0], "claude-sonnet-5-5")


if __name__ == "__main__":
    unittest.main()
