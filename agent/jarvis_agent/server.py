"""JSON-lines bridge between the Swift menu-bar app (stdin/stdout) and the brain.

App -> brain (one JSON object per line on stdin):
  {"type": "ask", "id": "a1", "text": "...", "always_strong": false}
  {"type": "confirm_result", "action_id": "x", "status": "sent|cancelled|failed|opened|no_contact",
   "name": "...", "handle": "...", "detail": "..."}
  {"type": "reset"}            start a new conversation
  {"type": "usage"}            ask for the month-to-date cost

Brain -> app (stdout):
  {"type": "ready", "key_ok": bool, "key_service": str|null, "month_usd": float, "models": {...}}
  {"type": "status", "id": "a1", "text": "Reading today's note…"}
  {"type": "confirm", "id": "a1", "action_id": "x", "kind": "text|call", "to": "...", "message": "..."}
  {"type": "reply", "id": "a1", "text": "...", "model_name": "Haiku 5.5", "cost_usd": 0.0004, "month_usd": 0.12, ...}
  {"type": "error", "id": "a1", "text": "..."}
  {"type": "usage", "month_usd": 0.12}

The brain can only *ask* for a confirmation; sending and dialing happen in the app, on a click.
"""
import json
import queue
import sys
import threading
import uuid

from . import config as C
from . import usage
from .brain import Brain

OUT = sys.stdout
sys.stdout = sys.stderr            # stray prints must never corrupt the protocol
_out_lock = threading.Lock()
CONFIRM_TIMEOUT_S = 15 * 60


def send(event: dict):
    with _out_lock:
        OUT.write(json.dumps(event) + "\n")
        OUT.flush()


class Confirmations:
    def __init__(self):
        self.pending: dict[str, tuple[threading.Event, dict]] = {}
        self.current_ask = ""

    def request(self, kind: str, payload: dict) -> dict:
        action_id = uuid.uuid4().hex[:12]
        ev, box = threading.Event(), {}
        self.pending[action_id] = (ev, box)
        send({"type": "confirm", "id": self.current_ask, "action_id": action_id, "kind": kind, **payload})
        if not ev.wait(CONFIRM_TIMEOUT_S):
            self.pending.pop(action_id, None)
            send({"type": "confirm_expired", "action_id": action_id})
            return {"status": "timeout", **payload}
        self.pending.pop(action_id, None)
        return {**payload, **box}

    def resolve(self, msg: dict):
        item = self.pending.get(msg.get("action_id", ""))
        if item:
            ev, box = item
            box.update({k: v for k, v in msg.items() if k not in ("type", "action_id")})
            ev.set()


def main():
    cfg = C.load()
    confirms = Confirmations()
    brain = Brain(cfg, emit=send, confirm=confirms.request)
    warnings = []
    if brain.missing:
        warnings.append("Couldn't read " + ", ".join(brain.missing) + " from the vault. If macOS asked about "
                        "Downloads access, allow it (System Settings › Privacy & Security › Files and Folders › "
                        "Jarvis), then use Restart brain.")
    print(f"jarvis brain ready: vault={brain.vault.root!r} missing={brain.missing} key_ok={brain.key_ok}", file=sys.stderr)
    send({"type": "ready", "key_ok": brain.key_ok, "key_service": brain.key_service, "warnings": warnings,
          "month_usd": round(usage.month_to_date(), 4),
          "models": {"default": C.nice(cfg.default_model), "strong": C.nice(cfg.strong_model),
                     "default_id": cfg.default_model, "strong_id": cfg.strong_model}})

    asks: "queue.Queue[dict]" = queue.Queue()

    def worker():
        while True:
            msg = asks.get()
            if msg.get("type") == "reset":
                brain.reset()
                send({"type": "reset_done"})
                continue
            ask_id = msg.get("id", "")
            confirms.current_ask = ask_id
            try:
                r = brain.ask(msg.get("text", ""), bool(msg.get("always_strong")), ask_id)
            except Exception as e:                   # never let the worker die
                r = {"error": f"{type(e).__name__}: {e}"}
            if "error" in r:
                send({"type": "error", "id": ask_id, "text": r["error"],
                      "month_usd": round(usage.month_to_date(), 4)})
            else:
                send({"type": "reply", "id": ask_id, **r})

    threading.Thread(target=worker, daemon=True).start()

    for line in sys.stdin:                           # main thread: read the app's messages
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        t = msg.get("type")
        if t == "confirm_result":
            confirms.resolve(msg)                    # must not wait behind the ask that's blocked on it
        elif t in ("ask", "reset"):
            asks.put(msg)
        elif t == "usage":
            send({"type": "usage", "month_usd": round(usage.month_to_date(), 4)})


if __name__ == "__main__":
    main()
