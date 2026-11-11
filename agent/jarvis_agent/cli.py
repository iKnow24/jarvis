"""Talk to the brain from Terminal, for testing:  .venv/bin/python -m jarvis_agent.cli "what's due this week"

With no argument it starts a small chat loop. The CLI can't send texts or place calls: every
Confirm card is printed and answered "cancelled".
"""
import sys

from . import config as C
from .brain import Brain


def confirm(kind, payload):
    print(f"\n  [Confirm card: {kind} → {payload.get('to')!r}" +
          (f", text: {payload.get('message')!r}" if kind == "text" else "") + "]  (CLI auto-cancels)")
    return {"status": "cancelled"}


def show(r):
    if "error" in r:
        print("ERROR:", r["error"])
        return
    print(r["text"])
    t = r["tokens"]
    print(f"  — {r['model_name']} ({r['why']}), {r['calls']} call(s), in {t['input']} / cache-write "
          f"{t['cache_write']} / cache-read {t['cache_read']} / out {t['output']} tokens, "
          f"${r['cost_usd']:.5f}; month to date ${r['month_usd']:.4f}")


def main():
    brain = Brain(C.load(), emit=lambda e: print("  ·", e.get("text", "")), confirm=confirm)
    if len(sys.argv) > 1:
        show(brain.ask(" ".join(sys.argv[1:]), ask_id="cli"))
        return
    print("Jarvis CLI. Empty line to quit.")
    while True:
        try:
            q = input("> ").strip()
        except EOFError:
            break
        if not q:
            break
        show(brain.ask(q, ask_id="cli"))


if __name__ == "__main__":
    main()
