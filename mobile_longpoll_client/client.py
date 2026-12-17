"""
Minimal VK API + LongPoll transport for the official-app token.

Only the calls the notifier needs are implemented:
``utils.getServerTime`` (health check), ``messages.getLongPollServer``
and the ``a_check`` longpoll itself, plus name resolution helpers.
The access token is never logged.
"""

import json
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, Optional

from .config import (
    LP_VERSION,
    POLL_MODE,
    POLL_WAIT_SEC,
    REFRESH_API_VERSION,
    REQUEST_TIMEOUT_SEC,
    VK_API_VERSION,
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

    def _get_json(self, url: str, timeout: int) -> Dict[str, Any]:
        req = urllib.request.Request(
            url, headers={"Accept": "application/json", "User-Agent": "vk-notifier/1.0"}
        )
        with self._opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post_form_json(self, url: str, form: Dict[str, Any], timeout: int) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=urllib.parse.urlencode(form).encode("utf-8"),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "vk-notifier/1.0",
            },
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
        payload = self._post_form_json(
            "https://api.vk.ru/method/auth.refreshTokens",
            {
                "client_id": str(client_id),
                "client_secret": client_secret,
                "exchange_tokens": exchange_token,
                "active_index": "0",
                "scope": "all",
                "initiator": "expired_token",
                "v": REFRESH_API_VERSION,
            },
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
        query = dict(params or {})
        query["access_token"] = self._token
        query.setdefault("v", VK_API_VERSION)
        url = "https://api.vk.ru/method/" + method + "?" + urllib.parse.urlencode(query)
        data = self._get_json(url, timeout or self.timeout)
        if isinstance(data, dict) and "error" in data:
            err = data["error"]
            code = int(err.get("error_code", 0))
            msg = str(err.get("error_msg", ""))
            if code == 5:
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
        """Return {server, key, ts, pts} for the a_check loop."""
        resp = self.call(
            "messages.getLongPollServer",
            {"need_pts": 1, "lp_version": LP_VERSION},
        )
        if not isinstance(resp, dict) or "server" not in resp or "key" not in resp:
            raise VKError(0, "getLongPollServer returned no server/key")
        return resp

    @staticmethod
    def poll_url(server: str, key: str, ts: Any, wait: int = POLL_WAIT_SEC,
                 mode: int = POLL_MODE, version: int = LP_VERSION) -> str:
        base = server if server.startswith("http") else "https://" + server
        return base + "?" + urllib.parse.urlencode(
            build_poll_params(key, ts, wait=wait, mode=mode, version=version)
        )

    def poll_once(self, server: str, key: str, ts: Any,
                  wait: int = POLL_WAIT_SEC, timeout: int = REQUEST_TIMEOUT_SEC) -> Dict[str, Any]:
        """One a_check iteration. Returns the raw payload dict (ts/updates/failed)."""
        url = self.poll_url(server, key, ts, wait=wait)
        return self._get_json(url, timeout)

    # -- name resolution with caching -------------------------------------

    def resolve_users(self, user_ids: Iterable[int]) -> Dict[int, str]:
        wanted = [int(u) for u in user_ids if int(u) not in self._users_cache]
        if wanted:
            try:
                resp = self.call(
                    "users.get",
                    {"user_ids": ",".join(str(u) for u in wanted), "fields": "first_name"},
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
            resp = self.call("messages.getConversationsById", {"peer_ids": str(peer_id)})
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
        """Global id of the last incoming message already read in this peer.

        ``in_read`` from ``messages.getConversationsById`` is the global
        message id up to which incoming messages are read: an event with
        ``message_id <= in_read`` was already read elsewhere. Returns None
        when unknown (API error / missing field) — callers fail open.
        """
        try:
            resp = self.call("messages.getConversationsById", {"peer_ids": str(peer_id)})
            items = resp.get("items") if isinstance(resp, dict) else None
            if items:
                value = items[0].get("in_read")
                return int(value) if value is not None else None
        except Exception:
            return None
        return None


def server_host(server: str) -> str:
    """Public helper for logging: host part of a longpoll server value only."""
    return _host_of(server)
