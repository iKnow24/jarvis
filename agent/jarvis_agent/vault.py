"""Safe access to the Obsidian vault.

Rules (from the vault's AGENTS.md and the Jarvis brief):
- Read anywhere inside the vault except blocked folders. Writes go ONLY to `00 Inbox/`.
- Never overwrite or delete a note.
- Never open Sharan's personal ID/recovery documents folder (the one the vault's hooks block),
  wherever it sits: any path component matching BLOCKED_RE is refused.
- Search skips raw imports and archives unless asked for by folder.
"""
import datetime as dt
import os
import re

INBOX = "00 Inbox"
DAILY_DIR = os.path.join("20 Thoughts", "Daily")
BLOCKED_RE = re.compile(r"important[\s_-]*doc", re.I)   # the personal-documents folder, any spelling
SKIP_DIRS = {".git", ".obsidian", ".trash", ".claude", "node_modules", "__pycache__", ".venv"}
SEARCH_SKIP = ("90 Sources", os.path.join("99 System", "Archive"))  # unless the folder is asked for
HUBS = ["Personal", "Thoughts", "Friends", "School & Research", "Robotics", "Career", "Ventures & Clubs"]
MAX_READ_CHARS = 12_000


class VaultError(Exception):
    pass


def read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def is_blocked(path: str) -> bool:
    return any(BLOCKED_RE.search(part) for part in os.path.realpath(path).split(os.sep))


class Vault:
    def __init__(self, root: str):
        self.root = os.path.realpath(root)
        if not os.path.isdir(self.root):
            raise VaultError(f"Vault not found at {root}")

    # ---------- paths ----------
    def resolve(self, rel: str) -> str:
        rel = (rel or "").strip().strip("/")
        if rel.startswith("[[") and rel.endswith("]]"):
            rel = rel[2:-2].split("|")[0]
        if BLOCKED_RE.search(rel):
            raise VaultError("That folder is off-limits.")
        real = os.path.realpath(os.path.join(self.root, rel))
        if real != self.root and not real.startswith(self.root + os.sep):
            raise VaultError("That path is outside the vault.")
        if is_blocked(real):
            raise VaultError("That folder is off-limits.")
        return real

    def rel(self, real: str) -> str:
        return os.path.relpath(real, self.root)

    def _walk(self, start: str):
        for root, dirs, files in os.walk(start):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not BLOCKED_RE.search(d)
                             and not is_blocked(os.path.join(root, d)))
            for f in sorted(files):
                yield root, f

    # ---------- read ----------
    def find_note(self, name: str) -> str | None:
        """Resolve a bare note name (like an Obsidian [[link]]) to a path."""
        target = name.lower().removesuffix(".md")
        for root, f in self._walk(self.root):
            if f.endswith(".md") and f.lower().removesuffix(".md") == target:
                return os.path.join(root, f)
        return None

    def read_note(self, path: str, offset: int = 0) -> str:
        real = self.resolve(path)
        if not os.path.exists(real) and not path.endswith(".md"):
            real = self.resolve(path + ".md")
        if not os.path.exists(real):
            found = self.find_note(os.path.basename(path.strip("[]").split("|")[0]))
            if not found:
                raise VaultError(f"No note at '{path}'. Try search_notes.")
            real = found
        if os.path.isdir(real):
            return self.list_folder(self.rel(real))
        text = read_text(real)
        offset = max(0, int(offset or 0))
        chunk = text[offset:offset + MAX_READ_CHARS]
        head = f"[{self.rel(real)}]\n"
        if offset + MAX_READ_CHARS < len(text):
            nxt = offset + MAX_READ_CHARS
            return head + chunk + (f"\n\n[Note continues: {len(text) - nxt} more characters. "
                                   f"Call read_note with offset={nxt} for the rest.]")
        return head + chunk

    def list_folder(self, path: str = "") -> str:
        real = self.resolve(path)
        if not os.path.isdir(real):
            raise VaultError(f"'{path}' is not a folder.")
        dirs, notes = [], []
        for e in sorted(os.listdir(real)):
            if e.startswith(".") or e in SKIP_DIRS or BLOCKED_RE.search(e):
                continue
            full = os.path.join(real, e)
            if os.path.isdir(full):
                dirs.append(e + "/")
            elif e.endswith((".md", ".base")):
                notes.append(e)
        rel = self.rel(real) if real != self.root else "(vault root)"
        return f"[{rel}]\nFolders: {', '.join(dirs) or 'none'}\nNotes: {', '.join(notes) or 'none'}"

    # ---------- search ----------
    def search(self, query: str, folder: str = "", limit: int = 15) -> str:
        words = [w.lower() for w in re.findall(r"[\w'&.-]+", query or "") if len(w) > 1]
        if not words:
            raise VaultError("Give some words to search for.")
        start = self.resolve(folder) if folder else self.root
        asked_skip = bool(folder) and (self.rel(start).startswith(SEARCH_SKIP) or "Archive" in self.rel(start))
        hits = []
        for root, f in self._walk(start):
            if not f.endswith(".md"):
                continue
            full = os.path.join(root, f)
            rel = self.rel(full)
            if not asked_skip and (rel.startswith(SEARCH_SKIP) or "/Archive" in "/" + rel):
                continue
            try:
                if os.path.getsize(full) > 2_000_000:
                    continue
                text = read_text(full)
            except OSError:
                continue
            low_name, low = f.lower(), text.lower()
            if not all(w in low_name or w in low for w in words):
                continue
            name_hits = sum(w in low_name for w in words)
            lines = [ln.strip() for ln in text.splitlines()
                     if any(w in ln.lower() for w in words) and ln.strip() and not ln.startswith("---")]
            score = name_hits * 100 + sum(low.count(w) for w in words)
            hits.append((score, rel, lines[:3]))
        if not hits:
            return (f"No notes match '{query}'" + (f" in {folder}." if folder else ".")
                    + " (Search skips 90 Sources and archives unless you pass that folder.)")
        hits.sort(key=lambda h: -h[0])
        out = [f"{len(hits)} note(s) match '{query}'. Top {min(limit, len(hits))}:"]
        for _, rel, lines in hits[:limit]:
            out.append(f"- {rel}")
            out += [f"    {ln[:200]}" for ln in lines]
        return "\n".join(out)

    # ---------- today ----------
    @staticmethod
    def section(text: str, heading: str) -> str:
        """The body of the first '## heading' section (up to the next ## heading)."""
        m = re.search(rf"^##\s+{re.escape(heading)}\s*$", text, re.M)
        if not m:
            return ""
        rest = text[m.end():]
        n = re.search(r"^##\s", rest, re.M)
        return (rest[:n.start()] if n else rest).strip()

    @staticmethod
    def clean_daily(text: str) -> str:
        """Drop frontmatter, empty checkboxes, empty schedule rows, empty fields and empty sections."""
        text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
        keep = []
        for ln in text.splitlines():
            s = ln.strip()
            if re.fullmatch(r"- \[ \]\s*", s):
                continue
            if re.fullmatch(r"\|\s*[\d:]+\s*\|\s*\|", s) or s in ("| Time | Plan |", "|---|---|"):
                continue
            if re.fullmatch(r"- \*\*[^*]+:\*\*\s*", s):          # empty "- **Mood (1-5):**" fields
                continue
            if re.fullmatch(r"\*[^*].*\*", s):                    # italic helper lines
                continue
            if s.startswith("←"):
                continue
            keep.append(ln)
        out = []
        for i, ln in enumerate(keep):                              # drop headings with nothing under them
            m = re.match(r"(#{2,6})\s", ln)
            if m:
                level, has = len(m.group(1)), False
                for nxt in keep[i + 1:]:
                    n = re.match(r"(#{1,6})\s", nxt)
                    if n and len(n.group(1)) <= level:
                        break
                    if nxt.strip() and not n:
                        has = True
                        break
                if not has:
                    continue
            out.append(ln)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()

    def today(self, now: dt.datetime) -> str:
        date = now.date()
        daily_dir = os.path.join(self.root, DAILY_DIR)
        daily = os.path.join(daily_dir, f"{date:%Y-%m-%d}.md")
        parts = []
        if os.path.exists(daily):
            body = self.clean_daily(read_text(daily))
            parts.append(f"TODAY'S DAILY NOTE ({DAILY_DIR}/{date:%Y-%m-%d}.md):\n"
                         f"{body or '(nothing written in it yet)'}")
        else:
            parts.append(f"No daily note for today ({date:%Y-%m-%d}) yet. "
                         "Sharan makes one by saying \"daily run\" in Claude Code.")
            earlier = sorted(f for f in os.listdir(daily_dir)
                             if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", f) and f < f"{date:%Y-%m-%d}.md")
            if earlier:
                last = earlier[-1]
                text = read_text(os.path.join(daily_dir, last))
                todo = self.clean_daily("## ✅ To do\n" + self.section(text, "✅ To do"))
                items = [ln for ln in todo.splitlines() if ln.strip().startswith(("- [ ]", "###"))]
                has_items = any(ln.strip().startswith("- [ ]") for ln in items)
                parts.append(f"Most recent daily note: {DAILY_DIR}/{last}. Its unchecked To-do items:\n"
                             + ("\n".join(items) if has_items else "(none)"))
        home = os.path.join(self.root, "Home.md")
        if os.path.exists(home):
            up = self.section(read_text(home), "Up next")
            parts.append(f"HOME.md › UP NEXT:\n{up or '(empty)'}")
        return "\n\n".join(parts)

    # ---------- write (Inbox only) ----------
    @staticmethod
    def safe_title(title: str) -> str:
        t = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", title or "").strip()
        t = re.sub(r"\s+", " ", t)[:80].strip(" .")
        return t or "Jarvis note"

    def save_inbox_note(self, title: str, body: str, now: dt.datetime, room: str = "",
                        due: str = "", tags: list | None = None, source: str = "jarvis") -> str:
        title = self.safe_title(title)
        inbox = os.path.join(self.root, INBOX)
        os.makedirs(inbox, exist_ok=True)
        dest, n = os.path.join(inbox, f"{title}.md"), 2
        while os.path.exists(dest):                       # never overwrite
            dest, n = os.path.join(inbox, f"{title} {n}.md"), n + 1
        if os.path.dirname(os.path.realpath(dest)) != os.path.realpath(inbox):
            raise VaultError("Refusing to write outside 00 Inbox.")

        tag_list = [source] + [re.sub(r"[^\w-]", "", t) for t in (tags or [])]
        tag_list = [t for t in dict.fromkeys(tag_list) if t]
        fm = ["---", "type: note", "room: Inbox", f"tags: [{', '.join(tag_list)}]",
              f"source: {source}", f"created: {now:%Y-%m-%d}", f"updated: {now:%Y-%m-%d}"]
        extra = []
        if due:
            try:
                d = dt.date.fromisoformat(due.strip())
            except ValueError:
                raise VaultError(f"due must be YYYY-MM-DD, got '{due}'.")
            fm.append(f"due: {d:%Y-%m-%d}")
            extra.append(f"**{d:%a %-m/%-d}:** dated item. TODO: add to the daily note › ✅ To do "
                         "and Home › Up next (Jarvis only writes to the Inbox).")
        fm.append("---")
        hub = room if room in HUBS else ""
        head = [f"# {title}"] + ([f"← [[{hub}]]"] if hub else [])
        footer = [] if hub else ([f"Suggested room: {room}"] if room else ["TODO: where does this go?"])
        text = "\n".join(fm + head) + "\n\n" + (body or "").strip() + "\n"
        if extra or footer:
            text += "\n" + "\n".join(extra + footer) + "\n"
        with open(dest, "x", encoding="utf-8") as f:      # 'x' refuses to clobber a file that just appeared
            f.write(text)
        return self.rel(dest)
