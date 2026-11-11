"""Tool definitions (sent to Claude) and their implementations.

The send/call tools only *request* a confirmation card from the app and wait. The Python side has
no way to send a message or place a call; the Swift app does that, and only on Sharan's click.
"""
import datetime as dt
import json

from . import canvas, keychain
from .vault import HUBS, Vault, VaultError

# Order is fixed so the tools block (the start of every prompt) stays byte-identical and caches.
TOOLS = [
    {
        "name": "todays_list",
        "description": "Sharan's plan for today: today's daily note (Top 3, schedule, to-dos, what's due "
                       "within 7 days) plus the dated 'Up next' list on Home.md. Use for 'what's on today', "
                       "'what's on my list', 'what do I have to do'.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "assignments_due",
        "description": "Upcoming Webcourses (UCF Canvas) assignments and calendar events with due dates, live "
                       "from Sharan's calendar feed (falls back to the vault's last Canvas pull, and says so). "
                       "Use for 'what's due', 'assignments', 'homework', 'deadlines this week'.",
        "input_schema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 60,
                                    "description": "How many days ahead to look. 'This week' = 7."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "search_notes",
        "description": "Search the vault's notes by words (all words must appear, in the note's name or text). "
                       "Returns matching note paths with a few matching lines. Skips 90 Sources and archive "
                       "folders unless you pass one as `folder`.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to look for, e.g. 'chem exam'."},
                "folder": {"type": "string", "description": "Optional vault-relative folder to limit the "
                           "search, e.g. '40 School & Research'."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_note",
        "description": "Read one note (or list a folder) by vault-relative path, e.g. "
                       "'40 School & Research/CONTEXT.md', or by note name like 'Fall 2026'. Long notes come "
                       "in chunks; pass `offset` to continue.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"},
                           "offset": {"type": "integer", "minimum": 0}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_folder",
        "description": "List the subfolders and notes in a vault folder ('' = the vault root).",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                         "additionalProperties": False},
    },
    {
        "name": "save_note",
        "description": "Save a new note to the vault's 00 Inbox/ (the only place Jarvis can write), in the "
                       "vault's format. Never overwrites. Use for 'take a note', 'remember', 'save this', and "
                       "for anything Sharan dates or defers (set `due`).",
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short note title (becomes the file name)."},
                "body": {"type": "string", "description": "The note text, in Sharan's own words."},
                "room": {"type": "string", "enum": HUBS,
                         "description": "Optional: the room it belongs in, if obvious."},
                "due": {"type": "string", "description": "Optional date it's due/deferred to, YYYY-MM-DD."},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "body"],
            "additionalProperties": False,
        },
    },
    {
        "name": "draft_text",
        "description": "Draft an iMessage. Shows Sharan a Confirm card with the recipient and the exact text; "
                       "nothing is sent unless Sharan clicks Send. Returns what happened (sent / cancelled / "
                       "failed).",
        "input_schema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "A name as it appears in Sharan's Contacts (e.g. "
                       "'Gokul'), or a phone number / iMessage email."},
                "message": {"type": "string", "description": "The exact text to send."},
            },
            "required": ["to", "message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "draft_call",
        "description": "Set up a phone call. Shows Sharan a Confirm card; on Call, the Mac opens the iPhone "
                       "call prompt and Sharan taps Call there. Nothing dials without Sharan.",
        "input_schema": {
            "type": "object",
            "properties": {"to": {"type": "string", "description": "A Contacts name or a phone number."}},
            "required": ["to"],
            "additionalProperties": False,
        },
    },
]

STATUS = {
    "todays_list": "Reading today's note",
    "assignments_due": "Checking Webcourses",
    "search_notes": "Searching notes",
    "read_note": "Reading a note",
    "list_folder": "Looking in a folder",
    "save_note": "Saving to Inbox",
    "draft_text": "Drafting a text",
    "draft_call": "Setting up a call",
}


class ToolBox:
    def __init__(self, vault: Vault, cfg, confirm):
        """`confirm(kind, payload) -> dict` shows a card in the app and blocks until Sharan decides."""
        self.vault, self.cfg, self.confirm = vault, cfg, confirm

    def now(self) -> dt.datetime:
        return dt.datetime.now(self.cfg.tz)

    def run(self, name: str, args: dict) -> tuple[str, bool]:
        """Returns (result text, is_error)."""
        args = args if isinstance(args, dict) else {}
        try:
            fn = getattr(self, f"t_{name}", None)
            if fn is None:
                return f"Unknown tool '{name}'. Available: {', '.join(t['name'] for t in TOOLS)}.", True
            return fn(**args), False
        except VaultError as e:
            return str(e), True
        except TypeError as e:
            return f"Bad arguments for {name}: {e}", True
        except Exception as e:  # keep the loop alive; Claude sees the error
            return f"{name} failed: {type(e).__name__}: {e}", True

    # ----- tools -----
    def t_todays_list(self):
        return self.vault.today(self.now())

    def t_assignments_due(self, days: int = 7):
        days = max(1, min(int(days or 7), 60))
        now = self.now()
        url = keychain.read(self.cfg.keychain_canvas_feed_service)
        note = ""
        if url:
            try:
                return canvas.due_from_feed(url, now, days, self.cfg.tz)
            except Exception as e:
                note = f"(The Webcourses feed failed: {type(e).__name__}. Using the vault copy instead.)\n"
        else:
            note = ("(No Webcourses calendar feed saved yet, so this is the vault copy. To get live due dates: "
                    "Webcourses › Calendar › Calendar Feed, copy the link, then in Terminal run "
                    f"`{keychain.store_hint(self.cfg.keychain_canvas_feed_service)}` and paste it.)\n")
        return note + canvas.due_from_vault(self.vault.root, now, days, self.cfg.tz)

    def t_search_notes(self, query: str, folder: str = ""):
        return self.vault.search(query, folder)

    def t_read_note(self, path: str, offset: int = 0):
        return self.vault.read_note(path, offset)

    def t_list_folder(self, path: str = ""):
        return self.vault.list_folder(path)

    def t_save_note(self, title: str, body: str, room: str = "", due: str = "", tags=None):
        rel = self.vault.save_inbox_note(title, body, self.now(), room=room, due=due, tags=tags)
        return f"Saved to {rel}." + (" It has a due date, so the next daily run should put it on the "
                                     "to-do list and Home › Up next." if due else "")

    def t_draft_text(self, to: str, message: str):
        to, message = (to or "").strip(), (message or "").strip()
        if not to or not message:
            return "Need both a recipient and a message."
        r = self.confirm("text", {"to": to, "message": message})
        return describe(r, "text")

    def t_draft_call(self, to: str):
        to = (to or "").strip()
        if not to:
            return "Need someone to call."
        r = self.confirm("call", {"to": to})
        return describe(r, "call")


def describe(r: dict, kind: str) -> str:
    status = r.get("status")
    who = r.get("name") or r.get("handle") or "them"
    if kind == "text":
        if status == "sent":
            return f"Sent to {who} ({r.get('handle', '')}) after Sharan clicked Send."
        if status == "cancelled":
            return "Sharan cancelled. Nothing was sent."
        if status == "no_contact":
            return f"No contact matched '{r.get('to', '')}'. Nothing was sent. Ask Sharan for the number or full name."
        if status == "timeout":
            return "Sharan didn't confirm, so nothing was sent."
        return f"Not sent: {r.get('detail') or status}."
    if status == "opened":
        return f"The iPhone call prompt for {who} is open; Sharan taps Call to dial."
    if status == "cancelled":
        return "Sharan cancelled the call."
    if status == "no_contact":
        return f"No contact matched '{r.get('to', '')}'. Ask Sharan for the number or full name."
    if status == "timeout":
        return "Sharan didn't confirm the call."
    return f"Call not started: {r.get('detail') or status}."


def tools_json() -> str:
    return json.dumps(TOOLS, sort_keys=True)
