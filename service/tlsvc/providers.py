"""Translation providers backed by a local llama.cpp `llama-server` (standard library only).

Every provider (local or cloud) implements translate_masked(masked_text, origin, ref, terms,
max_tokens, temperature, reminder, source) -> str, where masked_text has markup replaced by ⟦n⟧
markers and source is the original Japanese (for the length hint), and has a `target` Language.

  LlamaCpp  instruction models (Gemma 4, Qwen3.5) via /v1/chat/completions, thinking off.
  Plamo     PLaMo 3 Translate via /completion with its native PFML3 prompt (no instructions,
            so no glossary injection; glossary is still checked afterwards for English).
"""
import json
import re
import urllib.request

from . import prompts
from .languages import get as get_language


class ProviderError(RuntimeError):
    """The provider is unreachable or misbehaving: stop the run."""


class EmptyOutput(RuntimeError):
    """The model returned no usable text for this string (e.g. spent its budget reasoning)."""


class _Server:
    def __init__(self, base_url="http://127.0.0.1:8080", temperature=0.2, timeout=180, target_code="en"):
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.timeout = timeout
        self.target = get_language(target_code)
        self._model = None

    def _request(self, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except OSError as e:
            raise ProviderError(f"llama-server request {path} failed: {e}") from e

    @property
    def model(self) -> str:
        if self._model is None:
            data = self._request("/v1/models")
            mid = data["data"][0]["id"] if data.get("data") else "unknown"
            # llama-server reports the model file path as its id; keep just the file name
            self._model = re.split(r"[\\/]", mid)[-1].removesuffix(".gguf")
        return self._model


class LlamaCpp(_Server):
    name = "llamacpp"

    def __init__(self, base_url="http://127.0.0.1:8080", temperature=0.2, timeout=180, thinking=False, target_code="en"):
        super().__init__(base_url, temperature, timeout, target_code)
        # Gemma 4 / Qwen3.5 reason by default under llama-server, which can consume the whole
        # token budget and return empty content. Translation doesn't need it: ask for it off.
        self.thinking = thinking

    def translate(self, system: str, user: str, max_tokens: int = 512, temperature=None) -> str:
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.temperature if temperature is None else temperature,
            "top_p": 0.95,
            "max_tokens": max_tokens,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": self.thinking},
        }
        data = self._request("/v1/chat/completions", body)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError) as e:
            raise ProviderError(f"unexpected response: {str(data)[:300]}") from e
        text = clean(text)
        if not text or choice.get("finish_reason") == "length":
            reasoning = len(choice["message"].get("reasoning_content") or "")
            raise EmptyOutput(f"finish_reason={choice.get('finish_reason')}, content={len(text)} chars, "
                              f"reasoning={reasoning} chars")
        return text

    def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None, source=None):
        user = prompts.user_message(masked, origin, ref, terms, self.target, source)
        if reminder:
            user += "\n" + reminder
        return self.translate(prompts.system(self.target), user, max_tokens, temperature)


class Plamo(_Server):
    name = "llamacpp-plamo"
    follows_glossary = False        # a plain translation prompt: no terms, no reminders
    STOPS = ["<|plamo:tag|>", "<|plamo:bos|>"]

    def __init__(self, base_url="http://127.0.0.1:8080", temperature=0.2, timeout=180, target_code="en"):
        super().__init__(base_url, temperature, timeout, target_code)
        if not self.target.plamo:
            raise ProviderError(f"PLaMo 3 Translate can't translate into {self.target.name}: choose another model")

    @staticmethod
    def prompt(text: str, lang="en") -> str:
        # PFML3 translation prompt (as in the PLaMo 3 Translate model card / DanteTL).
        # Angle brackets in the source would read as markup to the model: use full-width forms.
        src = text.replace("<", "＜").replace(">", "＞")
        return ("<|plamo:tag|>dataset<|plamo:msg|>translation"
                "<|plamo:tag|>input<|plamo:key|>lang<|plamo:val|>ja<|plamo:msg|>" + src +
                f"<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>{lang}<|plamo:msg|>")

    def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None, source=None):
        body = {
            "prompt": self.prompt(masked, self.target.plamo),
            "n_predict": max_tokens,
            "temperature": 0.0 if temperature is None else temperature,
            "stop": self.STOPS,
            "cache_prompt": True,
        }
        data = self._request("/completion", body)
        text = (data.get("content") or "").strip()
        if not text or data.get("stop_type") == "limit" or data.get("truncated"):
            raise EmptyOutput(f"stop_type={data.get('stop_type')}, content={len(text)} chars")
        return text.replace("＜", "<").replace("＞", ">")


def for_style(style: str, base_url: str, temperature=0.2, target_code="en"):
    if style == "plamo":
        return Plamo(base_url, temperature, target_code=target_code)
    return LlamaCpp(base_url, temperature, target_code=target_code)


def clean(text: str) -> str:
    """Strip wrappers small models sometimes add around the answer (quotes are handled by the
    pipeline, which can see whether the Japanese source was quoted)."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text).strip()
    return re.sub(r"^(?:English|Translation|Text|Traduction|Übersetzung|Traducción|Tradução|Traduzione|"
                  r"Vertaling|Terjemahan|Перевод|翻譯)\s*[:：]\s*", "", text, flags=re.I).strip()


QUOTE_PAIRS = [('"', '"'), ("'", "'"), ("“", "”"), ("「", "」"), ("『", "』")]


def unwrap_quotes(source: str, text: str) -> str:
    """Remove quotes the model wrapped around its answer, unless the source was quoted too."""
    src = source.strip()
    if any(src.startswith(a) and src.endswith(b) for a, b in QUOTE_PAIRS):
        return text
    for a, b in QUOTE_PAIRS:
        if len(text) >= 2 and text.startswith(a) and text.endswith(b):
            return text[len(a):-len(b)].strip()
    return text
