"""
Minimal VK API + LongPoll transport for the official-app token.

The primary path mimics Android VK 8.205 (61462): POST form calls with
``v=5.291``, ``Authorization: Bearer``, official ``User-Agent``,
``X-VK-Android-Client`` and ``device_id``/``lang``; LongPoll credentials come
from ``messages.getDiff`` (LP v21) and ``a_check`` is a POST form to
``server_lp``. The legacy ``messages.getLongPollServer`` + GET ``a_check`` v2
path remains as a fallback. The access token is never logged.
"""

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, Optional

from .config import (
    DIFF_CONVERSATIONS_LIMIT,
    DIFF_COUNTER_FILTERS,
    DIFF_EVENTS,
    DIFF_EXTENDED_FILTERS,
    DIFF_LP_VERSION,
    DIFF_NESTED_LIMIT,
    DIFF_POLL_MODE,
    DIFF_POLL_VERSION,
    DIFF_SUPPORTED_TYPES,
    LP_VERSION,
    POLL_MODE,
    POLL_WAIT_SEC,
    REFRESH_API_VERSION,
    REQUEST_TIMEOUT_SEC,
    VK_API_VERSION,
    get_client_agent,
    get_device_id,
    get_external_device_id,
    get_lang,
    get_user_agent,
)


class VKError(Exception):
    """VK API error payload (error_code / error_msg)."""

    def __init__(self, code: int, msg: str):
        super().__init__(f"VK error {code}: {msg}")
        self.code = code
        self.msg = msg


class VKAuthError(VKError):
    pass


def build_poll_params(key: str, ts: Any, wait: int = POLL_WAIT_SEC,
                      mode: int = POLL_MODE, version: int = LP_VERSION) -> Dict[str, str]:
    """Query params for one a_check iteration (no token involved)."""
    return {
        "act": "a_check",
        "key": key,
        "ts": str(ts),
        "wait": str(wait),
        "mode": str(mode),
        "version": str(version),
    }


def build_diff_poll_params(key: str, ts: Any, wait: int = POLL_WAIT_SEC,
                           mode: int = DIFF_POLL_MODE,
                           version: int = DIFF_POLL_VERSION) -> Dict[str, str]:
    """POST form params for official-style a_check (LP v21, mode 746)."""
    return {
        "act": "a_check",
        "key": key,
        "ts": str(ts),
        "wait": str(wait),
        "mode": str(mode),
        "version": str(version),
    }


def _host_of(server: str) -> str:
    value = server or ""
    for scheme in ("https://", "http://"):
        if value.startswith(scheme):
            value = value[len(scheme):]
            break
    return value.split("/")[0].split("?")[0]


class VkMobileApi:
    def __init__(self, token: str, proxy: Optional[str] = None, timeout: int = 30):
        self._token = token
        self.timeout = timeout
        self._opener = self._build_opener(proxy)
        self._users_cache: Dict[int, str] = {}
        self._chats_cache: Dict[int, str] = {}

    @staticmethod
    def _build_opener(proxy: Optional[str]):
        if proxy:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            return urllib.request.build_opener(handler)
        return urllib.request.build_opener()

    def __repr__(self) -> str:  # never leak the token
        return f"VkMobileApi(token=***, proxy={'set' if self._opener else 'none'})"

    def update_token(self, token: str) -> None:
        self._token = token

    def _api_headers(self, include_auth: bool = True,
                     accept: str = "image/webp") -> Dict[str, str]:
        """Headers matching the official Android 8.205 API calls."""
        headers = {
            "Accept": accept,
            "User-Agent": get_user_agent(),
            "X-VK-Android-Client": "new",
        }
        client_agent = get_client_agent()
        if client_agent:
            headers["Client-Agent"] = client_agent
        if include_auth and self._token:
            headers["Authorization"] = "Bearer " + self._token
        return headers

    def _common_form(self, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        form = dict(params or {})
        form.setdefault("v", VK_API_VERSION)
        form.setdefault("lang", get_lang())
        form.setdefault("https", "1")
        device_id = get_device_id()
        if device_id:
            form.setdefault("device_id", device_id)
        return form

    def _get_json(self, url: str, timeout: int) -> Dict[str, Any]:
        """Legacy GET helper (old-style a_check fallback only)."""
        headers = {
            "Accept": "application/json",
            "User-Agent": get_user_agent(),
        }
        req = urllib.request.Request(url, headers=headers)
        with self._opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post_form_json(self, url: str, form: Dict[str, Any], timeout: int) -> Dict[str, Any]:
        """POST x-www-form-urlencoded JSON helper.

        Method calls carry Authorization: Bearer; refresh (expired token) and
        LongPoll server_lp calls intentionally do not.
        """
        include_auth = ("/method/" in url) and ("auth.refreshTokens" not in url)
        headers = self._api_headers(include_auth=include_auth)
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
        req = urllib.request.Request(
            url,
            data=urllib.parse.urlencode(form).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with self._opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def refresh_access_token(self, exchange_token: str, client_id: int,
                             client_secret: str) -> Dict[str, Any]:
        """Obtain a fresh access token via auth.refreshTokens (no emulator).

        Must send exchange_tokens as the raw token string, not a JSON array:
        a JSON-encoded value is rejected with "Exchange token is invalid".
        Returns {"token": str, "expires_in": int}; token is never logged.
        """
        form = {
            "client_id": str(client_id),
            "client_secret": client_secret,
            "exchange_tokens": exchange_token,
            "active_index": "0",
            "scope": "all",
            "initiator": "expired_token",
            "v": REFRESH_API_VERSION,
            "lang": get_lang(),
            "https": "1",
        }
        device_id = get_device_id()
        if device_id:
            form["device_id"] = device_id
        external_device_id = get_external_device_id()
        if external_device_id:
            form["external_device_id"] = external_device_id
        payload = self._post_form_json(
            "https://api.vk.ru/method/auth.refreshTokens",
            form,
            self.timeout,
        )
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            raise VKError(int(err.get("error_code", 0)), str(err.get("error_msg", "")))
        resp = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(resp, dict):
            raise VKError(0, "auth.refreshTokens returned no response")
        errors = resp.get("errors") or []
        success = resp.get("success") or []
        if not success:
            if errors and isinstance(errors[0], dict):
                raise VKError(
                    int(errors[0].get("code", 0)),
                    "auth.refreshTokens: " + str(errors[0].get("description", "")),
                )
            raise VKError(0, "auth.refreshTokens: empty response")
        item = success[0] if isinstance(success[0], dict) else {}
        access = item.get("access_token") or {}
        token = str(access.get("token", "")).strip()
        if not token:
            raise VKError(0, "auth.refreshTokens returned no access_token")
        try:
            expires_in = int(access.get("expires_in", 0) or 0)
        except (TypeError, ValueError):
            expires_in = 0
        return {"token": token, "expires_in": expires_in}

    def call(self, method: str, params: Optional[Dict[str, Any]] = None,
             timeout: Optional[int] = None) -> Any:
        form = self._common_form(params)
        url = "https://api.vk.ru/method/" + method
        data = self._post_form_json(url, form, timeout or self.timeout)
        if isinstance(data, dict) and "error" in data:
            err = data["error"]
            code = int(err.get("error_code", 0))
            msg = str(err.get("error_msg", ""))
            if code in (5, 18, 1117):
                # 5: authorization failed / expired; 18: blocked; 1117: access token expired.
                raise VKAuthError(code, msg)
            raise VKError(code, msg)
        return data.get("response") if isinstance(data, dict) else data

    def check_token(self) -> bool:
        try:
            self.call("utils.getServerTime")
            return True
        except Exception:
            return False

    def get_long_poll_server(self) -> Dict[str, Any]:
        """Legacy fallback: {server, key, ts, pts} via getLongPollServer."""
        resp = self.call(
            "messages.getLongPollServer",
            {"need_pts": 1, "lp_version": LP_VERSION},
        )
        if not isinstance(resp, dict) or "server" not in resp or "key" not in resp:
            raise VKError(0, "getLongPollServer returned no server/key")
        out = dict(resp)
        out["transport"] = "legacy"
        return out

    def get_diff_credentials(self) -> Dict[str, Any]:
        """Official path: messages.getDiff -> {server, key, ts, transport}."""
        params = {
            "lp_version": str(DIFF_LP_VERSION),
            "supported_events": DIFF_EVENTS,
            "nested_limit": DIFF_NESTED_LIMIT,
            "conversations_limit": DIFF_CONVERSATIONS_LIMIT,
            "supported_types": DIFF_SUPPORTED_TYPES,
            "more_last_msgs": json.dumps({"max": 30}, separators=(",", ":")),
            "extended_filters": DIFF_EXTENDED_FILTERS,
            "counter_filters": DIFF_COUNTER_FILTERS,
            "contacts_last_update": str(int(time.time())),
        }
        resp = self.call("messages.getDiff", params)
        if not isinstance(resp, dict):
            raise VKError(0, "getDiff returned no response")
        if resp.get("lp_server_unavailable") is True:
            raise VKError(0, "getDiff: lp_server_unavailable")
        creds = resp.get("credentials")
        if not isinstance(creds, dict):
            creds = resp
        server = str(creds.get("server_lp") or creds.get("server") or "")
        key = str(creds.get("key") or "")
        if not server or not key:
            raise VKError(0, "getDiff returned no credentials key/server_lp")
        return {
            "server": server,
            "key": key,
            "ts": creds.get("ts", resp.get("ts", "")),
            "transport": "diff",
        }

    def get_long_poll_credentials(self) -> Dict[str, Any]:
        """Try official getDiff/LP v21 first, fall back to legacy getLongPollServer."""
        try:
            return self.get_diff_credentials()
        except VKAuthError:
            raise
        except Exception:
            return self.get_long_poll_server()

    @staticmethod
    def poll_url(server: str, key: str, ts: Any, wait: int = POLL_WAIT_SEC,
                 mode: int = POLL_MODE, version: int = LP_VERSION) -> str:
        base = server if server.startswith("http") else "https://" + server
        return base + "?" + urllib.parse.urlencode(
            build_poll_params(key, ts, wait=wait, mode=mode, version=version)
        )

    def poll_once(self, server: str, key: str, ts: Any,
                  wait: int = POLL_WAIT_SEC, timeout: int = REQUEST_TIMEOUT_SEC,
                  transport: str = "legacy") -> Dict[str, Any]:
        """One a_check iteration. Returns the raw payload dict (ts/updates/failed)."""
        base = server if server.startswith("http") else "https://" + server
        if transport == "diff":
            form = build_diff_poll_params(key, ts, wait=wait)
            return self._post_form_json(base, form, timeout)
        return self._get_json(self.poll_url(base, key, ts, wait=wait), timeout)

    # -- name resolution with caching -------------------------------------

    def resolve_users(self, user_ids: Iterable[int]) -> Dict[int, str]:
        wanted = [int(u) for u in user_ids if int(u) not in self._users_cache]
        if wanted:
            try:
                # Display names only: force Russian regardless of the device
                # language used for transport-matching API calls (VK_LANG).
                resp = self.call(
                    "users.get",
                    {
                        "user_ids": ",".join(str(u) for u in wanted),
                        "fields": "first_name,last_name",
                        "lang": "ru",
                    },
                )
                for item in resp or []:
                    uid = int(item.get("id", 0))
                    name = " ".join(
                        p for p in (item.get("first_name", ""), item.get("last_name", "")) if p
                    ).strip()
                    if uid and name:
                        self._users_cache[uid] = name
            except Exception:
                pass
        return {int(u): self._users_cache.get(int(u), f"id{int(u)}") for u in user_ids}

    def resolve_conversation_title(self, peer_id: int) -> str:
        if peer_id in self._chats_cache:
            return self._chats_cache[peer_id]
        # Fallback uses the chat offset (peer_id - 2_000_000_000), not the raw id.
        title = f"Беседа {int(peer_id) - 2000000000}"
        try:
            # Singular getConversationById fails for app tokens (VK error 3);
            # the plural variant returns items[0].chat_settings.title.
            resp = self.call(
                "messages.getConversationsById", {"peer_ids": str(peer_id), "lang": "ru"}
            )
            items = resp.get("items") if isinstance(resp, dict) else None
            if items:
                chat_title = (items[0].get("chat_settings") or {}).get("title") or ""
                if chat_title:
                    title = str(chat_title)
                    self._chats_cache[peer_id] = title
        except Exception:
            pass
        return title  # fallback intentionally not cached: retry on next message

    def incoming_read_watermark(self, peer_id: int) -> Optional[int]:
        """Conversation message id of the last incoming message already read.

        ``in_read_cmid`` from ``messages.getConversationsById`` matches the
        event message id (LP v21 ``10004`` / conversation message id): an
        event with ``message_id <= in_read_cmid`` was already read elsewhere.
        ``in_read`` is a different global id space and must not be compared
        with event ids. Returns None when unknown (API error / missing field)
        — callers fail open.
        """
        try:
            resp = self.call("messages.getConversationsById", {"peer_ids": str(peer_id)})
            items = resp.get("items") if isinstance(resp, dict) else None
            if items:
                value = items[0].get("in_read_cmid")
                if value is None:
                    value = items[0].get("in_read")
                return int(value) if value is not None else None
        except Exception:
            return None
        return None


def server_host(server: str) -> str:
    """Public helper for logging: host part of a longpoll server value only."""
    return _host_of(server)
