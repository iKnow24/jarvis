"""Token + cost log: one JSON line per API call in ~/Library/Application Support/Jarvis/usage.jsonl."""
import datetime as dt
import json
import os

from .config import PRICES, STATE_DIR, USAGE_LOG


def _get(u, name):
    v = getattr(u, name, None) if not isinstance(u, dict) else u.get(name)
    return int(v or 0)


def tokens(usage) -> dict:
    return {
        "input": _get(usage, "input_tokens"),
        "cache_write": _get(usage, "cache_creation_input_tokens"),
        "cache_read": _get(usage, "cache_read_input_tokens"),
        "output": _get(usage, "output_tokens"),
    }


def cost(model: str, t: dict) -> float:
    p = PRICES.get(model)
    if p is None:                       # unknown model: price it like Sonnet 5.5 rather than show $0
        p = PRICES["claude-sonnet-5-5"]
    prompt = t["input"] + t["cache_write"] + t["cache_read"]
    long = p.get("long")
    if long and prompt > long["threshold"]:
        p = long
    return (t["input"] * p["input"] + t["cache_write"] * p["cache_write"]
            + t["cache_read"] * p["cache_read"] + t["output"] * p["output"]) / 1_000_000


def log(entry: dict, path: str = USAGE_LOG) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")


def month_to_date(now: dt.datetime | None = None, path: str = USAGE_LOG) -> float:
    now = now or dt.datetime.now().astimezone()
    prefix = f"{now:%Y-%m}"
    total = 0.0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if str(e.get("ts", "")).startswith(prefix):
                    total += float(e.get("cost_usd", 0))
    except FileNotFoundError:
        pass
    return total


os.makedirs(STATE_DIR, exist_ok=True)
