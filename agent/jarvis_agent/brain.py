"""The agent loop: route to a model, call Claude with the vault tools, log tokens and cost.

A hand-written tool loop rather than the SDK's beta tool runner. Jarvis keeps one running
conversation across asks, and must mirror every assistant turn + tool result into that history
exactly once. The draft_text/draft_call tools block on Sharan's click and must never run twice,
which the runner's history helpers would risk. Same /v1/messages calls, same tools.

History is append-only (thinking blocks are passed back unchanged). The only edit is dropping a
failed turn's tail, which restores the exact history the API last accepted.
"""
import datetime as dt
import time

import anthropic

from . import config as C
from . import keychain, prompt, usage
from .tools import STATUS, TOOLS, ToolBox
from .vault import Vault

# Words that send an ask to the stronger model. "!" at the start always does.
STRONG_HINTS = ("think through", "help me decide", "help me think", "pros and cons", "compare",
                "analyze", "analyse", "strategy", "brainstorm", "plan my week", "plan out",
                "explain why", "review my week", "what should i prioritize", "prioritise", "prioritize")
LONG_ASK_CHARS = 400


def route(text: str, cfg: C.Config, always_strong: bool = False) -> tuple[str, str, str]:
    """Return (model, cleaned text, reason)."""
    t = (text or "").strip()
    if t.startswith("!"):
        return cfg.strong_model, t.lstrip("!").strip(), "you started with !"
    if always_strong:
        return cfg.strong_model, t, "always-strong is on"
    low = t.lower()
    for h in STRONG_HINTS:
        if h in low:
            return cfg.strong_model, t, f"router: \"{h}\""
    if len(t) > LONG_ASK_CHARS:
        return cfg.strong_model, t, "router: long ask"
    return cfg.default_model, t, "default"


def friendly(e: Exception) -> str:
    if isinstance(e, anthropic.AuthenticationError):
        return ("The Claude API rejected the key in Keychain. Make a new key in the Claude Console "
                "and save it again (see the README).")
    if isinstance(e, anthropic.PermissionDeniedError):
        return "This API key isn't allowed to use that model."
    if isinstance(e, anthropic.RateLimitError):
        return "The Claude API is rate-limiting right now. Try again in a minute."
    if isinstance(e, anthropic.APIConnectionError):
        return "Can't reach the Claude API. Are you online?"
    if isinstance(e, anthropic.APIStatusError):
        msg = getattr(e, "message", "") or ""
        if "credit balance" in msg.lower():
            return "Your Claude API credit balance is too low. Add credits in the Claude Console › Billing."
        return f"Claude API error {e.status_code}: {msg[:300]}"
    return f"{type(e).__name__}: {str(e)[:300]}"


class Brain:
    def __init__(self, cfg: C.Config, emit=None, confirm=None):
        self.cfg = cfg
        self.vault = Vault(cfg.vault_path)
        self.system_text, self.missing = prompt.build(self.vault.root)
        self.emit = emit or (lambda event: None)
        self.box = ToolBox(self.vault, cfg, confirm or (lambda kind, payload: {"status": "cancelled"}))
        self.tools = TOOLS                            # the Discord bot passes a smaller list (no texts/calls)
        self.key_service, key = keychain.first(cfg.keychain_api_key_services)
        self.client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=90.0) if key else None
        self.messages: list = []
        self.last_used = 0.0

    @property
    def key_ok(self) -> bool:
        return self.client is not None

    def reset(self):
        self.messages = []

    # ----- one API call -----
    def _call(self, model: str):
        kwargs = dict(
            model=model,
            max_tokens=self.cfg.max_tokens,
            system=[{"type": "text", "text": self.system_text, "cache_control": {"type": "ephemeral"}}],
            tools=self.tools,
            messages=self.messages,
            cache_control={"type": "ephemeral"},      # auto-caches the growing conversation tail
        )
        effort = self.cfg.effort.get(model)
        if effort:
            kwargs["output_config"] = {"effort": effort}
        if model in C.FALLBACK_MODELS:                # refusal fallback (not available on Haiku 5.5)
            kwargs["betas"] = [C.FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return self.client.beta.messages.create(**kwargs)

    # ----- one ask -----
    def ask(self, text: str, always_strong: bool = False, ask_id: str = "") -> dict:
        if not self.client:
            hint = keychain.store_hint(self.cfg.keychain_api_key_services[0])
            return {"error": f"No Claude API key in Keychain yet. In Terminal run: {hint}  (it asks for the key)."}
        idle_limit = self.cfg.new_conversation_after_idle_minutes * 60
        if self.messages and time.time() - self.last_used > idle_limit:
            self.reset()
        model, text, why = route(text, self.cfg, always_strong)
        if not text:
            return {"error": "Say something after the !"}
        try:
            return self._ask(text, model, why, ask_id)
        except anthropic.BadRequestError as e:
            if not self.messages:
                return {"error": friendly(e)}
            # A stale history (e.g. after a model fallback) can be rejected: start fresh once.
            self.reset()
            try:
                result = self._ask(text, model, why, ask_id)
                result["note"] = "Started a fresh conversation."
                return result
            except anthropic.APIError as e2:
                return {"error": friendly(e2)}
        except anthropic.APIError as e:
            return {"error": friendly(e)}

    def _ask(self, text: str, model: str, why: str, ask_id: str) -> dict:
        checkpoint = len(self.messages)
        now = dt.datetime.now(self.cfg.tz)
        self.messages.append({"role": "user", "content": [{"type": "text", "text": text}]})
        self.messages.append({"role": "system",
                              "content": f"Current local time: {now:%A, %B %-d, %Y, %-I:%M %p} ({self.cfg.timezone})."})
        total, calls, tok_sum, served = 0.0, 0, {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}, model
        final, note = None, ""
        try:
            for step in range(self.cfg.max_tool_steps + 1):
                resp = self._call(model)
                calls += 1
                served = getattr(resp, "model", None) or model
                t = usage.tokens(resp.usage)
                c = usage.cost(served, t)
                total += c
                for k in tok_sum:
                    tok_sum[k] += t[k]
                usage.log({"ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                           "ask_id": ask_id, "model": model, "served_by": served, "why": why,
                           "step": step, "stop": resp.stop_reason, **t, "cost_usd": round(c, 6)})

                if resp.stop_reason == "refusal":
                    del self.messages[checkpoint:]
                    return self._result("I can't help with that one.", model, served, why, total, calls, tok_sum)

                self.messages.append({"role": "assistant", "content": resp.content})
                tool_uses = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]

                if resp.stop_reason == "pause_turn":
                    continue
                if tool_uses and resp.stop_reason == "tool_use" and step < self.cfg.max_tool_steps:
                    results = []
                    for b in tool_uses:
                        self.emit({"type": "status", "id": ask_id, "text": STATUS.get(b.name, b.name) + "…"})
                        out, is_err = self.box.run(b.name, b.input)
                        r = {"type": "tool_result", "tool_use_id": b.id, "content": out}
                        if is_err:
                            r["is_error"] = True
                        results.append(r)
                    self.messages.append({"role": "user", "content": results})
                    continue
                if tool_uses:   # out of steps, or cut off mid-call: close the calls without running them
                    self.messages.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                         "content": "Not run: step limit reached."} for b in tool_uses]})
                    note = "That needed too many steps, so I stopped. Try a narrower ask."
                final = resp
                break
        except Exception:
            del self.messages[checkpoint:]
            raise
        finally:
            self.last_used = time.time()

        reply = "\n".join(b.text for b in (final.content if final else []) if getattr(b, "type", "") == "text").strip()
        if final is not None and final.stop_reason == "max_tokens":
            reply += "\n(Cut off: reply hit the length limit.)"
        reply = (reply + ("\n" + note if note else "")).strip() or "(No reply.)"
        return self._result(reply, model, served, why, total, calls, tok_sum)

    def _result(self, text, model, served, why, cost, calls, tok):
        return {"text": text, "model": model, "served_by": served, "model_name": C.nice(served),
                "why": why, "cost_usd": round(cost, 6), "calls": calls, "tokens": tok,
                "month_usd": round(usage.month_to_date(), 4)}
