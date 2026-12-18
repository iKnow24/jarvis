"""Reads Sharan's vault into the facts the #today life board shows (read-only, no Claude).

Every reader returns nothing rather than guessing: a section with no data is left off the board.
Sources: Calendar.md (Google Calendar), the term class note's "Grades and what's left" table, the job notes
(`job_status`, `deadline`, `opens`, `next_step`), the research plan table, Meals.md, 00 Inbox.
"""
import datetime as dt
import os
import re
from collections import Counter

from .discord_core import split_frontmatter, to_discord
from .vault import read_text

CALENDAR = os.path.join("20 Thoughts", "Calendar.md")
DAILY_DIR = os.path.join("20 Thoughts", "Daily")
MEALS = os.path.join("10 Personal", "Meals.md")
GYM = os.path.join("10 Personal", "Gym.md")
CLASSES = os.path.join("40 School & Research", "Classes")
RESEARCH = os.path.join("40 School & Research", "Research")
JOBS = os.path.join("60 Career", "Jobs")
INBOX = "00 Inbox"

TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*(AM|PM)?\s*[–-]\s*(\d{1,2}):(\d{2})\s*(AM|PM)", re.I)
DAY_RE = re.compile(r"^### (\w{3}) (\w{3}) (\d{1,2})")
DATE_WORDS = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2})")
ACTIVE_JOBS = ("Watch", "Researching", "Drafting")


def cells_of(line: str) -> list[str]:
    """Table cells, keeping escaped pipes inside wikilinks ([[Note\\|alias]]) in one cell."""
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _clock(h, m, ampm) -> dt.time:
    return dt.time(int(h) % 12 + (12 if (ampm or "").upper() == "PM" else 0), int(m))


def times(item: str, day: dt.date, tz):
    """(start, end) of a timed calendar line ("4:00–6:50 PM · ..."), or (None, None) for all-day items."""
    m = TIME_RE.match(item)
    if not m:
        return None, None
    end_ampm = m.group(6)
    start = dt.datetime.combine(day, _clock(m.group(1), m.group(2), m.group(3) or end_ampm), tz)
    end = dt.datetime.combine(day, _clock(m.group(4), m.group(5), end_ampm), tz)
    return start, end


def tidy(item: str, limit: int = 150) -> str:
    item = re.sub(r"\s*·\s*\[\[[^\]]+\]\]", "", item)            # the trailing note link is vault-only clutter
    text = to_discord(item).replace("all day · ", "")
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _year(month: str, day: str, today: dt.date) -> dt.date | None:
    try:
        d = dt.datetime.strptime(f"{month} {day} {today.year}", "%b %d %Y").date()
    except ValueError:
        return None
    return d.replace(year=today.year + 1) if d < today - dt.timedelta(days=180) else d


# ---------------------------------------------------------------- calendar

def calendar(root: str, now: dt.datetime) -> dict:
    p = os.path.join(root, CALENDAR)
    if not os.path.isfile(p):
        return {}
    text = read_text(p)
    days, cur = [], None
    for line in text.splitlines():
        h = DAY_RE.match(line)
        if h:
            d = _year(h.group(2), h.group(3), now.date())
            cur = (d, []) if d else None
            if cur:
                days.append(cur)
        elif cur and line.startswith("- "):
            cur[1].append(line[2:].strip())
        elif line.startswith("## ") and "New on the calendar" in line:
            cur = None
    left = []
    for d, items in days:
        if d == now.date():
            for it in items:
                start, end = times(it, d, now.tzinfo)
                if end is None or end > now:
                    left.append({"text": tidy(it), "timed": end is not None, "now": bool(start and start <= now)})
    pulled = re.search(r"Pulled ([A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2}, \d{1,2}:\d{2} [AP]M)", text)
    return {"days": days, "left": left, "pulled": pulled.group(1) if pulled else ""}


# ---------------------------------------------------------------- finals + grades

def finals(root: str, now: dt.datetime, days: list) -> dict:
    folder = os.path.join(root, CLASSES)
    if not os.path.isdir(folder):
        return {}
    notes = [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".md")]
    notes = [p for p in notes if "## Grades" in read_text(p)]
    if not notes:
        return {}
    path = max(notes, key=os.path.getmtime)
    text = read_text(path)
    meta, _ = split_frontmatter(text)
    rows = []
    in_table = False
    for line in text[text.index("## Grades"):].splitlines()[1:]:
        if line.startswith("|"):
            in_table = True
            cells = cells_of(line)
            m = re.match(r"\*\*([A-Z]{3} ?\d{4}[A-Z]?)\*\*\s*(.+?)\s*(?:\(|\. See|$)", cells[0])
            score = re.search(r"\d+(?:\.\d+)?", cells[1]) if len(cells) > 1 else None
            if not m or not score:
                continue
            code, name = m.group(1), m.group(2).strip()
            target = re.split(r"\s*·\s*", cells[3])[0].replace("*", "").strip() if len(cells) > 3 else ""
            keys = [code.lower(), code.replace(" ", "").lower(), name[:4].lower()]
            when = None
            for d, items in days:
                for it in items:
                    low = it.lower()
                    if "final" in low and any(k in low for k in keys):
                        start, _ = times(it, d, now.tzinfo)
                        when = start or dt.datetime.combine(d, dt.time(0, 0), now.tzinfo)
                        break
                if when:
                    break
            rows.append({"code": code, "name": name, "score": score.group(0), "target": target, "when": when})
        elif in_table:
            break
    rows.sort(key=lambda r: (r["when"] is None, r["when"] or now))
    return {"classes": rows, "as_of": meta.get("updated", ""), "note": os.path.basename(path)[:-3]}


# ---------------------------------------------------------------- applications

def jobs(root: str, today: dt.date, window: int = 30) -> dict:
    folder = os.path.join(root, JOBS)
    if not os.path.isdir(folder):
        return {}
    counts, upcoming, past_due, drafts = Counter(), [], 0, []
    for f in os.listdir(folder):
        if not f.endswith(".md"):
            continue
        try:
            with open(os.path.join(folder, f), encoding="utf-8", errors="replace") as fh:
                meta, _ = split_frontmatter(fh.read(4000))
            mtime = os.path.getmtime(os.path.join(folder, f))
        except OSError:
            continue
        status = meta.get("job_status")
        if not status:
            continue
        counts[status] += 1
        if status == "Drafting":
            drafts.append((mtime, meta.get("company") or f[:-3].split(" - ")[0]))
        if status not in ACTIVE_JOBS:
            continue
        for key, word in (("deadline", "due"), ("opens", "opens")):
            try:
                d = dt.date.fromisoformat(meta.get(key, "")[:10])
            except ValueError:
                continue
            if d < today:
                past_due += status == "Drafting" and key == "deadline"
            elif d <= today + dt.timedelta(days=window):
                upcoming.append({"date": d, "word": word, "status": status,
                                 "company": meta.get("company") or f[:-3].split(" - ")[0],
                                 "role": meta.get("role", ""), "next": meta.get("next_step", "")})
    upcoming.sort(key=lambda j: j["date"])
    drafts = list(dict.fromkeys(name for _, name in sorted(drafts, reverse=True)))   # newest first, one per company
    return {"counts": dict(counts), "upcoming": upcoming, "past_due_drafts": past_due, "draft_companies": drafts}


# ---------------------------------------------------------------- research plan

def research(root: str, today: dt.date) -> dict:
    """The newest research note with a dated plan table: [(date, goal)] milestones."""
    folder = os.path.join(root, RESEARCH)
    if not os.path.isdir(folder):
        return {}
    best = None
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".md"):
            continue
        text = read_text(os.path.join(folder, f))
        if "## Plan" not in text:
            continue
        steps = []
        for line in text[text.index("## Plan"):].splitlines()[1:]:
            if not line.startswith("|"):
                if steps:
                    break
                continue
            cells = cells_of(line)
            if len(cells) < 2:
                continue
            found = DATE_WORDS.findall(cells[0])
            if not found:
                continue
            d = _year(*found[-1], today)
            goal = re.sub(r"\[\[([^\]|]+)(?:\\?\|([^\]]+))?\]\]", lambda m: m.group(2) or m.group(1), cells[1])
            steps.append((d, goal.split(". ")[0].rstrip(".")))
        if steps:
            title = re.search(r"(?m)^# (.+)$", text)
            cand = {"title": (title.group(1) if title else f[:-3]).split(":")[0].strip(), "steps": steps}
            if best is None or os.path.getmtime(os.path.join(folder, f)) > best[0]:
                best = (os.path.getmtime(os.path.join(folder, f)), cand)
    return best[1] if best else {}


# ---------------------------------------------------------------- health, inbox, to-do

def meals(root: str, today: dt.date, n_days: int = 7) -> list:
    """[(date, calories, meals, protein g)] for the last n days, oldest first (zeros for days with nothing logged)."""
    p = os.path.join(root, MEALS)
    logged = {}
    if os.path.isfile(p):
        rx = r"(?m)^## (\d{4}-\d{2}-\d{2})\s*\n\*\*Total: ([\d,]+) cal(?: · (\d+)g protein)?\*\* · (\d+) meal"
        for d, cal, protein, n in re.findall(rx, read_text(p)):
            logged[dt.date.fromisoformat(d)] = (int(cal.replace(",", "")), int(n), int(protein or 0))
    out = []
    for i in range(n_days - 1, -1, -1):
        d = today - dt.timedelta(days=i)
        out.append((d, *logged.get(d, (0, 0, 0))))
    return out if logged else []


def logged_days(text: str) -> set:
    """Dates with a `## YYYY-MM-DD` heading (a tracker note like Gym.md)."""
    return {dt.date.fromisoformat(d) for d in re.findall(r"(?m)^## (\d{4}-\d{2}-\d{2})\s*$", text)}


def gym_stats(days: set, today: dt.date) -> dict:
    """Streak = days in a row with a workout, ending today (or yesterday: today isn't over yet)."""
    d = today if today in days else today - dt.timedelta(days=1)
    streak = 0
    while d in days:
        streak, d = streak + 1, d - dt.timedelta(days=1)
    week = [(today - dt.timedelta(days=i), (today - dt.timedelta(days=i)) in days) for i in range(6, -1, -1)]
    return {"streak": streak, "week": week, "count7": sum(1 for _, on in week if on), "today": today in days}


def gym(root: str, today: dt.date) -> dict:
    p = os.path.join(root, GYM)
    if not os.path.isfile(p):
        return {}
    text = read_text(p)
    out = gym_stats(logged_days(text), today)
    m = re.search(r"(?m)^## (\d{4}-\d{2}-\d{2})\s*\n((?:- .*\n?|  .*\n?)+)", text)   # newest day, its lines
    if m:
        entries = [l[2:] for l in m.group(2).splitlines() if l.startswith("- ")]
        out["last"] = (dt.date.fromisoformat(m.group(1)), entries[-1] if entries else "")
    return out


def inbox(root: str) -> int:
    p = os.path.join(root, INBOX)
    return sum(1 for f in os.listdir(p) if f.endswith(".md")) if os.path.isdir(p) else 0


def todo(root: str, today: dt.date) -> list | None:
    p = os.path.join(root, DAILY_DIR, f"{today:%Y-%m-%d}.md")
    if not os.path.isfile(p):
        return None
    return [to_discord(l.strip()) for l in read_text(p).splitlines() if re.match(r"\s*[-*] \[ \]", l)]


def collect(root: str, now: dt.datetime) -> dict:
    cal = calendar(root, now)
    return {
        "now": now,
        "calendar": cal,
        "finals": finals(root, now, cal.get("days", [])),
        "jobs": jobs(root, now.date()),
        "research": research(root, now.date()),
        "meals": meals(root, now.date()),
        "gym": gym(root, now.date()),
        "inbox": inbox(root),
        "todo": todo(root, now.date()),
    }
