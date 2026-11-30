"""Cloud translation providers and model discovery.

Request bodies, answer parsing and catalog filtering follow DanteTL's
src/dantetl/translation/cloud/{protocol,catalog,values}.py (Apache-2.0). Claude goes through the
official Anthropic Python SDK. Every provider implements the same translate_masked() as the local
models, so prompts, markup protection, glossary and the translation memory are shared.
"""
import json
import re
import threading
import time
from dataclasses import dataclass

import requests

from .. import prompts
from ..languages import get as get_language
from ..providers import EmptyOutput, ProviderError, clean

TIMEOUT = 60


@dataclass(frozen=True)
class ProviderInfo:
    key: str
    label: str
    auth: str          # "api-key" | "chatgpt" | "server"
    billing: str       # shown before use
    presets: tuple     # (model id, label) known-good defaults


PROVIDERS = {
    "claude": ProviderInfo("claude", "Claude (Anthropic) · API key", "api-key",
                           "Billed per request to your Anthropic account.",
                           (("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
                            ("claude-haiku-5-5", "Claude Haiku 5.5"))),
    "openai": ProviderInfo("openai", "OpenAI · API key", "api-key", "Billed per request to your OpenAI account.",
                           (("gpt-5.4-mini-2026-03-17", "GPT-5.4 mini"), ("gpt-6-luna", "GPT-6 Luna"))),
    "chatgpt": ProviderInfo("chatgpt", "ChatGPT plan · sign in", "chatgpt",
                            "Uses your ChatGPT plan's limits; no API billing.", ()),
    "gemini": ProviderInfo("gemini", "Gemini (Google) · API key", "api-key", "Billed per request to your Google AI account.",
                           (("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite"), ("gemini-3.8-flash", "Gemini 3.8 Flash"),
                            ("gemini-4-hydrogen", "Gemini 4 Hydrogen"))),
    "deepseek": ProviderInfo("deepseek", "DeepSeek · API key", "api-key", "Billed per request to your DeepSeek account.",
                             (("deepseek-flash", "DeepSeek Flash"),)),
    "ollama": ProviderInfo("ollama", "Ollama · local or remote server", "server",
                           "Free; runs on the Ollama server you choose.", ()),
}


class Budget:
    """Per-session request pacing and cap, so a cloud account can't run away with costs."""

    def __init__(self, per_minute=120, limit=1000):
        self.per_minute, self.limit = per_minute, limit
        self.count = 0
        self._times = []
        self._lock = threading.Lock()

    def admit(self):
        with self._lock:
            if self.count >= self.limit:
                raise ProviderError(f"session limit of {self.limit} cloud requests reached; the rest stays untranslated")
            now = time.monotonic()
            self._times = [t for t in self._times if now - t < 60]
            if len(self._times) >= self.per_minute:
                time.sleep(max(0.0, 60 - (now - self._times[0])))
            self._times.append(time.monotonic())
            self.count += 1


class _Chat:
    """Shared prompt building; subclasses implement _complete(system, user) -> text."""
    name = "cloud"

    def __init__(self, model, target_code="en", budget=None):
        self.model_id = model
        self.target = get_language(target_code)
        self.budget = budget or Budget()

    @property
    def model(self):
        return self.model_id

    def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None, source=None):
        system = prompts.system(self.target)
        user = prompts.user_message(masked, origin, ref, terms, self.target, source)
        if reminder:
            user += "\n" + reminder
        self.budget.admit()
        text = clean(self._complete(system, user) or "")
        if not text or "<think" in text.lower():
            raise EmptyOutput("empty or reasoning-only answer")
        return text

    # --- HTTP helper with DanteTL's error policy ---
    def _post(self, url, headers, body, account_codes=(401, 402, 403)):
        for attempt in range(2):
            try:
                r = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
            except requests.RequestException as e:   # transient: this text stays untranslated, the engine stays on
                raise EmptyOutput(f"connection failed ({type(e).__name__})") from None
            if r.status_code in account_codes or _account_error(r):
                raise ProviderError(f"{self.name}: the account needs attention (HTTP {r.status_code}): check the key and balance")
            if r.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(1.0)
                continue
            if r.status_code != 200:
                raise EmptyOutput(f"HTTP {r.status_code}")
            try:
                return r.json()
            except ValueError:
                raise EmptyOutput("unreadable response") from None
        raise EmptyOutput("service temporarily unavailable")


def _account_error(r) -> bool:
    try:
        value = r.json()
    except ValueError:
        return False
    error = value.get("error") if isinstance(value, dict) else None
    if not isinstance(error, dict):
        return False
    if error.get("code") in ("insufficient_quota", "credit_balance_exhausted", "invalid_api_key"):
        return True
    if error.get("type") in ("authentication_error", "permission_error"):
        return True
    details = error.get("details", [])
    return isinstance(details, list) and any(isinstance(d, dict) and d.get("reason") in ("API_KEY_INVALID", "API_KEY_EXPIRED") for d in details)


def _completion_text(value) -> str:
    choice = value["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise EmptyOutput(f"finish_reason={choice.get('finish_reason')}")
    message = choice["message"]
    if message.get("refusal") or message.get("tool_calls"):
        raise EmptyOutput("the model declined")
    return message.get("content") or ""


class OpenAI(_Chat):
    name = "openai"
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, key, model, target_code="en", budget=None):
        super().__init__(model, target_code, budget)
        self._key = key
        self._preset = model in dict(PROVIDERS["openai"].presets)

    def _complete(self, system, user):
        body = {"model": self.model_id, "stream": False, "store": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_completion_tokens": 768 if self._preset else 2048}
        if self._preset:
            body["reasoning_effort"] = "none"
        return _completion_text(self._post(self.URL, {"Authorization": "Bearer " + self._key}, body))


class DeepSeek(_Chat):
    name = "deepseek"
    URL = "https://api.deepseek.com/chat/completions"

    def __init__(self, key, model, target_code="en", budget=None):
        super().__init__(model, target_code, budget)
        self._key = key
        self._preset = model in dict(PROVIDERS["deepseek"].presets)

    def _complete(self, system, user):
        body = {"model": self.model_id, "stream": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_tokens": 768 if self._preset else 2048}
        if self._preset:
            body.update(thinking={"type": "disabled"}, temperature=0)
        # reasoning (if any) comes back in a separate field; only `content` is used
        return _completion_text(self._post(self.URL, {"Authorization": "Bearer " + self._key}, body))


class Gemini(_Chat):
    name = "gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta/models/"

    def __init__(self, key, model, target_code="en", budget=None):
        super().__init__(model, target_code, budget)
        self._key = key
        self._preset = model in dict(PROVIDERS["gemini"].presets)

    def _complete(self, system, user):
        config = {"candidateCount": 1, "maxOutputTokens": 2048, "responseMimeType": "text/plain",
                  "thinkingConfig": {"includeThoughts": False}}
        if self._preset:
            config["thinkingConfig"]["thinkingLevel"] = "MINIMAL" if self.model_id == "gemini-3.5-flash-lite" else "LOW"
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": config}
        value = self._post(self.BASE + self.model_id + ":generateContent", {"x-goog-api-key": self._key}, body)
        if value.get("promptFeedback", {}).get("blockReason"):
            raise EmptyOutput("blocked by Gemini safety settings")
        cand = (value.get("candidates") or [{}])[0]
        if cand.get("finishReason") != "STOP":
            raise EmptyOutput(f"finishReason={cand.get('finishReason')}")
        parts = cand.get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def claude_decoding(model_id, capabilities=None):
    """Thinking/effort settings: thinking off where the model allows it, effort low (translation
    is a simple task). Follows the capabilities the Models API reports when available."""
    caps = capabilities if isinstance(capabilities, dict) else {}
    thinking = (caps.get("thinking") or {}).get("types", {}) if isinstance(caps.get("thinking"), dict) else {}
    effort = caps.get("effort") if isinstance(caps.get("effort"), dict) else {}
    low = bool(isinstance(effort.get("low"), dict) and effort["low"].get("supported"))
    out = {}
    if thinking:
        if (thinking.get("disabled") or {}).get("supported"):
            out["thinking"] = {"type": "disabled"}
        elif (thinking.get("between_tools") or {}).get("supported"):
            out["thinking"] = {"type": "between_tools"}
        if low:
            out["output_config"] = {"effort": "low"}
        return out
    # Known models without capability data (current docs): Opus 5.5 can't disable thinking;
    # Sonnet 5.5 uses between_tools; Haiku 5.5 allows disabled. All take effort "low".
    if model_id.startswith("claude-sonnet-5-5"):
        out["thinking"] = {"type": "between_tools"}
    elif model_id.startswith("claude-haiku-5-5"):
        out["thinking"] = {"type": "disabled"}
    if model_id.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable")):
        out["output_config"] = {"effort": "low"}
    return out


def _claude_fallbacks(model_id) -> bool:
    # Server-side refusal fallback (beta) on the models that support it; Haiku has none.
    return model_id.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5"))


class Claude(_Chat):
    name = "claude"

    def __init__(self, key, model, target_code="en", budget=None, capabilities=None):
        super().__init__(model, target_code, budget)
        import anthropic
        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=TIMEOUT)
        self._decoding = claude_decoding(model, capabilities)

    def _complete(self, system, user):
        a = self._anthropic
        kwargs = dict(model=self.model_id, max_tokens=2048, system=system,
                      messages=[{"role": "user", "content": user}], **self._decoding)
        try:
            if _claude_fallbacks(self.model_id):
                msg = self._client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                                        fallbacks="default", **kwargs)
            else:
                msg = self._client.messages.create(**kwargs)
        except (a.AuthenticationError, a.PermissionDeniedError):
            raise ProviderError("claude: the API key was rejected") from None
        except a.NotFoundError:
            raise ProviderError(f"claude: model {self.model_id} not available to this key") from None
        except a.BadRequestError as e:
            text = str(getattr(e, "message", e))
            if "credit" in text.lower() or "billing" in text.lower():
                raise ProviderError("claude: the account needs attention (credit balance)") from None
            raise EmptyOutput(f"request rejected: {text[:160]}") from None
        except (a.RateLimitError, a.InternalServerError, a.APIConnectionError, a.APITimeoutError) as e:
            raise EmptyOutput(f"temporarily unavailable ({type(e).__name__})") from None
        if msg.stop_reason == "refusal":
            raise EmptyOutput("Claude declined this text")
        if msg.stop_reason != "end_turn":
            raise EmptyOutput(f"stop_reason={msg.stop_reason}")
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


# ---------- model discovery (metadata only; never runs inference) ----------
_SKIP_OPENAI = ("embedding", "whisper", "tts", "audio", "realtime", "dall-e", "image", "moderation", "sora", "transcribe")
_ID = re.compile(r"[A-Za-z0-9._:-]{1,120}")


def discover(provider, secret):
    """Return [(model id, label, extra)] for an API-key provider. Raises ProviderError with a safe message."""
    if provider == "claude":
        import anthropic
        try:
            client = anthropic.Anthropic(api_key=secret, max_retries=1, timeout=30)
            out = []
            for m in client.models.list(limit=100):
                d = m.to_dict() if hasattr(m, "to_dict") else dict(m)
                if _ID.fullmatch(d.get("id", "")):
                    out.append((d["id"], d.get("display_name") or d["id"], {"capabilities": d.get("capabilities")}))
            return out
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise ProviderError("the API key was rejected") from None
        except anthropic.APIError as e:
            raise ProviderError(f"model list unavailable ({type(e).__name__})") from None
    urls = {"openai": "https://api.openai.com/v1/models", "deepseek": "https://api.deepseek.com/models",
            "gemini": "https://generativelanguage.googleapis.com/v1beta/models"}
    headers = {"x-goog-api-key": secret} if provider == "gemini" else {"Authorization": "Bearer " + secret}
    out, params = {}, {}
    for _ in range(8):
        try:
            r = requests.get(urls[provider], headers=headers, params=params, timeout=30)
        except requests.RequestException:
            raise ProviderError("could not reach the provider") from None
        if r.status_code in (401, 403):
            raise ProviderError("the API key was rejected")
        if r.status_code != 200:
            raise ProviderError(f"model list failed (HTTP {r.status_code})")
        value = r.json()
        rows = value.get("models" if provider == "gemini" else "data") or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            mid = row.get("name" if provider == "gemini" else "id", "")
            mid = mid.removeprefix("models/") if provider == "gemini" else mid
            if not _ID.fullmatch(mid or ""):
                continue
            if provider == "gemini" and "generateContent" not in row.get("supportedGenerationMethods", []):
                continue
            if provider == "openai" and any(w in mid.lower() for w in _SKIP_OPENAI):
                continue
            if provider == "deepseek" and "text" not in row.get("output_modalities", ["text"]):
                continue
            out[mid] = (mid, row.get("displayName") or row.get("display_name") or mid, {})
        token = value.get("nextPageToken") if provider == "gemini" else (value.get("last_id") if value.get("has_more") else None)
        if not token:
            return list(out.values())
        params = {"pageToken" if provider == "gemini" else "after_id": token}
    return list(out.values())
