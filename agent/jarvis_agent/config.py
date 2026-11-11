"""Settings (config.json at the repo root) and model prices."""
import json
import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_PATH = os.environ.get("JARVIS_CONFIG", os.path.join(REPO, "config.json"))
STATE_DIR = os.path.expanduser("~/Library/Application Support/Jarvis")
USAGE_LOG = os.path.join(STATE_DIR, "usage.jsonl")

# USD per million tokens, Claude API first-party rates (checked 2026-11-11).
# cache_write = 5-minute cache write (1.25x input); cache_read as published per model.
# Haiku 5.5 has a second rate card for prompts over 100K tokens.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01,
                         "long": {"threshold": 100_000, "input": 0.50, "output": 2.50,
                                  "cache_write": 0.625, "cache_read": 0.05}},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.20},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
}

# Models that take the server-side refusal fallback (`fallbacks: "default"`).
# Haiku 5.5 has none: sending it there does nothing or 400s.
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

NICE_NAMES = {
    "claude-haiku-5-5": "Haiku 5.5",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-sonnet-5": "Sonnet 5",
    "claude-opus-5-5": "Opus 5.5",
}


@dataclass
class Config:
    vault_path: str
    timezone: str = "America/New_York"
    default_model: str = "claude-haiku-5-5"
    strong_model: str = "claude-sonnet-5-5"
    effort: dict = field(default_factory=dict)
    max_tokens: int = 8000
    max_tool_steps: int = 8
    keychain_api_key_services: list = field(default_factory=lambda: ["jarvis-anthropic-api-key"])
    keychain_canvas_feed_service: str = "jarvis-canvas-feed"
    new_conversation_after_idle_minutes: int = 30

    @property
    def tz(self):
        return ZoneInfo(self.timezone)


def load(path=CONFIG_PATH) -> Config:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    known = Config.__dataclass_fields__.keys()
    return Config(**{k: v for k, v in raw.items() if k in known})


def nice(model: str) -> str:
    return NICE_NAMES.get(model, model)
