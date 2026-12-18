"""Plain chat with ChatGPT (OpenAI) and Grok (xAI) for the Discord bot's /gpt and /grok.

Privacy: only the question you type is sent. No vault notes, files or history go to these services.
Keys live in the macOS Keychain and are never logged:
  OpenAI: Keychain `brain-openai`   (security add-generic-password -U -a "$USER" -s brain-openai -w)
  xAI:    Keychain `brain-xai`      (security add-generic-password -U -a "$USER" -s brain-xai -w)
Model: config.json › discord › openai_model / xai_model if set; otherwise the newest-looking chat model the
key can see (picked once from /v1/models and cached).
"""
import json
import urllib.error
import urllib.request

from . import keychain

PROVIDERS = {
    "gpt": {"name": "ChatGPT", "service": "brain-openai", "base": "https://api.openai.com/v1",
            "setting": "openai_model", "prefix": "gpt-"},
    "grok": {"name": "Grok", "service": "brain-xai", "base": "https://api.x.ai/v1",
             "setting": "xai_model", "prefix": "grok"},
}
_picked: dict = {}


def _request(url: str, key: str, body: dict | None = None, timeout: int = 90) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _pick_model(p: dict, key: str, settings: dict) -> str:
    if settings.get(p["setting"]):
        return settings[p["setting"]]
    if p["name"] in _picked:
        return _picked[p["name"]]
    ids = sorted(m.get("id", "") for m in _request(p["base"] + "/models", key).get("data", []))
    chat = [i for i in ids if i.startswith(p["prefix"]) and not any(
        w in i for w in ("audio", "realtime", "image", "embed", "tts", "transcribe", "search", "vision"))]
    if not chat:
        raise RuntimeError(f"No {p['name']} chat model visible to this key; set discord.{p['setting']} in config.json")
    # Prefer a cheap "mini" model, newest name first (names sort roughly by version).
    minis = [i for i in chat if "mini" in i]
    model = (minis or chat)[-1]
    _picked[p["name"]] = model
    return model


def ask(which: str, question: str, settings: dict) -> dict:
    """Return {"text", "model"} or {"error"}. Runs in a thread (blocking HTTP)."""
    p = PROVIDERS[which]
    key = keychain.read(p["service"])
    if not key:
        return {"error": f"No {p['name']} API key yet. On the Mac, run in Terminal: "
                         f"{keychain.store_hint(p['service'])}  (it asks for the key)."}
    try:
        model = _pick_model(p, key, settings)
        out = _request(p["base"] + "/chat/completions", key, {
            "model": model,
            "messages": [{"role": "system", "content": "You are a concise, helpful assistant. Answer in under 300 words unless asked for more."},
                         {"role": "user", "content": question}],
        })
        text = (out.get("choices") or [{}])[0].get("message", {}).get("content") or "(empty answer)"
        return {"text": text, "model": model}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return {"error": f"{p['name']} rejected the key in Keychain `{p['service']}`. Store a fresh one."}
        if e.code == 429:
            return {"error": f"{p['name']} says you're out of credits or rate-limited. Check billing on its dashboard."}
        return {"error": f"{p['name']} returned HTTP {e.code}."}
    except Exception as e:  # network, bad JSON, no model
        return {"error": f"{p['name']} failed: {type(e).__name__}: {str(e)[:200]}"}


def chunks(text: str, size: int = 1900):
    """Split for Discord's 2,000-character message limit, preferring line breaks."""
    out, buf = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            out.append(buf + line[: size - len(buf)]); line = line[size - len(buf):]; buf = ""
        if len(buf) + len(line) > size:
            out.append(buf); buf = ""
        buf += line
    if buf:
        out.append(buf)
    return out or ["(empty answer)"]
