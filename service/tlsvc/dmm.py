"""Silent DMM launch, the way DMMGamePlayerFastLauncher does it (fa0311/DMMGamePlayerFastLauncher,
lib/DGPSessionV2.py + launch.py), using the login DMM Game Player already has on this PC.

  1. Read DMM Game Player's own saved login: %APPDATA%\\dmmgameplayer5\\authAccessTokenData.enc
     ("v10" + 12-byte nonce + AES-256-GCM ciphertext + 16-byte tag; key = DPAPI-protected
     os_crypt.encrypted_key in "Local State", Chromium/Electron style).
  2. Ask DMM's launch API for this game's start arguments (POST /v5/r2/launch/cl).
  3. Start the game with those arguments (the caller does that, under the translation hook).

Differences from FastLauncher, on purpose:
  - TLS certificates are verified (FastLauncher passes verify=False).
  - Nothing is ever written to DMM's files and the game is never updated from here: when the
    game needs an update, needs administrator rights, uses DRM, or anything is unexpected, the
    caller falls back to the official launch through DMM Game Player.
  - The token and the launch arguments are never logged, printed or stored.
  - The random device identifiers FastLauncher sends are generated once and kept, so DMM sees
    one consistent device instead of a new one every launch.
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

import requests

from .cloud.secrets import dpapi
from .paths import DATA

PRODUCT = "shinonex"
DGP_DATA = Path(os.environ.get("APPDATA", "")) / "dmmgameplayer5"
DGP_EXE = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "DMMGamePlayer" / "DMMGamePlayer.exe"
LAUNCH_CL = "https://apidgp-gameplayer.games.dmm.com/v5/r2/launch/cl"
DEVICE_FILE = DATA / "dmm_device.json"
FALLBACK_CLIENT_VERSION = "5.3.25"   # FastLauncher's value; the installed version is used when readable


class LaunchUnavailable(RuntimeError):
    """Silent launch isn't possible right now; use the official DMM launch. Message is safe to show."""


@dataclass
class LaunchPlan:
    argv: list = field(repr=False)          # contains session arguments: never log
    cwd: str = ""
    exe: str = ""
    version: str = ""


# ---------- DMM Game Player's saved login ----------
def split_token_file(data: bytes):
    if len(data) < 3 + 12 + 16 + 1 or data[:3] != b"v10":
        raise LaunchUnavailable("DMM Game Player's saved login has an unknown format")
    return data[3:15], data[15:-16], data[-16:]


def decrypt_token_file(data: bytes, key: bytes) -> dict:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce, body, tag = split_token_file(data)
    try:
        value = json.loads(AESGCM(key).decrypt(nonce, body + tag, None).decode("utf-8"))
    except (InvalidTag, ValueError):
        raise LaunchUnavailable("DMM Game Player's saved login could not be read") from None
    if not isinstance(value, dict):
        raise LaunchUnavailable("DMM Game Player's saved login has an unknown format")
    return value


def _aes_key() -> bytes:
    try:
        state = json.loads((DGP_DATA / "Local State").read_text(encoding="utf-8"))
        blob = base64.b64decode(state["os_crypt"]["encrypted_key"])
    except (OSError, ValueError, KeyError, TypeError):
        raise LaunchUnavailable("DMM Game Player isn't set up on this PC (no Local State)") from None
    if blob[:5] != b"DPAPI":
        raise LaunchUnavailable("DMM Game Player's key has an unknown format")
    try:
        return dpapi(blob[5:], decrypt=True)
    except OSError:
        raise LaunchUnavailable("Windows could not unlock DMM Game Player's key") from None


def access_token() -> str:
    path = DGP_DATA / "authAccessTokenData.enc"
    if not path.exists():
        raise LaunchUnavailable("not logged in to DMM Game Player")
    token = decrypt_token_file(path.read_bytes(), _aes_key()).get("accessToken")
    if not isinstance(token, str) or not token or len(token) > 8192:
        raise LaunchUnavailable("not logged in to DMM Game Player")
    return token


# ---------- DMM Game Player install ----------
def installed_game(product=PRODUCT):
    """(install dir, installed version) from DMM Game Player's dmmgame.cnf, or (None, None)."""
    try:
        for c in json.loads((DGP_DATA / "dmmgame.cnf").read_text(encoding="utf-8")).get("contents", []):
            if c.get("productId") == product:
                d = c.get("detail") or {}
                return (Path(d["path"]) if d.get("path") else None), d.get("version")
    except (OSError, ValueError, AttributeError):
        pass
    return None, None


def client_version() -> str:
    try:
        import pefile
        pe = pefile.PE(str(DGP_EXE), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        for group in getattr(pe, "FileInfo", None) or []:
            for entry in group if isinstance(group, list) else [group]:
                for table in getattr(entry, "StringTable", []) or []:
                    v = (table.entries.get(b"ProductVersion") or b"").decode(errors="replace").strip()
                    m = re.match(r"\d+\.\d+\.\d+", v)
                    if m:
                        return m.group(0)
    except Exception:
        pass
    return FALLBACK_CLIENT_VERSION


def device_params() -> dict:
    """FastLauncher-style random device identifiers, generated once and kept."""
    try:
        value = json.loads(DEVICE_FILE.read_text(encoding="utf-8"))
        if all(isinstance(value.get(k), str) and value[k] for k in ("mac_address", "hdd_serial", "motherboard")):
            return {**value, "user_os": "win"}
    except (OSError, ValueError, AttributeError):
        pass
    h = secrets.token_hex(6)
    value = {"mac_address": ":".join(h[i:i + 2] for i in range(0, 12, 2)),
             "hdd_serial": hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
             "motherboard": hashlib.sha256(secrets.token_bytes(32)).hexdigest()}
    DEVICE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DEVICE_FILE.write_text(json.dumps(value, indent=1), encoding="utf-8")
    return {**value, "user_os": "win"}


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def dmm_running() -> bool:
    from .game import processes
    return bool(processes("DMMGamePlayer.exe"))


# ---------- launch ----------
def check_response(value, game_dir: Path, installed_version, admin: bool) -> LaunchPlan:
    """Validate the launch API answer; any surprise means 'use the official launch'."""
    if not isinstance(value, dict) or value.get("result_code") != 100 or not isinstance(value.get("data"), dict):
        code = value.get("result_code") if isinstance(value, dict) else None
        raise LaunchUnavailable(f"DMM refused the silent launch (code {code}); the DMM login may have expired")
    d = value["data"]
    if d.get("drm_auth_token"):
        raise LaunchUnavailable("this game uses DMM DRM: DMM Game Player has to start it")
    if d.get("is_administrator") and not admin:
        raise LaunchUnavailable("the game asks for administrator rights: DMM Game Player has to start it")
    latest = d.get("latest_version")
    if latest and installed_version and str(latest) != str(installed_version):
        raise LaunchUnavailable(f"a game update is available ({installed_version} → {latest}): "
                                "DMM Game Player will install it")
    exe = d.get("exec_file_name")
    if not isinstance(exe, str) or not re.fullmatch(r"[^\\/:*?\"<>|]{1,120}\.exe", exe, re.I):
        raise LaunchUnavailable("DMM returned an unexpected game file name")
    path = (game_dir / exe).resolve()
    if path.parent != game_dir.resolve() or not path.exists():
        raise LaunchUnavailable("the game file DMM expects isn't in the install folder")
    args = d.get("execute_args")
    if not isinstance(args, str):
        raise LaunchUnavailable("DMM returned no start arguments")
    return LaunchPlan([str(path)] + [a for a in args.split(" ") if a], str(game_dir), exe, str(latest or ""))


HELPER = "ShinobiNexusTranslator.exe"   # the name VPN split-tunnel rules match (see service/dmm_helper.py)


def parse_helper_output(stdout: bytes) -> LaunchPlan:
    """Read the helper's one JSON line; anything unexpected means 'use the official launch'."""
    try:
        out = json.loads(stdout.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError, UnicodeDecodeError):
        raise LaunchUnavailable("the Fast launch helper gave no answer") from None
    if not isinstance(out, dict) or not out.get("ok"):
        reason = out.get("reason") if isinstance(out, dict) else None
        raise LaunchUnavailable(str(reason or "the Fast launch helper failed"))
    argv = out.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise LaunchUnavailable("the Fast launch helper gave an unexpected answer")
    return LaunchPlan(argv, str(out.get("cwd") or ""), str(out.get("exe") or ""), str(out.get("version") or ""))


def plan_launch_isolated(game_dir: Path, timeout=45) -> LaunchPlan:
    """plan_launch() run by the helper exe, so a VPN split tunnel can catch only that request.
    From source (no helper exe) it runs in this process."""
    import subprocess
    import sys
    helper = Path(sys.executable).with_name(HELPER)
    if not getattr(sys, "frozen", False) or not helper.exists() or helper.resolve() == Path(sys.executable).resolve():
        return plan_launch(game_dir)
    try:
        r = subprocess.run([str(helper), "--fast-launch-plan", str(game_dir or "")], stdin=subprocess.DEVNULL,
                           capture_output=True,
                           timeout=timeout, creationflags=0x08000000)   # CREATE_NO_WINDOW
    except subprocess.TimeoutExpired:
        raise LaunchUnavailable("DMM's launch server didn't answer in time") from None
    except OSError:
        raise LaunchUnavailable("the Fast launch helper couldn't start") from None
    return parse_helper_output(r.stdout)


def plan_launch(game_dir: Path, timeout=20) -> LaunchPlan:
    """Return the silent-launch plan, or raise LaunchUnavailable with a reason the user can read."""
    cnf_dir, installed_version = installed_game()
    if cnf_dir is None:
        raise LaunchUnavailable("Shinobi NEXUS isn't installed through DMM Game Player on this PC")
    game_dir = Path(game_dir or cnf_dir)
    token = access_token()
    version = client_version()
    headers = {"actauth": token, "Client-App": "DMMGamePlayer5", "Client-Version": version,
               "User-Agent": f"DMMGamePlayer5-Win/{version} Electron/34.3.0", "Accept-Language": "ja",
               "Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "empty"}
    body = {"product_id": PRODUCT, "game_type": "GCL", "game_os": "win", "launch_type": "LIB", **device_params()}
    try:
        r = requests.post(LAUNCH_CL, headers=headers, json=body, cookies={"age_check_done": "0"},
                          timeout=timeout)   # certificate verification stays on
    except requests.exceptions.SSLError:
        raise LaunchUnavailable("DMM's server certificate could not be verified") from None
    except requests.RequestException:
        raise LaunchUnavailable("DMM's launch server isn't reachable") from None
    try:
        value = r.json()
    except ValueError:
        raise LaunchUnavailable(f"DMM's launch server answered HTTP {r.status_code}") from None
    return check_response(value, game_dir, installed_version, is_admin())
