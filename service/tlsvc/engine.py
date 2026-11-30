"""The translation engine chosen in settings: a local model, a cloud/remote provider, or none
(dictionary only). Whatever the engine, the same translation memory, glossary, markup protection
and manual locks are used; only the thing that produces new translations changes."""
import json
import re

from . import models, pipeline
from .glossary import Glossary
from .languages import get as get_language
from .paths import DATA, GLOSSARY

ENGINES = ("local", "cloud", "dictionary")
MODEL_CACHE = DATA / "cloud_models.json"
_KANA = re.compile(r"[぀-ヿ]")


def cached_models(provider):
    try:
        return [tuple(m) for m in json.loads(MODEL_CACHE.read_text(encoding="utf-8")).get(provider, [])]
    except (OSError, ValueError):
        return []


def store_models(provider, rows):
    try:
        value = json.loads(MODEL_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        value = {}
    value[provider] = [list(r) for r in rows]
    MODEL_CACHE.parent.mkdir(parents=True, exist_ok=True)
    MODEL_CACHE.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")


def cloud_model(settings, provider=None):
    from .cloud.providers import PROVIDERS
    provider = provider or settings.get("cloud_provider", "claude")
    chosen = (settings.get("cloud_model") or {}).get(provider)
    if chosen:
        return chosen
    presets = PROVIDERS[provider].presets
    return presets[0][0] if presets else ""


def disclosure(settings):
    """What the user must know before playing with this engine, or None when nothing leaves the PC."""
    if settings.get("engine") != "cloud":
        return None
    from .cloud.ollama import is_remote, normalize_url
    from .cloud.providers import PROVIDERS
    p = settings.get("cloud_provider", "claude")
    info = PROVIDERS.get(p)
    if info is None:
        return None
    model = cloud_model(settings, p) or "no model selected"
    if p == "ollama":
        url = settings.get("ollama_url") or ""
        try:
            remote = is_remote(url)
            url = normalize_url(url)
        except ValueError:
            remote = True
        if not remote:
            return None
        return (f"Japanese game text shown on screen will be sent to the Ollama server at {url} ({model}). "
                "Use only a server you trust.")
    limit = int(settings.get("cloud_limit", 1000))
    return (f"Japanese game text shown on screen that isn't in the dictionary yet will be sent to {info.label.split(' ·')[0]} "
            f"({model}). {info.billing} At most {limit} requests per session; translations are saved, "
            "so each text is sent only once.")


class Engine:
    def __init__(self, settings, emit, progress, cancel):
        self.s, self.emit, self.progress, self.cancel = settings, emit, progress, cancel
        self.server = None
        self.provider = None
        self.target = get_language(settings.get("target_lang", "en"))

    @property
    def kind(self):
        k = self.s.get("engine", "local")
        return k if k in ENGINES else "local"

    def start(self):
        """Return a provider, or None for dictionary-only. Raises RuntimeError with a readable message."""
        if self.kind == "dictionary":
            self.emit("log", "Dictionary only: known text is translated, new text stays in Japanese")
            return None
        if self.kind == "cloud":
            self.provider = self._cloud()
            self.emit("log", f"Cloud engine: {self.provider.name} · {self.provider.model} → {self.target.name}")
            return self.provider
        self.provider = self._local()
        return self.provider

    def stop(self):
        if self.server:
            self.server.stop()
            self.server = None

    # ---------- local ----------
    def _model(self):
        m = models.by_key(self.s.get("model"))
        if m is None:
            raise RuntimeError("choose a translation model first")
        st = models.status(m)
        if st == "unverified":
            self.emit("status", f"Verifying {m.name}...")
            if not models.verify(m, self.progress, self.cancel):
                raise RuntimeError(f"{m.name} failed its integrity check: delete it and download it again")
        elif st != "installed":
            raise RuntimeError(f"{m.name} is not downloaded yet")
        if m.style == "plamo" and not self.target.plamo:
            raise RuntimeError(f"{m.name} can't translate into {self.target.name}: choose a Gemma or Qwen model")
        return m

    def _local(self):
        from .llama import Server, ensure_runtime
        from .providers import for_style
        m = self._model()
        ensure_runtime(self.progress)
        self.emit("status", f"Starting {m.name}...")
        self.server = Server(m, self.s.get("gpu_layers", 99), self.s.get("ctx", 8192))
        self.server.start()
        self.server.wait_ready(cancel=self.cancel)
        prov = for_style(m.style, self.server.base_url, target_code=self.target.code)
        text, checks = pipeline.translate(prov, Glossary(GLOSSARY), "閉じる", "sheet", "selftest")
        if not text or _KANA.search(text):
            self.stop()
            raise RuntimeError(f"{m.name} failed its self-test ({'; '.join(checks.get('errors', [])) or 'no usable answer'})")
        self.emit("log", f"{m.name} ready (self-test: 閉じる → {text})")
        return prov

    # ---------- cloud ----------
    def _cloud(self):
        from .cloud import providers as cp
        p = self.s.get("cloud_provider", "claude")
        if p not in cp.PROVIDERS:
            raise RuntimeError("choose a cloud provider")
        model = cloud_model(self.s, p)
        if not model:
            raise RuntimeError("choose a model for the cloud provider (Refresh models)")
        budget = cp.Budget(per_minute=int(self.s.get("cloud_rpm", 120)), limit=int(self.s.get("cloud_limit", 1000)))
        code = self.target.code
        if p == "ollama":
            from .cloud.ollama import Ollama
            return Ollama(self.s.get("ollama_url", ""), model, code)
        if p == "chatgpt":
            from .cloud.chatgpt import ChatGPTAccounts, ChatGPTPlan
            accounts = ChatGPTAccounts()
            usable = [a for a in accounts.accounts() if a["enabled"]]
            chosen = next((a for a in usable if a["key"] == self.s.get("chatgpt_account")), usable[0] if usable else None)
            if chosen is None:
                raise RuntimeError("sign in to ChatGPT first")
            return ChatGPTPlan(accounts, chosen["key"], model, code, budget)
        from .cloud.secrets import WindowsSecrets
        key = WindowsSecrets().read(p)
        if not key:
            raise RuntimeError(f"save your {cp.PROVIDERS[p].label.split(' ·')[0]} API key first")
        if p == "claude":
            caps = next((m[2].get("capabilities") for m in cached_models("claude")
                         if m[0] == model and len(m) > 2 and isinstance(m[2], dict)), None)
            return cp.Claude(key, model, code, budget, caps)
        return {"openai": cp.OpenAI, "deepseek": cp.DeepSeek, "gemini": cp.Gemini}[p](key, model, code, budget)
