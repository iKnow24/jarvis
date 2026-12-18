"""The live life board in Discord #today (since 2026-12-04): one message the bot edits every hour.

A picture on top (rendered from HTML by headless Chrome): the headline, countdown tiles, key numbers. Under it,
color-coded cards: still today, finals (score now + what a B needs), waiting on you (filled applications, inbox),
the next two weeks, the research plan, health. Data comes from life.py (read-only, no Claude), so it's free, and
an edit never notifies. A section with no data is left off; nothing is guessed.
"""
import datetime as dt
import html
import os
import shutil
import subprocess
import tempfile

from . import life
from .discord_core import redact

CHANNEL = "today"
TITLE_PREFIX = "📅 Today"          # how the bot finds its own board message again
IMAGE_NAME = "board.png"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H = 1200, 620

PURPLE, RED, AMBER, BLUE, GREEN, TEAL = 0x8B5CF6, 0xEF4444, 0xF59E0B, 0x3B82F6, 0x22C55E, 0x14B8A6


def in_days(when: dt.datetime | dt.date, now: dt.datetime) -> str:
    d = when.date() if isinstance(when, dt.datetime) else when
    n = (d - now.date()).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days" if n > 1 else f"{-n} days ago"


def short_days(when, now) -> str:
    d = when.date() if isinstance(when, dt.datetime) else when
    n = (d - now.date()).days
    return "today" if n == 0 else f"{n}d"


def clock(t: dt.datetime) -> str:
    return f"{t:%a} · {t:%-I:%M %p}" if (t.hour, t.minute) != (0, 0) else f"{t:%a %b %-d}"


def cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


# ---------------------------------------------------------------- the picture

def upcoming_finals(data: dict) -> list:
    now = data["now"]
    return [c for c in (data.get("finals") or {}).get("classes", []) if c["when"] and c["when"] > now]


def headline(data: dict) -> str:
    now, finals = data["now"], upcoming_finals(data)
    if finals:
        n = (finals[0]["when"].date() - now.date()).days
        return "Finals start today" if n == 0 else "Finals start tomorrow" if n == 1 else f"Finals start in {n} days"
    left = (data.get("calendar") or {}).get("left", [])
    return f"{len(left)} thing{'s' * (len(left) != 1)} left today" if left else "Nothing left today"


def stats(data: dict) -> list[tuple[str, str]]:
    out = []
    left = (data.get("calendar") or {}).get("left", [])
    if data.get("calendar"):
        out.append((str(len(left)), "left today"))
    j = data.get("jobs") or {}
    if j:
        out.append((str(j["counts"].get("Drafting", 0)), "apps to submit"))
    g = data.get("gym") or {}
    if g:
        out.append((f"{g['streak']}🔥" if g["streak"] else "0", "day gym streak"))
    elif j:
        out.append((str(j["counts"].get("Submitted", 0)), "submitted"))
    if data.get("meals"):
        out.append((f"{data['meals'][-1][1]:,}", "cal today"))
    return out[:4]


def tiles(data: dict) -> list[dict]:
    now = data["now"]
    out = []
    for c in upcoming_finals(data)[:3]:
        n = (c["when"].date() - now.date()).days
        out.append({"top": c["name"], "sub": clock(c["when"]), "big": short_days(c["when"], now),
                    "foot": "final", "hot": n <= 3})
    if out:
        return out
    for d, items in (data.get("calendar") or {}).get("days", []):
        if d > now.date() and items and len(out) < 3:
            out.append({"top": f"{d:%a %b %-d}", "sub": cut(life.tidy(items[0]), 34), "big": short_days(d, now),
                        "foot": f"{len(items)} on the calendar", "hot": (d - now.date()).days <= 1})
    return out


def hero_html(data: dict) -> str:
    now = data["now"]
    e = html.escape
    tile_html = "".join(
        f'<div class="tile{" hot" if t["hot"] else ""}"><div class="t-top">{e(t["top"])}</div>'
        f'<div class="t-sub">{e(t["sub"])}</div><div class="t-big">{e(t["big"])}</div>'
        f'<div class="t-foot">{e(t["foot"])}</div></div>' for t in tiles(data))
    stat_html = "".join(f'<div class="stat"><div class="s-num">{e(n)}</div><div class="s-lab">{e(l)}</div></div>'
                        for n, l in stats(data))
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:{W}px;height:{H}px;background:#0d0c14;overflow:hidden}}
body{{font-family:-apple-system,"SF Pro Display","Helvetica Neue",Arial,sans-serif;color:#f4f4f5;padding:44px 52px;
  background:radial-gradient(ellipse 70% 90% at 0% 0%,#2a1f5c 0%,#0d0c14 60%)}}
.top{{display:flex;justify-content:space-between;align-items:baseline;font-size:28px;letter-spacing:.12em;
  text-transform:uppercase;color:#a5a3c2;font-weight:600}}
.top .time{{letter-spacing:.04em;text-transform:none;font-weight:500;color:#8b89a6}}
h1{{font-size:68px;font-weight:800;letter-spacing:-.02em;margin:14px 0 30px}}
.tiles{{display:flex;gap:22px}}
.tile{{flex:1;background:#17152a;border:1px solid #2b2850;border-radius:22px;padding:22px 26px;min-width:0}}
.tile.hot{{border-color:#7f2a3a;background:linear-gradient(160deg,#2a1420,#17152a 70%)}}
.t-top{{font-size:34px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.t-sub{{font-size:31px;color:#a5a3c2;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.t-big{{font-size:80px;font-weight:800;line-height:1;margin:10px 0 6px;color:#c4b5fd}}
.tile.hot .t-big{{color:#fb7185}}
.t-foot{{font-size:30px;color:#a5a3c2}}
.stats{{display:flex;gap:22px;margin-top:26px}}
.stat{{flex:1;padding:4px 4px 0 18px;border-left:4px solid #8b5cf6}}
.s-num{{font-size:52px;font-weight:800;line-height:1.05}}
.s-lab{{font-size:29px;color:#a5a3c2;margin-top:2px}}
</style></head><body>
<div class="top"><span>{e(f"{now:%A} · {now:%b} {now.day}")}</span><span class="time">updated {e(f"{now:%-I:%M %p}")}</span></div>
<h1>{e(headline(data))}</h1>
<div class="tiles">{tile_html}</div>
<div class="stats">{stat_html}</div>
</body></html>"""


def render_png(page: str, chrome: str = CHROME, timeout: int = 40) -> bytes | None:
    """HTML → PNG with headless Chrome (a throwaway profile). None if Chrome isn't there or fails."""
    if not os.path.exists(chrome):
        return None
    tmp = tempfile.mkdtemp(prefix="jarvis-board-")
    try:
        src, out = os.path.join(tmp, "board.html"), os.path.join(tmp, IMAGE_NAME)
        with open(src, "w", encoding="utf-8") as f:
            f.write(page)
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                        "--no-default-browser-check", f"--user-data-dir={os.path.join(tmp, 'profile')}",
                        "--force-device-scale-factor=2", f"--window-size={W},{H}", f"--screenshot={out}",
                        "file://" + src], capture_output=True, timeout=timeout, check=False)
        if os.path.exists(out) and os.path.getsize(out) > 1000:
            with open(out, "rb") as f:
                return f.read()
        return None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- the cards

def card(title: str, lines: list[str], color: int, footer: str = "") -> dict:
    e = {"title": title, "description": cut(redact("\n".join(lines)), 1500), "color": color}
    if footer:
        e["footer"] = {"text": footer}
    return e


def cards(data: dict, checked: dt.datetime | None = None, with_image: bool = True) -> list[dict]:
    now = data["now"]
    cal = data.get("calendar") or {}
    hero = {"title": f"{TITLE_PREFIX} · {now:%A, %b} {now.day}", "color": PURPLE,
            "footer": {"text": f"Updated {now:%-I:%M %p} · refreshes every hour"
                               + (f" · calendar checked {checked:%-I:%M %p}" if checked and checked.date() == now.date()
                                  else f" · calendar pulled {cal['pulled']}" if cal.get("pulled") else "")}}
    if with_image:
        hero["image"] = {"url": f"attachment://{IMAGE_NAME}"}
    else:
        hero["description"] = f"**{headline(data)}**"
    out = [hero]

    if cal:
        left = [("🔴 " if x["now"] else "🕒 " if x["timed"] else "• ") + x["text"] for x in cal.get("left", [])]
        out.append(card("⏰ Still today", left or ["Nothing left on the calendar. ✨"], PURPLE))

    finals = upcoming_finals(data)
    if finals:
        out.append(card("📚 Finals", [f"**{c['name']}** · {clock(c['when'])} · **{in_days(c['when'], now)}**"
                                      for c in finals], RED))

    j = data.get("jobs") or {}
    waiting = []
    if j.get("counts", {}).get("Drafting"):
        names = j.get("draft_companies", [])
        waiting.append(f"**{j['counts']['Drafting']} applications** filled and waiting for your Submit"
                       + (f": {', '.join(cut(x, 24) for x in names[:6])}{'…' if len(names) > 6 else ''}" if names else ""))
    if j.get("past_due_drafts"):
        n = j["past_due_drafts"]
        waiting.append(f"**{n}** draft{'s' * (n != 1)} past {'their' if n != 1 else 'its'} deadline: submit, or mark "
                       "it Skipped in its job note")
    if data.get("inbox"):
        n = data["inbox"]
        waiting.append(f"**{n}** note{'s' * (n != 1)} in 00 Inbox (your next daily run files {'them' if n != 1 else 'it'})")
    for u in j.get("upcoming", [])[:4]:
        waiting.append(f"`{u['date']:%a %-m/%-d}` {u['company']} {u['word']} · {cut(u['next'], 70)}")
    if waiting:
        out.append(card("📨 Waiting on you", waiting, AMBER))

    ahead = []
    for d, items in cal.get("days", []):
        if now.date() < d <= now.date() + dt.timedelta(days=14):
            for it in items:
                ahead.append(f"`{d:%a %-m/%-d}` {cut(life.tidy(it), 90)}")
    if ahead:
        out.append(card("🗓 Next 2 weeks", ahead[:12] + ([f"…and {len(ahead) - 12} more"] if len(ahead) > 12 else []),
                        BLUE))

    r = data.get("research") or {}
    if r.get("steps"):
        lines, shown_next = [], False
        for d, goal in r["steps"]:
            if d < now.date():
                continue
            mark = "▶" if not shown_next else "○"
            shown_next = True
            lines.append(f"{mark} `{d:%a %-m/%-d}` {cut(goal, 80)} · {in_days(d, now)}")
            if len(lines) == 4:
                break
        if lines:
            out.append(card(f"🔬 {r['title']}", lines, GREEN))

    g, m, lines = data.get("gym") or {}, data.get("meals") or [], []
    if not g and not m:
        return out[:10] if not data.get("todo") else _with_todo(out, data)
    if g:
        head = (f"🔥 **{g['streak']}-day streak**" if g["streak"] else "No streak yet") + \
               f" · {g['count7']} workout{'s' * (g['count7'] != 1)} in the last 7 days"
        if not g["today"] and g["streak"]:
            head += " · log today to keep it"
        lines += [head, "`" + " ".join(f"{d:%a}"[:2] for d, _ in g["week"]) + "`",
                  "`" + " ".join("██" if on else "··" for _, on in g["week"]) + "`"]
        if g.get("last"):
            d, what = g["last"]
            lines.append(f"Last: {d:%a} · {cut(what, 90)}")
    else:
        lines.append("💪 Post a workout in #gym to start a streak.")
    if m:
        today_cal, today_n, today_p = m[-1][1], m[-1][2], m[-1][3]
        lines.append("")
        lines.append(f"🍽️ **{today_cal:,} cal**" + (f" · **{today_p}g protein**" if today_p else "")
                     + f" today · {today_n} meal{'s' * (today_n != 1)}" if today_n
                     else "🍽️ Nothing logged today yet. Post in #meals.")
        logged = [x for x in m if x[2]]
        if len(logged) >= 2:
            lines.append(f"7-day average on logged days: **{sum(x[1] for x in logged) // len(logged):,} cal**"
                         + (f" · {sum(x[3] for x in logged) // len(logged)}g protein" if any(x[3] for x in logged) else ""))
    out.append(card("💪 Gym & food", lines, TEAL))

    return _with_todo(out, data)


def _with_todo(out: list, data: dict) -> list:
    if data.get("todo"):
        out.insert(2, card("✅ To-do (today's note)", data["todo"][:10], PURPLE))
    return out[:10]
