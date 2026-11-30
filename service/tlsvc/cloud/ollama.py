"""Ollama (local or remote server) via its native API: /api/tags, /api/show, /api/chat.

Adapted from DanteTL's Ollama support (Apache-2.0, https://github.com/nhmelo/danteTL).
The server can be this PC (http://127.0.0.1:11434) or another machine; text is sent to whichever
server is configured, so a remote host is disclosed in the UI before use.
"""
import ipaddress
from urllib.parse import urlparse

import requests

from ..providers import EmptyOutput, ProviderError
from .providers import Budget, _Chat

DEFAULT_URL = "http://127.0.0.1:11434"


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/") or DEFAULT_URL
    if "://" not in url:
        url = "http://" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError("enter a server address like http://127.0.0.1:11434")
    return url


def is_remote(url: str) -> bool:
    host = urlparse(normalize_url(url)).hostname
    if host in ("localhost",):
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True


def list_models(url):
    """[(model name, label, extra)] of chat-capable models on the server."""
    base = normalize_url(url)
    try:
        r = requests.get(base + "/api/tags", timeout=10)
    except requests.RequestException:
        raise ProviderError(f"Ollama server not reachable at {base}") from None
    if r.status_code != 200:
        raise ProviderError(f"Ollama model list failed (HTTP {r.status_code})")
    out = []
    for m in (r.json().get("models") or []):
        name = m.get("name") or m.get("model")
        if not isinstance(name, str) or not name:
            continue
        caps = None
        try:
            show = requests.post(base + "/api/show", json={"model": name}, timeout=10)
            if show.status_code == 200:
                caps = show.json().get("capabilities")
        except requests.RequestException:
            pass
        if isinstance(caps, list) and "completion" not in caps:
            continue   # embedding-only models
        details = m.get("details") or {}
        label = " · ".join(x for x in (name, details.get("parameter_size"), details.get("quantization_level")) if x)
        out.append((name, label, {"thinking": isinstance(caps, list) and "thinking" in caps}))
    return out


class Ollama(_Chat):
    name = "ollama"

    def __init__(self, url, model, target_code="en", budget=None):
        super().__init__(model, target_code, budget or Budget(per_minute=10_000, limit=10**9))
        self.base = normalize_url(url)
        self._think = True   # send think:false; dropped if the server/model rejects the field

    def _complete(self, system, user):
        body = {"model": self.model_id, "stream": False, "keep_alive": "30m",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"temperature": 0.2, "num_predict": 2048}}
        for _ in range(2):
            if self._think:
                body["think"] = False
            else:
                body.pop("think", None)
            try:
                r = requests.post(self.base + "/api/chat", json=body, timeout=180)
            except requests.RequestException:
                raise ProviderError(f"ollama: server not reachable at {self.base}") from None
            if r.status_code == 400 and self._think and "think" in r.text.lower():
                self._think = False   # older server or a model without a thinking toggle
                continue
            if r.status_code == 404:
                raise ProviderError(f"ollama: model {self.model_id} is not on the server (pull it first)")
            if r.status_code != 200:
                raise EmptyOutput(f"HTTP {r.status_code}")
            value = r.json()
            if value.get("done_reason") not in (None, "stop"):
                raise EmptyOutput(f"done_reason={value.get('done_reason')}")
            return (value.get("message") or {}).get("content") or ""
        raise EmptyOutput("server rejected the request")
