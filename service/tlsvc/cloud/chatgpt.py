"""ChatGPT plan: official public-client sign-in (OAuth 2.0 + PKCE + OIDC) and plan-billed translation.

Adapted from DanteTL (Apache-2.0, https://github.com/nhmelo/danteTL):
src/dantetl/translation/cloud/chatgpt_auth.py, responses.py and the ChatGPT parts of protocol.py.
Security properties kept from the original: loopback callback on an exclusive port, constant-time
state check, ID token verified against OpenAI's JWKS (RS256, audience, issuer, nonce), tokens
encrypted with DPAPI, refresh on expiry, revocation on sign-out. Never reads another app's tokens.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import socket
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
from uuid import uuid4

import requests

from ..paths import DATA
from ..providers import EmptyOutput, ProviderError
from .providers import Budget, _Chat
from .secrets import ProtectedStore, valid_credential

ISSUER = "https://auth.openai.com"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
RESPONSES = "https://api.openai.com/v1/responses"
EXPIRED = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
           "refresh_token_invalidated", "refresh_token_reused"}


class SessionExpired(ValueError):
    pass


def _json(method, url, **kw):
    try:
        r = requests.request(method, url, timeout=30, **kw)
    except requests.RequestException:
        raise OSError("could not connect to ChatGPT") from None
    try:
        value = r.json()
    except ValueError:
        value = {}
    if r.status_code != 200:
        code = value.get("error")
        code = code.get("code") if isinstance(code, dict) else code
        if code in EXPIRED:
            raise SessionExpired("ChatGPT session expired: sign in again")
        raise ValueError(f"ChatGPT request failed (HTTP {r.status_code})")
    return value


def _client_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"oaiapp_[A-Za-z0-9_-]{1,200}", value):
        raise ValueError("ChatGPT did not return a valid client registration")
    return value


def _callback(path, state):
    parsed = urlparse(path)
    if parsed.scheme or parsed.netloc or parsed.fragment or parsed.path != "/auth/callback" or len(path) > 16384:
        raise ValueError("invalid callback")
    query = parse_qs(parsed.query, max_num_fields=12)
    if any(len(v) != 1 for v in query.values()):
        raise ValueError("invalid callback")
    supplied = query.get("state", [""])[0]
    if not supplied.isascii() or not hmac.compare_digest(supplied, state):
        raise ValueError("invalid callback state")
    if "iss" in query and query["iss"] != [ISSUER]:
        raise ValueError("unexpected issuer")
    return {k: v[0] for k, v in query.items()}


def _validate_identity(token, jwks, client_id, nonce):
    import jwt
    try:
        if not isinstance(token, str) or not 1 <= len(token) <= 16384:
            raise ValueError
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or "crit" in header:
            raise ValueError
        keys = [k for k in jwks.get("keys", []) if isinstance(k, dict) and k.get("kid") == header.get("kid")
                and k.get("use", "sig") == "sig" and k.get("alg", "RS256") == "RS256"]
        if len(keys) != 1:
            raise ValueError
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256")
        claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=client_id, issuer=ISSUER,
                            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]})
        if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(claims["nonce"], nonce):
            raise ValueError
        aud = claims.get("aud")
        if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != client_id:
            raise ValueError
        if claims.get("azp") and claims["azp"] != client_id:
            raise ValueError
        return claims
    except (ValueError, TypeError, KeyError, jwt.PyJWTError):
        raise ValueError("ChatGPT identity validation failed; nothing was saved") from None


def _token_record(previous, response):
    access, refresh, expiry = response.get("access_token"), response.get("refresh_token"), response.get("expires_in")
    if (not valid_credential(access) or str(response.get("token_type", "")).lower() != "bearer"
            or type(expiry) is not int or not 1 <= expiry <= 604800 or (refresh is not None and not valid_credential(refresh))):
        raise ValueError("ChatGPT returned an invalid token response")
    scope = response.get("scope")
    return {**previous, "access_token": access, "refresh_token": refresh or previous.get("refresh_token", ""),
            "id_token": response.get("id_token", previous.get("id_token", "")), "expires_at": time.time() + expiry,
            "scopes": scope.split() if isinstance(scope, str) else previous.get("scopes", [])}


class ChatGPTAccounts:
    def __init__(self):
        self.store = ProtectedStore(DATA / "chatgpt")
        self._lock = threading.Lock()

    def accounts(self):
        out = []
        for key in self.store.account_keys():
            try:
                rec = self.store.read(key)
            except (OSError, ValueError):
                continue
            out.append({"key": key, "label": rec.get("email") or "ChatGPT account",
                        "enabled": bool(rec.get("access_token") and PLAN_SCOPE in rec.get("scopes", [])),
                        "models": [tuple(m) for m in rec.get("models", [])]})
        return out

    def _host(self):
        rec = self.store.read("host")
        if not rec:
            rec = {"id": "urn:uuid:" + str(uuid4())}
            self.store.write("host", rec)
        return rec["id"]

    def sign_in(self, cancelled: threading.Event, account="", open_browser=webbrowser.open):
        """User-initiated. Opens the browser at OpenAI's sign-in page and waits up to 3 minutes."""
        previous = self.store.read(account) if account else {}
        key = account or "account-" + uuid4().hex
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        callback = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass   # the query holds a one-time code

            def do_GET(self):
                try:
                    callback.update(_callback(self.path, state))
                except ValueError:
                    self.send_error(400, "Invalid authorization callback")
                    return
                self.send_response(200)
                for h, v in (("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store"),
                             ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", "default-src 'none'")):
                    self.send_header(h, v)
                self.end_headers()
                self.wfile.write(b"Signed in. You can close this tab and return to Shinobi NEXUS Translator.")

        class Listener(HTTPServer):
            allow_reuse_address = False

            def server_bind(self):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                super().server_bind()

        with Listener(("127.0.0.1", 0), Handler) as server:
            server.timeout = 0.1
            redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
            params = {"client_id": previous.get("client_id", "dynamic_agent_client"), "ext_agent_host_id": self._host(),
                      "response_type": "code", "redirect_uri": redirect, "scope": SCOPE, "resource": RESOURCE,
                      "state": state, "nonce": nonce, "code_challenge_method": "S256", "code_challenge": challenge}
            if previous.get("client_id"):
                if previous.get("id_token"):
                    params["id_token_hint"] = previous["id_token"]
                if PLAN_SCOPE not in previous.get("scopes", []):
                    params["prompt"] = "consent"
            else:
                params["agent_name_hint"] = "Shinobi NEXUS Translator"
            open_browser(AUTHORIZE + "?" + urlencode(params))
            deadline = time.monotonic() + 180
            while not callback and not cancelled.is_set() and time.monotonic() < deadline:
                server.handle_request()
        if cancelled.is_set() or not callback:
            raise ValueError("ChatGPT sign-in cancelled or timed out")
        if callback.get("error"):
            raise ValueError("ChatGPT sign-in was declined")
        client_id = _client_id(callback.get("client_id", previous.get("client_id")))
        if previous.get("client_id") and client_id != previous["client_id"]:
            raise ValueError("ChatGPT returned a different registration; nothing changed")
        code = callback.get("code", "")
        if not code or len(code) > 8192:
            raise ValueError("ChatGPT did not return an authorization code")
        if not previous:
            previous = {"client_id": client_id, "host": params["ext_agent_host_id"]}
            self.store.write(key, previous)
        response = _json("POST", TOKEN, data={"grant_type": "authorization_code", "client_id": client_id, "code": code,
                                              "code_verifier": verifier, "redirect_uri": redirect, "resource": RESOURCE})
        jwks = _json("GET", ISSUER + "/.well-known/jwks.json")
        claims = _validate_identity(response.get("id_token", ""), jwks, client_id, nonce)
        if previous.get("subject") and previous["subject"] != claims["sub"]:
            raise ValueError("the signed-in account doesn't match this registration")
        record = _token_record(previous, response)
        record.update(subject=claims["sub"], email=str(claims.get("email", ""))[:254])
        with self._lock:
            self.store.write(key, record)
        if PLAN_SCOPE in record["scopes"]:
            self.refresh_models(key)
        return key

    def access_token(self, account):
        with self._lock:
            rec = self.store.read(account)
            if not rec.get("access_token") or PLAN_SCOPE not in rec.get("scopes", []):
                raise ProviderError("chatgpt: sign in to enable plan use")
            if rec.get("expires_at", 0) > time.time() + 60:
                return rec["access_token"]
            try:
                resp = _json("POST", TOKEN, data={"grant_type": "refresh_token", "client_id": rec["client_id"],
                                                  "refresh_token": rec.get("refresh_token", ""), "resource": RESOURCE})
                rec = _token_record(rec, {k: v for k, v in resp.items() if k != "id_token"})
                self.store.write(account, rec)
            except SessionExpired:
                self.store.write(account, self._without_tokens(rec))
                raise ProviderError("chatgpt: session expired, sign in again") from None
            return rec["access_token"]

    def refresh_models(self, account):
        token = self.access_token(account)
        value = _json("GET", RESOURCE + "/models", headers={"Authorization": "Bearer " + token})
        rows = value.get("models")
        if not isinstance(rows, list):
            raise ValueError("ChatGPT did not return an account model catalog")
        models = [(r["slug"], r["display_name"]) for r in rows
                  if isinstance(r, dict) and r.get("visibility") == "list" and isinstance(r.get("slug"), str)
                  and re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", r["slug"]) and isinstance(r.get("display_name"), str)][:64]
        with self._lock:
            self.store.write(account, {**self.store.read(account), "models": models})
        return models

    @staticmethod
    def _without_tokens(rec):
        return {k: v for k, v in rec.items() if k not in ("access_token", "refresh_token", "id_token", "expires_at", "scopes", "models")}

    def sign_out(self, account):
        rec = self.store.read(account)
        confirmed = False
        try:
            if rec.get("refresh_token"):
                discovery = _json("GET", ISSUER + "/.well-known/openid-configuration")
                endpoint = discovery.get("revocation_endpoint")
                if endpoint == ISSUER + "/api/accounts/oauth/revoke":
                    _json("POST", endpoint, data={"token": rec["refresh_token"], "token_type_hint": "refresh_token",
                                                  "client_id": rec["client_id"]})
                    confirmed = True
        except Exception:
            pass   # local tokens are removed regardless
        finally:
            self.store.write(account, self._without_tokens(rec))
        return confirmed


class _SSE:
    """Bounded Responses stream assembly: a partial answer is never used."""

    def __init__(self):
        self.buf, self.received, self.completed = b"", 0, None

    def feed(self, data):
        self.received += len(data)
        if self.received > 131072:
            raise EmptyOutput("response too large")
        self.buf = (self.buf + data).replace(b"\r\n", b"\n")
        while b"\n\n" in self.buf:
            event, self.buf = self.buf.split(b"\n\n", 1)
            payload = b"\n".join(line[5:].lstrip() for line in event.split(b"\n") if line.startswith(b"data:"))
            if not payload or payload == b"[DONE]":
                continue
            value = json.loads(payload)
            kind = value.get("type")
            if kind in ("error", "response.failed", "response.incomplete"):
                err = (value.get("response") or {}).get("error") or {}
                if err.get("code", value.get("code")) in ("subscription_sharing_usage_limit_exceeded",
                                                          "subscription_sharing_usage_unavailable"):
                    raise ProviderError("chatgpt: plan usage unavailable or at its limit")
                raise EmptyOutput("ChatGPT did not complete this translation")
            if kind == "response.completed":
                self.completed = value.get("response")

    def finish(self):
        r = self.completed
        if not isinstance(r, dict) or r.get("status") != "completed":
            raise EmptyOutput("stream ended before a complete answer")
        msgs = [i for i in r.get("output", []) if isinstance(i, dict) and i.get("type") == "message"]
        if len(msgs) != 1 or msgs[0].get("role") != "assistant":
            raise EmptyOutput("unsupported answer")
        content = msgs[0].get("content") or []
        if not content or any(not isinstance(c, dict) or c.get("type") != "output_text" for c in content):
            raise EmptyOutput("ChatGPT refused or did not complete this translation")
        return "".join(c["text"] for c in content)


class ChatGPTPlan(_Chat):
    name = "chatgpt"

    def __init__(self, accounts: ChatGPTAccounts, account, model, target_code="en", budget=None):
        super().__init__(model, target_code, budget)
        self._accounts, self._account = accounts, account

    def _complete(self, system, user):
        token = self._accounts.access_token(self._account)
        body = {"model": self.model_id, "instructions": system, "input": [{"role": "user", "content": user}],
                "store": False, "stream": True}
        if self.model_id.startswith("gpt-5.4-mini") or self.model_id == "gpt-6-luna":
            body["reasoning"] = {"effort": "none"}
        elif self.model_id.startswith("gpt-6"):
            body["reasoning"] = {"effort": "low"}
        try:
            with requests.post(RESPONSES, headers={"Authorization": "Bearer " + token}, json=body,
                               stream=True, timeout=60) as r:
                if r.status_code in (401, 403, 429):
                    raise ProviderError("chatgpt: plan unavailable (sign-in or usage limit); no API-key fallback was used")
                if r.status_code != 200:
                    raise EmptyOutput(f"HTTP {r.status_code}")
                sse = _SSE()
                for chunk in r.iter_content(chunk_size=4096):
                    sse.feed(chunk)
                return sse.finish()
        except requests.RequestException:
            raise EmptyOutput("connection failed") from None
