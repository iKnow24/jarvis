"""What's due: the Webcourses (Canvas) calendar feed, with the vault's Canvas block as a fallback.

The feed is the iCal link from Webcourses › Calendar › Calendar Feed. It carries a private
token, so it lives in the Keychain (service in config: keychain_canvas_feed_service), never
in the vault or the repo. Read-only: one HTTPS GET.
"""
import datetime as dt
import os
import re
import urllib.request
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
CLASS_NOTE_DIR = os.path.join("40 School & Research", "Classes")


# ---------- iCal ----------
def unfold(text: str) -> list[str]:
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def unescape(v: str) -> str:
    return (v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\"))


def parse_dt(params: dict, value: str, tz: ZoneInfo) -> tuple[dt.datetime, bool]:
    """Return (aware datetime, all_day)."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        d = dt.datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(hour=23, minute=59, tzinfo=tz), True
    if value.endswith("Z"):
        return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC), False
    zone = ZoneInfo(params["TZID"]) if "TZID" in params else tz
    return dt.datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=zone), False


def parse_ical(text: str, tz: ZoneInfo) -> list[dict]:
    events, cur = [], None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur is not None and "start" in cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, *rawp = head.split(";")
            params = dict(p.split("=", 1) for p in rawp if "=" in p)
            name = name.upper()
            if name == "DTSTART":
                cur["start"], cur["all_day"] = parse_dt(params, value, tz)
            elif name == "SUMMARY":
                cur["summary"] = unescape(value).strip()
            elif name == "UID":
                cur["uid"] = value.strip()
            elif name == "URL":
                cur["url"] = value.strip()
    for e in events:
        summary = e.get("summary", "(untitled)")
        m = re.search(r"\[([^\[\]]+)\]\s*$", summary)
        e["course"] = m.group(1).split("-")[0].strip() if m else ""
        e["title"] = summary[:m.start()].strip() if m else summary
        e["kind"] = "assignment" if "assignment" in (e.get("uid", "") + e.get("url", "")).lower() else "event"
    return events


def fmt_when(d: dt.datetime, all_day: bool, tz: ZoneInfo) -> str:
    local = d.astimezone(tz)
    return f"{local:%a %b %-d}" + ("" if all_day else f", {local:%-I:%M %p}")


def due_from_feed(url: str, now: dt.datetime, days: int, tz: ZoneInfo) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Jarvis/0.1 (personal calendar reader)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        text = r.read().decode("utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in text:
        raise ValueError("That link didn't return a calendar feed.")
    events = parse_ical(text, tz)
    start = now - dt.timedelta(hours=1)                 # keep things due within the last hour
    end = now + dt.timedelta(days=days)
    window = sorted((e for e in events if start <= e["start"] <= end), key=lambda e: e["start"])
    head = (f"From the Webcourses calendar feed, fetched {now:%a %b %-d, %-I:%M %p}. "
            f"Window: now through {end:%a %b %-d}.")
    if not window:
        return head + "\nNothing due or scheduled in that window."
    lines = []
    for e in window:
        tag = "" if e["kind"] == "assignment" else " (calendar event)"
        course = f" · {e['course']}" if e["course"] else ""
        lines.append(f"- {fmt_when(e['start'], e['all_day'], tz)}{course} · {e['title']}{tag}")
    return head + f"\n{len(window)} item(s):\n" + "\n".join(lines)


# ---------- vault fallback ----------
def term_note(vault_root: str, now: dt.datetime) -> str | None:
    folder = os.path.join(vault_root, CLASS_NOTE_DIR)
    season = "Spring" if now.month <= 5 else ("Summer" if now.month <= 7 else "Fall")
    exact = os.path.join(folder, f"{season} {now.year}.md")
    return exact if os.path.exists(exact) else None


def due_from_vault(vault_root: str, now: dt.datetime, days: int, tz: ZoneInfo) -> str:
    note = term_note(vault_root, now)
    if not note:
        return "No term class note with a Canvas block found."
    with open(note, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"<!-- canvas:start -->(.*?)<!-- canvas:end -->", text, re.S)
    if not m:
        return f"{os.path.basename(note)} has no Canvas block yet."
    block = m.group(1)
    pulled = re.search(r"\*Pulled ([^.*]+)", block)
    pulled_txt = pulled.group(1).strip() if pulled else "an unknown time"
    due = re.search(r"### Due soon\n(.*?)(?:\n### |\Z)", block, re.S)
    items = []
    end = now + dt.timedelta(days=days)
    for ln in (due.group(1).splitlines() if due else []):
        mm = re.match(r"- (\w{3} \w{3} \d{1,2})(?:, (\d{1,2}:\d{2} [AP]M))? · (.+)", ln.strip())
        if not mm:
            continue
        when = dt.datetime.strptime(f"{mm.group(1)} {now.year} {mm.group(2) or '11:59 PM'}", "%a %b %d %Y %I:%M %p")
        when = when.replace(tzinfo=tz)
        if now - dt.timedelta(hours=1) <= when <= end:
            items.append(f"- {mm.group(1)}{', ' + mm.group(2) if mm.group(2) else ''} · {mm.group(3)}")
    head = (f"From the vault (Canvas block in {CLASS_NOTE_DIR}/{os.path.basename(note)}), last pulled "
            f"{pulled_txt}. It may be out of date; anything assigned since then is missing. "
            "The block only lists the 14 days after that pull.")
    if not items:
        return head + f"\nNothing in that block falls between now and {end:%a %b %-d}."
    return head + f"\n{len(items)} item(s):\n" + "\n".join(items)
