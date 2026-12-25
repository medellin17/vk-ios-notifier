"""
Mobile-token VK LongPoll notifier daemon (no browser, no emulator at runtime).

Flow: official-app token -> messages.getDiff (LP v21) -> POST a_check to
server_lp -> Bark pushes. Falls back to messages.getLongPollServer + GET
a_check v2 when getDiff is unavailable. Token values are never logged.
"""

import argparse
import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

from .client import VkMobileApi, VKError, VKAuthError, server_host
from .config import (
    CREDENTIAL_REFRESH_SEC,
    POLL_WAIT_SEC,
    PUSH_GRACE_SEC,
    get_app_token,
    get_bark_key,
    get_client_id,
    get_client_secret,
    get_exchange_token,
    get_proxy_url,
    get_skip_muted,
    load_seen_cache,
    persist_app_token,
    save_seen_cache,
)
from .parsing import (
    attachment_label,
    is_minor_edit,
    normalize_text,
    parse_message_update,
    parse_muted_peers,
    parse_typing_update,
)

try:
    from .config import TYPING_COOLDOWN_SEC
except Exception:  # pragma: no cover
    TYPING_COOLDOWN_SEC = 180

ENABLE_TYPING_NOTIFICATIONS = False  # mirrors longpoll_client default
MUTE_REFRESH_SEC = 600  # re-read muted chats every 10 min (only with VK_SKIP_MUTED=1)
# Backoff for repeated VK auth errors (e.g. frozen account: refresh succeeds
# but returns a token VK still rejects). Stop and alert instead of tight-looping.
AUTH_BACKOFF_BASE_SEC = 5
AUTH_BACKOFF_MAX_SEC = 300
AUTH_MAX_CONSECUTIVE_FAILURES = 3

logger = logging.getLogger("vk_mobile_longpoll.daemon")
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")

_FREEZE_HINTS = (
    "banned",
    "deactivated",
    "user is blocked",
    "user was blocked",
    "account is blocked",
    "account was blocked",
    "profile is blocked",
    "frozen",
    "заморож",
    "user is deleted",
    "user was deleted",
)


def is_account_freeze_error(code, msg: str) -> bool:
    """VK error 18 or an explicit banned/deactivated/frozen message."""
    if int(code or 0) == 18:
        return True
    low = str(msg or "").lower()
    return any(hint in low for hint in _FREEZE_HINTS)


def _bark_base_url() -> str:
    url = os.getenv("BARK_SERVER", "").strip()
    return url.rstrip("/") if url else "https://api.day.app"


def send_bark_push(bark_key: str, title: str, body: str, url: str = "https://vk.ru/im") -> bool:
    if not bark_key:
        logger.warning("BARK_KEY не задан, пуш пропущен.")
        return False
    payload = {
        "title": title,
        "body": body or "[Новое сообщение ВКонтакте]",
        "group": "VK",
        "icon": "https://vk.com/images/svg_icons/ic_head_logo.svg",
        "url": url,
        "sound": "calypso",
        "level": "timeSensitive",
    }
    req = urllib.request.Request(
        f"{_bark_base_url()}/{bark_key}/",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status == 200:
                logger.info("Bark Push отправлен: %s | %s", title, body)
                return True
            logger.warning("Ошибка ответа Bark API: HTTP %s", resp.status)
    except Exception as e:  # logging the exception type only, no secrets inside
        logger.error("Сбой отправки Bark Push: %s", type(e).__name__)
    return False


def oldest_message_age(updates: list, receipt_time: float) -> Optional[float]:
    """Age (sec) of the oldest type-4 message in a poll batch at receipt.

    Numbers/shapes only — used for the [POLL] diagnostic line to tell VK-side
    batch holding (batch arrives already old) from local queueing.
    """
    ages = []
    for update in updates or []:
        if isinstance(update, list) and len(update) > 4 and update[0] == 4:
            try:
                ages.append(receipt_time - int(update[4]))
            except Exception:
                continue
    return max(ages) if ages else None


class MobileLongPollDaemon:
    def __init__(self):
        self.bark_key = get_bark_key()
        self.proxy = get_proxy_url()
        self.api: Optional[VkMobileApi] = None
        self.seen: Dict[str, Dict[str, Any]] = load_seen_cache()
        self.last_typing_time: Dict[str, float] = {}
        self.last_push_time: Dict[str, float] = {}
        self.is_running = True
        self.skip_muted = get_skip_muted()
        self.muted_peers: set = set()
        self.muted_at = 0.0

    def _refresh_muted(self, force: bool = False) -> None:
        """Refresh muted peers from messages.getConversations (only when VK_SKIP_MUTED=1)."""
        if not getattr(self, "skip_muted", False) or self.api is None:
            return
        if not force and time.time() - getattr(self, "muted_at", 0.0) < MUTE_REFRESH_SEC:
            return
        try:
            resp = self.api.call("messages.getConversations", {"count": 200, "filter": "all"})
            self.muted_peers = parse_muted_peers(resp, time.time())
            self.muted_at = time.time()
        except Exception as exc:  # fail-open: keep the previous set / not muted
            logger.info("mute refresh failed: %s", type(exc).__name__)

    def _is_peer_muted(self, peer_id: int) -> bool:
        if not getattr(self, "skip_muted", False):
            return False
        return peer_id in getattr(self, "muted_peers", ())

    def _reload_token(self) -> bool:
        token = get_app_token()
        if not token:
            logger.error("Токен официального приложения не найден (VK_APP_TOKEN / account.json).")
            return False
        if self.api is None:
            self.api = VkMobileApi(token=token, proxy=self.proxy)
        else:
            self.api.update_token(token)
        return True

    def _refresh_token_via_exchange(self) -> bool:
        """Refresh access_token via auth.refreshTokens when VK returns error 5."""
        exchange_token = get_exchange_token()
        client_secret = get_client_secret()
        if not exchange_token or not client_secret or self.api is None:
            return False
        try:
            result = self.api.refresh_access_token(
                exchange_token, get_client_id(), client_secret
            )
        except VKError as e:
            if is_account_freeze_error(e.code, e.msg):
                text = (
                    f"VK отклонил обновление токена (ошибка {e.code}: "
                    f"{e.msg[:160]}). Похоже, аккаунт заморожен или заблокирован. "
                    "Уведомления остановлены: разблокируйте страницу VK и войдите заново."
                )
                logger.error(text)
                send_bark_push(self.bark_key, "VK: аккаунт заморожен", text)
                raise SystemExit(1)
            logger.warning(
                "auth.refreshTokens ошибка VK %s: %s", e.code, e.msg[:160]
            )
            return False
        except Exception as e:
            logger.warning("auth.refreshTokens сбой: %s", type(e).__name__)
            return False
        token = result["token"]
        self.api.update_token(token)
        saved = persist_app_token(token)
        logger.info(
            "Access token обновлён через auth.refreshTokens (len=%d expires_in=%ds saved_to_env=%s)",
            len(token), int(result.get("expires_in", 0)), saved,
        )
        return True

    def handle_message(self, event: Dict[str, Any]) -> None:
        if event["is_outbox"]:
            return
        t_entry = time.time()  # handler receipt time, for [TIMING] diagnostics
        peer_id = int(event["peer_id"])
        peer_key = str(peer_id)
        body = normalize_text(event["text"] or "") or attachment_label(
            event["extra_data"], event["attachments"]
        )
        if not body:
            return
        if self._is_peer_muted(peer_id):
            logger.info("[МУТ] пуш подавлен peer_id=%d", peer_id)
            return

        is_chat = peer_id > 2000000000
        author_name = "Собеседник"
        if is_chat:
            title_peer = (
                self.api.resolve_conversation_title(peer_id)
                if self.api
                else f"Беседа {peer_id - 2000000000}"
            )
            from_raw = event["extra_data"].get("from")
            if from_raw:
                try:
                    uid = int(from_raw)
                    author_name = self.api.resolve_users([uid]).get(uid, f"id{uid}") if self.api else f"id{uid}"
                except Exception:
                    author_name = f"id{from_raw}"
            title = f"VK: {title_peer}"
            snippet = f"{author_name}: {body}"
        else:
            if peer_id > 0 and self.api:
                author_name = self.api.resolve_users([peer_id]).get(peer_id, f"id{peer_id}")
                title = f"VK: {author_name}"
            elif peer_id < 0:
                title = f"VK: Сообщество {-peer_id}"
            else:
                title = "VK: Сообщение"
            snippet = body

        resolve_sec = time.time() - t_entry
        read_state = "-"  # "-" unknown, "0" checked still unread, "1" already read

        def log_timing(
            bark_sec: Optional[float] = None, ok: Optional[bool] = None, wait_sec: float = 0.0
        ) -> None:
            # Numbers only: no message text, names, or peer ids in this line.
            vk_age = t_entry - int(event.get("timestamp") or 0)
            bark_part = f"bark={bark_sec:.2f}s" if bark_sec is not None else "bark=na"
            ok_part = f" ok={bool(ok)}" if ok is not None else ""
            logger.info(
                "[TIMING] vk_age=%.1fs resolve=%.2fs %s%s rchk=%s wait=%.1fs",
                vk_age, resolve_sec, bark_part, ok_part, read_state, wait_sec,
            )

        def message_already_read(force: bool = False) -> bool:
            # Suppress pushes for messages the user already read in another
            # client by the time we process the event (longpoll delivery can
            # lag). Fail open: unknown watermark -> push as before.
            nonlocal read_state
            if force or read_state == "-":
                wm = self.api.incoming_read_watermark(peer_id) if self.api else None
                if wm is not None:
                    read_state = "1" if int(event["message_id"]) <= wm else "0"
            return read_state == "1"

        snippet_norm = normalize_text(snippet)
        old = self.seen.get(peer_key) or {}
        old_norm = normalize_text(str(old.get("snippet", "")))
        now = time.time()
        push_url = f"https://vk.ru/im?sel={peer_id}"

        def push_or_skip_read() -> None:
            if message_already_read():
                logger.info("[ПРОЧИТАНО] %s (пуш подавлен: уже прочитано)", title)
                log_timing()
                return
            # The official app often marks the message read a few seconds
            # after our check (we receive the event faster than the phone).
            # Hold the push until PUSH_GRACE_SEC past the message timestamp,
            # then re-check: push only if still unread. Runs in a thread so
            # the poll loop is never blocked by the grace sleep.
            wait_sec = max(
                0.0, PUSH_GRACE_SEC - (time.time() - int(event.get("timestamp") or 0))
            )

            def delayed_push() -> None:
                try:
                    if wait_sec > 0:
                        time.sleep(wait_sec)
                    if message_already_read(force=True):
                        logger.info("[ПРОЧИТАНО] %s (пуш подавлен после ожидания)", title)
                        log_timing(wait_sec=wait_sec)
                        return
                    logger.info("[НОВОЕ ЛС] %s -> %s", title, snippet)
                    t_bark = time.time()
                    bark_ok = send_bark_push(self.bark_key, title, snippet, url=push_url)
                    log_timing(time.time() - t_bark, bark_ok, wait_sec=wait_sec)
                except Exception as e:  # keep the poll loop alive
                    logger.error("Отложенный пуш: %s", type(e).__name__)

            if wait_sec > 0:
                threading.Thread(target=delayed_push, daemon=True).start()
            else:
                delayed_push()

        if peer_key not in self.seen:
            self.seen[peer_key] = {"msg_id": event["message_id"], "snippet": snippet}
            save_seen_cache(self.seen)
            self.last_push_time[peer_key] = now
            push_or_skip_read()
        elif int(old.get("msg_id", -1)) != int(event["message_id"]):
            if now - self.last_push_time.get(peer_key, 0) < 25 and is_minor_edit(old_norm, snippet_norm):
                self.seen[peer_key] = {"msg_id": event["message_id"], "snippet": snippet}
                save_seen_cache(self.seen)
                logger.info("[ПРАВКА ОПЕЧАТКИ] %s (пуш подавлен)", title)
                log_timing()
            else:
                self.seen[peer_key] = {"msg_id": event["message_id"], "snippet": snippet}
                save_seen_cache(self.seen)
                self.last_push_time[peer_key] = now
                push_or_skip_read()
        else:
            self.seen[peer_key] = {"msg_id": event["message_id"], "snippet": snippet}
            save_seen_cache(self.seen)

    def handle_typing(self, event: Dict[str, Any]) -> None:
        if not ENABLE_TYPING_NOTIFICATIONS:
            return
        peer_key = str(event["peer_id"])
        now = time.time()
        if now - self.last_typing_time.get(peer_key, 0) < TYPING_COOLDOWN_SEC:
            return
        self.last_typing_time[peer_key] = now
        uid = int(event["user_id"])
        name = self.api.resolve_users([uid]).get(uid, f"id{uid}") if self.api else f"id{uid}"
        if event["is_chat"]:
            title = f"VK: {self.api.resolve_conversation_title(event['peer_id']) if self.api else 'Беседа'}"
            text = f"{name} печатает..."
        else:
            title, text = f"VK: {name}", "печатает..."
        logger.info("[ПЕЧАТАЕТ] %s: %s", title, text)
        send_bark_push(self.bark_key, title, text, url=f"https://vk.ru/im?sel={event['peer_id']}")

    def dispatch_updates(self, updates: list) -> None:
        for update in updates or []:
            if not isinstance(update, list) or not update:
                continue
            code = int(update[0])
            if code in (4, 10004):
                event = parse_message_update(update)
                if event:
                    self.handle_message(event)
            elif code in (61, 62, 63, 64):
                event = parse_typing_update(update)
                if event:
                    self.handle_typing(event)

    def run_loop(self) -> None:
        if not self.bark_key:
            logger.error("BARK_KEY не найден в конфигурации! Задайте его в .env")
            raise SystemExit(1)
        if not self._reload_token():
            raise SystemExit(1)
        if not self.api.check_token():
            if not self._refresh_token_via_exchange() or not self.api.check_token():
                logger.error("Токен официального приложения недействителен.")
                raise SystemExit(1)
            logger.info("Токен обновлён при старте через auth.refreshTokens.")

        server_info: Optional[Dict[str, Any]] = None
        creds_at = 0.0
        auth_failures = 0
        while self.is_running:
            try:
                if server_info is None:
                    logger.info("Запрос кредов LongPoll (messages.getDiff / fallback getLongPollServer)...")
                    server_info = self.api.get_long_poll_credentials()
                    creds_at = time.time()
                    auth_failures = 0
                    logger.info(
                        "LongPoll сервер подключен: %s transport=%s (key len=%d)",
                        server_host(str(server_info.get("server", ""))),
                        server_info.get("transport", "legacy"),
                        len(str(server_info.get("key", ""))),
                    )
                server = str(server_info["server"])
                key = str(server_info["key"])
                ts = server_info["ts"]

                while self.is_running:
                    self._refresh_muted()
                    if time.time() - creds_at >= CREDENTIAL_REFRESH_SEC:
                        logger.info(
                            "[LONGPOLL] обновление кредов по таймеру (%d мин)",
                            CREDENTIAL_REFRESH_SEC // 60,
                        )
                        server_info = None
                        break
                    poll_start = time.time()
                    data = self.api.poll_once(
                        server, key, ts, wait=POLL_WAIT_SEC,
                        transport=str(server_info.get("transport", "legacy")),
                    )
                    receipt = time.time()
                    batch_updates = data.get("updates", []) or []
                    oldest = oldest_message_age(batch_updates, receipt)
                    type_codes = [
                        str(u[0]) for u in batch_updates[:20] if isinstance(u, list) and u
                    ]
                    logger.info(
                        "[POLL] dt=%.1fs key_age=%ds failed=%s updates=%d types=%s oldest=%s",
                        receipt - poll_start,
                        int(receipt - creds_at),
                        data.get("failed"),
                        len(batch_updates),
                        ",".join(type_codes) or "-",
                        f"{oldest:.1f}s" if oldest is not None else "na",
                    )
                    failed = data.get("failed")
                    if failed is None:
                        if "ts" in data:
                            ts = data["ts"]
                            server_info["ts"] = ts
                        self.dispatch_updates(batch_updates)
                        continue
                    if failed == 1:  # stale ts -> adopt the one from the response
                        if "ts" in data:
                            ts = data["ts"]
                            server_info["ts"] = ts
                        continue
                    if failed in (2, 3):  # key expired / info lost -> fresh credentials
                        logger.info("LongPoll failed=%s: обновление кредов...", failed)
                        server_info = None
                        break
                    if failed == 4:
                        logger.error("Версия протокола LongPoll устарела (failed: 4)")
                        time.sleep(5)
                        server_info = None
                        break
                    time.sleep(1)
            except VKAuthError as e:
                server_info = None
                if is_account_freeze_error(e.code, e.msg):
                    text = (
                        f"VK отклонил токен (ошибка {e.code}: {e.msg[:160]}). "
                        "Похоже, аккаунт заморожен или заблокирован. "
                        "Уведомления остановлены: разблокируйте страницу VK и войдите заново."
                    )
                    logger.error(text)
                    send_bark_push(self.bark_key, "VK: аккаунт заморожен", text)
                    raise SystemExit(1)
                auth_failures += 1
                logger.warning(
                    "Токен отклонён (%s), попытка %d/%d.",
                    e.code, auth_failures, AUTH_MAX_CONSECUTIVE_FAILURES,
                )
                refreshed = e.code in (5, 1117) and self._refresh_token_via_exchange()
                if not refreshed:
                    logger.warning("Перечитываю токен из источника...")
                    self._reload_token()
                if auth_failures >= AUTH_MAX_CONSECUTIVE_FAILURES:
                    msg = (
                        f"VK отклоняет токен {auth_failures} раз подряд даже после "
                        "обновления — похоже на заморозку аккаунта. Уведомления "
                        "остановлены: разблокируйте страницу VK и войдите заново."
                    )
                    logger.error(msg)
                    send_bark_push(self.bark_key, "VK: аккаунт заморожен", msg)
                    raise SystemExit(1)
                delay = min(
                    AUTH_BACKOFF_MAX_SEC,
                    AUTH_BACKOFF_BASE_SEC * 2 ** (auth_failures - 1),
                )
                logger.info("Повтор через %d с.", delay)
                time.sleep(delay)
            except KeyboardInterrupt:
                raise
            except VKError as e:
                logger.error(
                    "VKError в цикле LongPoll: code=%s msg=%s. Переподключение через 5 сек...",
                    e.code, (e.msg or "")[:160],
                )
                server_info = None
                time.sleep(5)
            except Exception as e:
                logger.error("Исключение в цикле LongPoll: %s. Переподключение через 5 сек...", type(e).__name__)
                server_info = None
                time.sleep(5)


def _check() -> int:
    token = get_app_token()
    if not token:
        print("check: token not found (VK_APP_TOKEN / VK_ACCOUNT_JSON)")
        return 1
    print(f"check: token present len={len(token)} kind={token[:4]}")
    api = VkMobileApi(token=token, proxy=get_proxy_url())
    print(f"check: utils.getServerTime ok={api.check_token()}")
    info = api.get_long_poll_credentials()
    print(
        "check: LongPoll transport=%s host=%s key_len=%d ts_present=%s pts_present=%s"
        % (info.get("transport", "legacy"), server_host(str(info.get("server", ""))),
           len(str(info.get("key", ""))), "ts" in info, "pts" in info)
    )
    return 0


def _once() -> int:
    token = get_app_token()
    if not token:
        print("once: token not found")
        return 1
    api = VkMobileApi(token=token, proxy=get_proxy_url())
    info = api.get_long_poll_credentials()
    data = api.poll_once(
        str(info["server"]), str(info["key"]), info["ts"], wait=POLL_WAIT_SEC,
        transport=str(info.get("transport", "legacy")),
    )
    updates = data.get("updates", []) or []
    types = [u[0] for u in updates if isinstance(u, list) and u]
    print(f"once: failed={data.get('failed')} ts_present={'ts' in data} updates={len(updates)} types={types}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="VK mobile-token LongPoll notifier")
    parser.add_argument("--check", action="store_true", help="one-shot token/server check")
    parser.add_argument("--once", action="store_true", help="one a_check iteration, types only")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(_check())
    if args.once:
        raise SystemExit(_once())
    daemon = MobileLongPollDaemon()
    try:
        daemon.run_loop()
    except KeyboardInterrupt:
        pass
    finally:
        save_seen_cache(daemon.seen)


if __name__ == "__main__":
    main()
