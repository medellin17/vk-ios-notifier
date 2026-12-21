"""
Configuration for the VK Mobile (app-token) LongPoll client.

Token sources, in priority order:
1. Environment variable ``VK_APP_TOKEN`` (or ``VK_ACCESS_TOKEN``).
2. ``.env`` keys ``VK_APP_TOKEN`` / ``VK_ACCESS_TOKEN``.
3. Official-app ``account.json`` (``accessToken.S``), path from
   ``VK_ACCOUNT_JSON`` or the default research-lab location.

The token value is never logged anywhere in this package.
"""

import json
import os
from pathlib import Path
from typing import Optional

MODULE_DIR = Path(__file__).resolve().parent
BASE_DIR = MODULE_DIR.parent

CACHE_FILE = MODULE_DIR / "seen_cache.json"
DEFAULT_ACCOUNT_JSON = (
    BASE_DIR / "research" / "android-vk" / "work" / "private-pull" / "account.json"
)

# Official Android 8.205 (61462) API contract, confirmed by static analysis
# and live capture on a test account. Keep legacy LP v2 constants for the
# fallback path (messages.getLongPollServer + GET a_check).
VK_API_VERSION = "5.291"
REFRESH_API_VERSION = "5.291"
DEFAULT_APP_CLIENT_ID = 2274003
APP_CLIENT_SECRET_ENV = "VK_CLIENT_SECRET"
EXCHANGE_TOKEN_ENV = "VK_EXCHANGE_TOKEN"
# getDiff / LongPoll v21 (official IM path).
DIFF_LP_VERSION = 21
DIFF_POLL_MODE = 746
DIFF_POLL_VERSION = 21
DIFF_EVENTS = "2,4,5,6,7,18,20,21"
DIFF_SUPPORTED_TYPES = "channels,business,personal,managed_groups"
DIFF_NESTED_LIMIT = "2"
DIFF_CONVERSATIONS_LIMIT = "20"
# getDiff returns response.credentials only when these filters and
# contacts_last_update are present (verified live 2026-12-22).
DIFF_EXTENDED_FILTERS = (
    "counters,folders,folders_with_peers,messages,server_version,"
    "credentials,server_time,changed_objects"
)
DIFF_COUNTER_FILTERS = (
    "messages,messages_unread_unmuted,messages_archive,"
    "messages_archive_unread,messages_archive_unread_unmuted,"
    "messages_archive_mentions_count,message_requests,messages_folders,"
    "business_notify,business_notify_all"
)
# Captured live from VKAndroidApp/8.205-61462 on the test AVD. Override with
# VK_USER_AGENT / VK_LANG / VK_DEVICE_ID to match the device that owns the token.
DEFAULT_USER_AGENT = (
    "VKAndroidApp/8.205-61462 (Android 15; SDK 35; arm64-v8a; "
    "Google sdk_gphone64_x86_64; en; 2400x1080)"
)
DEFAULT_LANG = "en"
# Legacy getLongPollServer / a_check v2 fallback.
LP_VERSION = 2
LONGPOLL_VERSION = 2
POLL_WAIT_SEC = 25
POLL_MODE = 2
REQUEST_TIMEOUT_SEC = 95
# Proactive LongPoll credential refresh interval. Keys normally live ~60 min
# (hourly failed=2/3), but late delivery batches were observed 44-52 min into
# key life; refreshing every 10 min tests that hypothesis.
CREDENTIAL_REFRESH_SEC = 600
# Grace window from the message timestamp before pushing: the official app
# often marks a message read a few seconds after we receive the longpoll
# event (we are faster than the phone), so re-check in_read at window end
# and push only if still unread.
PUSH_GRACE_SEC = 3.0

# Reuse project-wide knobs from the web longpoll client when available.
try:
    from longpoll_client.config import (  # noqa: E402
        EDIT_SIMILARITY_THRESHOLD,
        EDIT_SUPPRESSION_WINDOW_SEC,
        TYPING_COOLDOWN_SEC,
        get_bark_key,
        get_proxy_url,
        read_env_dict,
    )
except Exception:  # standalone fallback: read BASE_DIR/.env directly
    EDIT_SIMILARITY_THRESHOLD = 0.80
    EDIT_SUPPRESSION_WINDOW_SEC = 25
    TYPING_COOLDOWN_SEC = 180

    def read_env_dict() -> dict:
        values: dict = {}
        env_file = BASE_DIR / ".env"
        if env_file.is_file():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    values[k.strip()] = v.strip().strip("'\"")
            except Exception:
                pass
        return values

    def get_bark_key() -> str:
        key = os.getenv("BARK_KEY", "").strip()
        return key or read_env_dict().get("BARK_KEY", "").strip()

    def get_proxy_url() -> Optional[str]:
        proxy = os.getenv("VK_PROXY", "").strip() or read_env_dict().get("VK_PROXY", "").strip()
        return proxy or None


def get_skip_muted() -> bool:
    """VK_SKIP_MUTED: suppress pushes from muted chats (default: off = notify)."""
    for raw in (os.getenv("VK_SKIP_MUTED", ""), str(read_env_dict().get("VK_SKIP_MUTED", ""))):
        value = raw.strip().lower()
        if value:
            return value in ("1", "true", "yes", "on")
    return False


def _token_from_account_json(path: Path) -> Optional[str]:
    """Extract ``accessToken`` from an official-app account.json payload.

    Supported shapes: ``{"accessToken": {"S": "<token>"}}`` (VK app prefs
    serializer) and plain ``{"accessToken": "<token>"}``.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("accessToken")
    if isinstance(value, dict):
        value = value.get("S")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def get_account_json_path() -> Path:
    env_path = os.getenv("VK_ACCOUNT_JSON", "").strip()
    if not env_path:
        env_path = read_env_dict().get("VK_ACCOUNT_JSON", "").strip()
    if env_path:
        path = Path(env_path).expanduser()
        return path if path.is_absolute() else BASE_DIR / path
    return DEFAULT_ACCOUNT_JSON


def get_app_token() -> Optional[str]:
    """Resolve the official-app access token from env/.env/account.json."""
    for var in ("VK_APP_TOKEN", "VK_ACCESS_TOKEN"):
        token = os.getenv(var, "").strip()
        if token:
            return token
    env = read_env_dict()
    for var in ("VK_APP_TOKEN", "VK_ACCESS_TOKEN"):
        token = str(env.get(var, "")).strip()
        if token:
            return token
    return _token_from_account_json(get_account_json_path())


def _get_setting(name: str) -> str:
    return os.getenv(name, "").strip() or str(read_env_dict().get(name, "")).strip()


def get_exchange_token() -> Optional[str]:
    """Long-lived exchange token for auth.refreshTokens (never logged)."""
    return _get_setting(EXCHANGE_TOKEN_ENV) or None


def get_client_secret() -> Optional[str]:
    """VK Android app api_secret for auth.refreshTokens (never logged)."""
    return _get_setting(APP_CLIENT_SECRET_ENV) or None


def get_client_id() -> int:
    raw = _get_setting("VK_CLIENT_ID")
    try:
        return int(raw) if raw else DEFAULT_APP_CLIENT_ID
    except ValueError:
        return DEFAULT_APP_CLIENT_ID


def get_user_agent() -> str:
    """Official Android app User-Agent (override: VK_USER_AGENT)."""
    return _get_setting("VK_USER_AGENT") or DEFAULT_USER_AGENT


def get_device_id() -> Optional[str]:
    """Device id from the official app install (override: VK_DEVICE_ID)."""
    return _get_setting("VK_DEVICE_ID") or None


def get_lang() -> str:
    """API language matching the device locale (override: VK_LANG)."""
    return _get_setting("VK_LANG") or DEFAULT_LANG


def get_client_agent() -> Optional[str]:
    """Optional Client-Agent header captured from the official app."""
    return _get_setting("VK_CLIENT_AGENT") or None


def get_external_device_id() -> Optional[str]:
    """Optional external_device_id for auth.refreshTokens."""
    return _get_setting("VK_EXTERNAL_DEVICE_ID") or None


def persist_app_token(token: str, env_file: Optional[Path] = None) -> bool:
    """Atomically write VK_APP_TOKEN into .env (0600); returns False on failure.

    The token value is never logged. Existing unrelated lines are preserved.
    """
    path = env_file or (BASE_DIR / ".env")
    if not path.is_file():
        return False
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        out = []
        found = False
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in ("VK_APP_TOKEN", "VK_ACCESS_TOKEN"):
                if not found:
                    out.append("VK_APP_TOKEN=" + token)
                    found = True
                continue
            out.append(line)
        if not found:
            out.append("VK_APP_TOKEN=" + token)
        tmp_path.write_text("\n".join(out) + "\n", encoding="utf-8")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        return True
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def load_seen_cache() -> dict:
    """Load per-peer dedup state: {peer_id: {"msg_id": int, "snippet": str}}."""
    if CACHE_FILE.is_file():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_seen_cache(cache: dict) -> bool:
    try:
        CACHE_FILE.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return True
    except Exception:
        return False
