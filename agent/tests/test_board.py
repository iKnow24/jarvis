"""Offline tests for the #today life board (life.py readers + board.py cards/picture): a throwaway vault, no Discord.
Run:  .venv/bin/python -m unittest discover -s tests -v
"""
import datetime as dt
import os
import tempfile
import time
import unittest
from zoneinfo import ZoneInfo

from jarvis_agent import board as B
from jarvis_agent import life as L

TZ = ZoneInfo("America/New_York")
NOW = dt.datetime(2026, 12, 4, 16, 30, tzinfo=TZ)

CALENDAR = """---
type: tracker
---
# Calendar
*Made automatically. Pulled Fri Dec 4, 10:12 AM. 🔁 = repeats.*

## Next 7 days
### Fri Dec 4 (today)
- all day · Argus: Keel application due (midnight ET) · [[Argus - Keel Application]]
- 7:30–9:15 AM · MAC 2311C CALC 🔁
- 4:00–6:50 PM · Study group · [[Fall 2026]]
### Sun Dec 6
- all day · PennApps priority closes · [[PennApps XXVII]]
### Mon Dec 7
- 4:00–6:50 PM · Calc I final (MAC 2311C) · [[Fall 2026]]
### Tue Dec 8
- 1:00–2:00 PM · 1PM Chem Final · [[Fall 2026]]

## New on the calendar
- **Fri Dec 4, all day**: should not be listed twice
"""
CLASSES = """---
type: note
updated: 2026-11-12
---
# Fall 2026 classes
## Grades and what's left
| Course | Now | What's left | Grade targets | AI allowed? |
|---|---|---|---|---|
| **CHM 2045C** Chemistry I (4 cr). See [[CHM 2045C\\|Chem]] | 78.1 | final | B (80): **~72** · C (70): ~47 | **No** |
| **MAC 2311C** Calculus I (4 cr) | 78.3 | final | B (80): **~76** · B+ (87): ~92 | No |
| **EGS 1006C** Intro to the Eng. Profession (**1 cr**) | ~97 | robot | On track for an A | Yes |
| ASC 2560Q Unmanned Aircraft Systems | not in Canvas | TODO | | |

## Notes
"""
RESEARCH = """# Mars VLM project: "How small can a rover's eyes get?"
## Plan
| When | Goal | Done when |
|---|---|---|
| **Wed Dec 2** | Read 2 papers. Set up. | done |
| **Wed Dec 9** | Kickoff. Send the [[Sy Nguyen]] email. | sent |
| **By Wed Jan 20** | One result in the [[CMU RISS\\|RISS]] statement | Done |
"""


def job(status, company, deadline="", opens="", next_step="Finish and submit"):
    lines = ["---", "type: job", f'job_status: "{status}"', f'company: "{company}"', f'next_step: "{next_step}"']
    lines += [f"deadline: {deadline}"] if deadline else []
    lines += [f"opens: {opens}"] if opens else []
    return "\n".join(lines + ["---", f"# {company}"]) + "\n"


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def full_vault(self):
        self.put(L.CALENDAR, CALENDAR)
        self.put(os.path.join(L.CLASSES, "Fall 2026.md"), CLASSES)
        self.put(os.path.join(L.RESEARCH, "2026-11-17 Own research project.md"), RESEARCH)
        self.put(L.MEALS, "# Meals\n\n## 2026-12-04\n**Total: 2,550 cal** · 2 meals\n- x\n\n"
                          "## 2026-12-02\n**Total: 1,900 cal** · 3 meals\n- y\n")
        self.put(os.path.join(L.INBOX, "a.md"), "x")
        old = self.put(os.path.join(L.JOBS, "Old Co - Intern.md"), job("Drafting", "Old Co", deadline="2026-11-15"))
        os.utime(old, (time.time() - 999, time.time() - 999))
        self.put(os.path.join(L.JOBS, "New Co - Intern.md"), job("Drafting", "New Co"))
        self.put(os.path.join(L.JOBS, "Bank - Leaders.md"), job("Watch", "Bank", opens="2026-12-14", next_step="Apply Dec 14"))
        self.put(os.path.join(L.JOBS, "Far - Later.md"), job("Watch", "Far", opens="2027-03-01"))
        self.put(os.path.join(L.JOBS, "Done - Intern.md"), job("Submitted", "Done"))
        self.put(os.path.join(L.JOBS, "Nope - Intern.md"), job("Skipped", "Nope", deadline="2026-12-10"))

    # ----- readers -----
    def test_calendar_left_today(self):
        self.put(L.CALENDAR, CALENDAR)
        cal = L.calendar(self.root, NOW)
        texts = [x["text"] for x in cal["left"]]
        self.assertEqual(texts, ["Argus: Keel application due (midnight ET)", "4:00–6:50 PM · Study group"])
        self.assertTrue(cal["left"][1]["now"])                       # 4:30 is inside 4:00–6:50
        self.assertFalse(any("twice" in it for _, items in cal["days"] for it in items))
        self.assertEqual(cal["pulled"], "Fri Dec 4, 10:12 AM")

    def test_finals_from_grades_table_and_calendar(self):
        self.full_vault()
        f = L.finals(self.root, NOW, L.calendar(self.root, NOW)["days"])
        names = [c["name"] for c in f["classes"]]
        self.assertEqual(names, ["Calculus I", "Chemistry I", "Intro to the Eng. Profession"])   # by final date
        calc = f["classes"][0]
        self.assertEqual((calc["score"], calc["target"]), ("78.3", "B (80): ~76"))
        self.assertEqual(calc["when"], dt.datetime(2026, 12, 7, 16, 0, tzinfo=TZ))
        self.assertEqual(f["classes"][1]["when"], dt.datetime(2026, 12, 8, 13, 0, tzinfo=TZ))   # "Chem Final"
        self.assertIsNone(f["classes"][2]["when"])
        self.assertEqual(f["as_of"], "2026-11-12")

    def test_jobs_pipeline(self):
        self.full_vault()
        j = L.jobs(self.root, NOW.date())
        self.assertEqual(j["counts"], {"Drafting": 2, "Watch": 2, "Submitted": 1, "Skipped": 1})
        self.assertEqual([u["company"] for u in j["upcoming"]], ["Bank"])     # in 30 days, active only
        self.assertEqual(j["past_due_drafts"], 1)
        self.assertEqual(j["draft_companies"], ["New Co", "Old Co"])           # newest first

    def test_research_steps_keep_escaped_links(self):
        self.full_vault()
        r = L.research(self.root, NOW.date())
        self.assertEqual(r["title"], "Mars VLM project")
        self.assertEqual(r["steps"][1], (dt.date(2026, 12, 9), "Kickoff"))
        self.assertEqual(r["steps"][2], (dt.date(2027, 1, 20), "One result in the RISS statement"))

    def test_meals_week(self):
        self.full_vault()
        m = L.meals(self.root, NOW.date())
        self.assertEqual(len(m), 7)
        self.assertEqual(m[-1], (dt.date(2026, 12, 4), 2550, 2, 0))
        self.assertEqual(m[-3], (dt.date(2026, 12, 2), 1900, 3, 0))
        self.assertEqual(L.meals(tempfile.mkdtemp(), NOW.date()), [])

    # ----- the board -----
    def test_cards_full(self):
        self.full_vault()
        data = L.collect(self.root, NOW)
        cs = B.cards(data, checked=NOW.replace(minute=0))
        titles = [c["title"] for c in cs]
        self.assertEqual(titles, ["📅 Today · Friday, Dec 4", "⏰ Still today", "📚 Finals",
                                  "📨 Waiting on you", "🗓 Next 2 weeks", "🔬 Mars VLM project", "💪 Gym & food"])
        self.assertEqual(cs[0]["image"]["url"], "attachment://board.png")
        self.assertIn("calendar checked 4:00 PM", cs[0]["footer"]["text"])
        body = "\n".join(c.get("description", "") for c in cs)
        self.assertIn("**Calculus I** · Mon · 4:00 PM · **in 3 days**", body)
        self.assertNotIn("78.3", body)                                  # no grades on the board
        self.assertIn("**2 applications** filled and waiting for your Submit: New Co, Old Co", body)
        self.assertIn("**1** draft past its deadline", body)
        self.assertIn("**1** note in 00 Inbox", body)
        self.assertIn("`Mon 12/14` Bank opens · Apply Dec 14", body)
        self.assertIn("`Sun 12/6` PennApps priority closes", body)
        self.assertNotIn("[[", body)
        self.assertIn("▶ `Wed 12/9` Kickoff · in 5 days", body)
        self.assertNotIn("Read 2 papers", body)                          # Dec 2 is past
        self.assertIn("7-day average on logged days: **2,225 cal**", body)
        self.assertEqual(B.headline(data), "Finals start in 3 days")
        self.assertEqual([t["big"] for t in B.tiles(data)], ["3d", "4d"])

    def test_empty_vault_shows_only_what_exists(self):
        data = L.collect(self.root, NOW)
        cs = B.cards(data, with_image=False)
        self.assertEqual(len(cs), 1)                                    # no placeholders for missing data
        self.assertEqual(cs[0]["description"], "**Nothing left today**")
        self.assertNotIn("image", cs[0])

    def test_daily_note_todo_and_html_escaping(self):
        self.full_vault()
        self.put(os.path.join(L.DAILY_DIR, "2026-12-04.md"), "# Fri\n- [ ] Calc practice <exam>\n- [x] Laundry\n")
        data = L.collect(self.root, NOW)
        cs = B.cards(data)
        self.assertEqual(cs[2]["title"], "✅ To-do (today's note)")
        self.assertIn("☐ Calc practice <exam>", cs[2]["description"])
        self.put(os.path.join(L.CLASSES, "Fall 2026.md"), CLASSES.replace("Calculus I", "Calc <b>I</b>"))
        page = B.hero_html(L.collect(self.root, NOW))
        self.assertIn("Calc &lt;b&gt;I&lt;/b&gt;", page)
        self.assertNotIn("<b>I</b>", page)


    def test_gym_streak_and_card(self):
        self.full_vault()
        self.put(L.GYM, "# Gym\n\n## 2026-12-03\n- 6:10 PM: chest + tris 45 min\n\n## 2026-12-02\n- 7:00 AM: run 3 mi\n"
                        "\n## 2026-11-29\n- legs\n")
        g = L.gym(self.root, NOW.date())
        self.assertEqual((g["streak"], g["count7"], g["today"]), (2, 3, False))     # Dec 2-3; today not over yet
        self.assertEqual(g["last"], (dt.date(2026, 12, 3), "6:10 PM: chest + tris 45 min"))
        self.assertEqual(L.gym_stats({dt.date(2026, 12, 1)}, NOW.date())["streak"], 0)   # broken streak
        data = L.collect(self.root, NOW)
        body = B.cards(data)[-1]["description"]
        self.assertIn("🔥 **2-day streak** · 3 workouts in the last 7 days · log today to keep it", body)
        self.assertIn("`Sa Su Mo Tu We Th Fr`", body)
        self.assertIn("`·· ██ ·· ·· ██ ██ ··`", body)            # Sun 11/29, Wed 12/2, Thu 12/3
        self.assertIn("Last: Thu · 6:10 PM: chest + tris 45 min", body)
        self.assertIn(("2🔥", "day gym streak"), B.stats(data))


if __name__ == "__main__":
    unittest.main()
