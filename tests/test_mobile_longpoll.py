"""Offline unit tests for mobile_longpoll_client (no network, no real token)."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mobile_longpoll_client import config as cfg
from mobile_longpoll_client.client import build_poll_params
from mobile_longpoll_client.parsing import (
    is_minor_edit,
    normalize_text,
    parse_message_update,
    parse_typing_update,
)


def test_parse_message_incoming():
    upd = [4, 101, 0, 555, 1700000000, "привет", {}, {}]
    ev = parse_message_update(upd)
    assert ev is not None
    assert ev["message_id"] == 101
    assert ev["peer_id"] == 555
    assert ev["is_outbox"] is False
    assert ev["text"] == "привет"


def test_parse_message_outbox_flag():
    upd = [4, 102, 2, 555, 1700000000, "своё", {}, {}]
    ev = parse_message_update(upd)
    assert ev is not None and ev["is_outbox"] is True


def test_parse_message_rejects_other_codes():
    assert parse_message_update([61, 1, 0]) is None
    assert parse_message_update("nope") is None


def test_parse_message_lp21_10004_incoming():
    # [10004, msg_id, flags, aux, peer_id, ts, text, extra, attach, ...]
    upd = [10004, 37127, 0, 7, 447977046, 1797926520, "привет", {"from": 447977046}, {"attach1_type": "photo"}, 0, 0, 0]
    ev = parse_message_update(upd)
    assert ev is not None
    assert ev["message_id"] == 37127
    assert ev["peer_id"] == 447977046
    assert ev["timestamp"] == 1797926520
    assert ev["text"] == "привет"
    assert ev["extra_data"] == {"from": 447977046}
    assert ev["attachments"] == {"attach1_type": "photo"}
    assert ev["is_outbox"] is False


def test_parse_message_lp21_outbox_flag():
    upd = [10004, 37128, 2, 7, 447977046, 1797927000, "ответ", {}, {}, 0, 0, 0]
    ev = parse_message_update(upd)
    assert ev is not None and ev["is_outbox"] is True


def test_parse_typing_private_and_chat():
    assert parse_typing_update([61, 42, 0]) == {"peer_id": 42, "user_id": 42, "is_chat": False}
    chat = parse_typing_update([62, 42, 7])
    assert chat is not None and chat["peer_id"] == 2000000007 and chat["is_chat"] is True


def test_build_poll_params_shape():
    p = build_poll_params("KEY", 123, wait=25, mode=2, version=2)
    assert p == {"act": "a_check", "key": "KEY", "ts": "123", "wait": "25", "mode": "2", "version": "2"}


def test_normalize_and_minor_edit():
    assert normalize_text("  [Файл]  x ") == "Файл x"
    assert is_minor_edit("привет мир", "привет миp") is True
    assert is_minor_edit("привет", "совсем другой текст") is False


def test_normalize_text_decodes_vk_html():
    assert normalize_text("Привет<br>мир &quot;да&quot; &amp; пока") == 'Привет\nмир "да" & пока'
    assert normalize_text("a<br/><br />b &lt;ok&gt;") == "a\n\nb <ok>"
    assert normalize_text("<b>жирный</b> текст") == "жирный текст"
    assert normalize_text("&nbsp;пробел&nbsp;") == "пробел"
    assert normalize_text(" &lt;br&gt; ") == "<br>"
    assert normalize_text("a < b и c > d") == "a < b и c > d"


def test_token_loader_shapes(tmp_path, monkeypatch):
    nested = tmp_path / "account.json"
    nested.write_text(json.dumps({"accessToken": {"S": "vk1.fake"}}), encoding="utf-8")
    monkeypatch.setenv("VK_ACCOUNT_JSON", str(nested))
    monkeypatch.delenv("VK_APP_TOKEN", raising=False)
    monkeypatch.delenv("VK_ACCESS_TOKEN", raising=False)
    assert cfg.get_app_token() == "vk1.fake"

    plain = tmp_path / "plain.json"
    plain.write_text(json.dumps({"accessToken": "vk1.plain"}), encoding="utf-8")
    monkeypatch.setenv("VK_ACCOUNT_JSON", str(plain))
    assert cfg.get_app_token() == "vk1.plain"


def test_token_env_wins_over_file(tmp_path, monkeypatch):
    nested = tmp_path / "account.json"
    nested.write_text(json.dumps({"accessToken": {"S": "vk1.file"}}), encoding="utf-8")
    monkeypatch.setenv("VK_ACCOUNT_JSON", str(nested))
    monkeypatch.setenv("VK_APP_TOKEN", "vk1.fromenv")
    assert cfg.get_app_token() == "vk1.fromenv"
    monkeypatch.delenv("VK_APP_TOKEN")


def test_no_token_leak_in_repr():
    from mobile_longpoll_client.client import VkMobileApi

    api = VkMobileApi(token="vk1.supersecretvalue")
    assert "supersecret" not in repr(api)


def test_timing_log_has_numbers_but_no_message_text(tmp_path, monkeypatch, caplog):
    import logging
    import time

    import mobile_longpoll_client.config as cfg_mod
    import mobile_longpoll_client.notifier_daemon as daemon_mod

    monkeypatch.setattr(cfg_mod, "CACHE_FILE", tmp_path / "seen_cache.json")
    monkeypatch.setattr(daemon_mod, "PUSH_GRACE_SEC", 0.0)
    monkeypatch.setattr(daemon_mod, "send_bark_push", lambda *a, **k: True)

    daemon = daemon_mod.MobileLongPollDaemon.__new__(daemon_mod.MobileLongPollDaemon)
    daemon.bark_key = "fake-key"
    daemon.proxy = None
    daemon.api = None
    daemon.seen = {}
    daemon.last_typing_time = {}
    daemon.last_push_time = {}
    daemon.is_running = True

    event = parse_message_update(
        [4, 999, 0, 555, int(time.time()) - 3, "секретный текст сообщения", {}, {}]
    )
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)

    timing_lines = [ln for ln in caplog.text.splitlines() if "[TIMING]" in ln]
    assert len(timing_lines) == 1
    line = timing_lines[0]
    assert "vk_age=" in line and "resolve=" in line and "bark=" in line and "ok=True" in line
    assert "секретный" not in line


def test_resolve_chat_title_plural_shape_and_cache():
    from mobile_longpoll_client.client import VkMobileApi

    api = VkMobileApi(token="vk1.fake")
    calls = []

    def fake_call(method, params=None, timeout=None):
        calls.append((method, dict(params or {})))
        return {"count": 1, "items": [{"chat_settings": {"title": "Тестовая беседа"}}]}

    api.call = fake_call  # instance-level monkeypatch, no network
    assert api.resolve_conversation_title(2000000007) == "Тестовая беседа"
    assert calls[0][0] == "messages.getConversationsById"
    assert calls[0][1] == {"peer_ids": "2000000007", "lang": "ru"}
    # second resolve hits the cache, no new API call
    assert api.resolve_conversation_title(2000000007) == "Тестовая беседа"
    assert len(calls) == 1


def test_resolve_users_requests_russian_names():
    from mobile_longpoll_client.client import VkMobileApi

    api = VkMobileApi(token="vk1.fake")
    seen = {}

    def fake_call(method, params=None, timeout=None):
        seen["method"] = method
        seen["params"] = dict(params or {})
        return [{"id": 447977046, "first_name": "Ульяна", "last_name": "Иванова"}]

    api.call = fake_call
    assert api.resolve_users([447977046]) == {447977046: "Ульяна Иванова"}
    assert seen["method"] == "users.get"
    assert seen["params"]["lang"] == "ru"
    assert "last_name" in seen["params"]["fields"]


def test_resolve_chat_title_failure_not_cached():
    from mobile_longpoll_client.client import VKError, VkMobileApi

    api = VkMobileApi(token="vk1.fake")

    def failing_call(method, params=None, timeout=None):
        raise VKError(3, "method unavailable")

    api.call = failing_call
    assert api.resolve_conversation_title(2000000009) == "Беседа 9"

    def ok_call(method, params=None, timeout=None):
        return {"count": 1, "items": [{"chat_settings": {"title": "Позже нашлась"}}]}

    api.call = ok_call
    # fallback was not cached, so the retry succeeds
    assert api.resolve_conversation_title(2000000009) == "Позже нашлась"


def test_incoming_read_watermark_parsing_and_failopen():
    from mobile_longpoll_client.client import VKError, VkMobileApi

    api = VkMobileApi(token="vk1.fake")
    api.call = lambda method, params=None, timeout=None: {
        "items": [{"in_read": 817850, "in_read_cmid": 37138}]
    }
    assert api.incoming_read_watermark(555) == 37138
    api.call = lambda method, params=None, timeout=None: {"items": [{"in_read": 815424}]}
    assert api.incoming_read_watermark(555) == 815424

    def failing_call(method, params=None, timeout=None):
        raise VKError(9, "flood")

    api.call = failing_call
    assert api.incoming_read_watermark(555) is None


def _daemon_with_fake_api(tmp_path, monkeypatch, watermark, sent):
    import mobile_longpoll_client.config as cfg_mod
    import mobile_longpoll_client.notifier_daemon as daemon_mod

    monkeypatch.setattr(cfg_mod, "CACHE_FILE", tmp_path / "seen_cache.json")
    monkeypatch.setattr(daemon_mod, "PUSH_GRACE_SEC", 0.0)

    def fake_send(*a, **k):
        sent.append(a)
        return True

    monkeypatch.setattr(daemon_mod, "send_bark_push", fake_send)

    class FakeApi:
        def __init__(self, wm):
            # int -> constant; list -> sequence consumed one per call (last sticks)
            self._seq = list(wm) if isinstance(wm, (list, tuple)) else [wm]

        def resolve_users(self, ids):
            return {i: "Тестовый Собеседник" for i in ids}

        def resolve_conversation_title(self, pid):
            return "Тестовая Беседа"

        def incoming_read_watermark(self, pid):
            return self._seq.pop(0) if len(self._seq) > 1 else self._seq[0]

    daemon = daemon_mod.MobileLongPollDaemon.__new__(daemon_mod.MobileLongPollDaemon)
    daemon.bark_key = "fake-key"
    daemon.proxy = None
    daemon.api = FakeApi(watermark)
    daemon.seen = {}
    daemon.last_typing_time = {}
    daemon.last_push_time = {}
    daemon.is_running = True
    return daemon


def test_already_read_message_suppresses_push(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=1000, sent=sent)
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 30, "уже виденное", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert sent == []
    assert "[ПРОЧИТАНО]" in caplog.text
    assert "[TIMING]" in caplog.text and "rchk=1" in caplog.text


def test_handle_message_pushes_normalized_html_body(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    event = parse_message_update(
        [4, 1000, 0, 555, int(time.time()) - 1,
         "Привет<br>мир &quot;да&quot; &amp; пока", {}, {}]
    )
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert len(sent) == 1
    body = sent[0][2]
    assert body == 'Привет\nмир "да" & пока'
    assert "<br>" not in body and "&quot;" not in body


def test_handle_message_keeps_attachment_label(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    event = parse_message_update(
        [4, 1000, 0, 555, int(time.time()) - 1, "  <br> ", {"attach1_type": "doc"}, {}]
    )
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert len(sent) == 1
    assert sent[0][2] == "[Файл]"


def test_oldest_message_age_picks_oldest_type4():
    from mobile_longpoll_client.notifier_daemon import oldest_message_age

    batch = [
        [61, 42, 0],
        [4, 1, 0, 555, 1000, "a", {}, {}],
        [80, 555, 0],
        [4, 2, 0, 555, 1010, "b", {}, {}],
    ]
    assert oldest_message_age(batch, receipt_time=1030.0) == 30.0
    assert oldest_message_age([[61, 42, 0]], receipt_time=1030.0) is None
    assert oldest_message_age([], receipt_time=1030.0) is None


def test_unread_message_still_pushes(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 1, "новое", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert len(sent) == 1
    assert "[ПРОЧИТАНО]" not in caplog.text
    assert "rchk=0" in caplog.text


# Regression: second branch (existing peer, new msg_id) must apply the same
# read check; a broken-indent edit once dropped it there (rchk stayed "-").
def test_existing_peer_read_message_suppresses_push(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=1000, sent=sent)
    daemon.seen = {"555": {"msg_id": 999, "snippet": "предыдущее сообщение"}}
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 5, "совсем новый текст", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert sent == []
    assert "[ПРОЧИТАНО]" in caplog.text
    assert "rchk=1" in caplog.text


def test_existing_peer_unread_message_pushes(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    daemon.seen = {"555": {"msg_id": 999, "snippet": "предыдущее сообщение"}}
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 5, "совсем новый текст", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert len(sent) == 1
    assert "[НОВОЕ ЛС]" in caplog.text
    assert "rchk=0" in caplog.text


# Grace window: message unread at first check, read by the recheck -> no push.
def test_delayed_recheck_suppresses_after_grace(tmp_path, monkeypatch, caplog):
    import logging
    import time

    import mobile_longpoll_client.notifier_daemon as daemon_mod

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=[999, 1000], sent=sent)
    monkeypatch.setattr(daemon_mod, "PUSH_GRACE_SEC", 1.2)
    event = parse_message_update([4, 1000, 0, 555, int(time.time()), "только что пришло", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
        for _ in range(60):
            if "[ПРОЧИТАНО]" in caplog.text:
                break
            time.sleep(0.05)
    assert sent == []
    assert "[ПРОЧИТАНО]" in caplog.text
    assert "rchk=1" in caplog.text and "wait=" in caplog.text


# Grace window: still unread at recheck -> push goes out after the wait.
def test_delayed_recheck_pushes_if_still_unread(tmp_path, monkeypatch, caplog):
    import logging
    import time

    import mobile_longpoll_client.notifier_daemon as daemon_mod

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=[999, 999], sent=sent)
    monkeypatch.setattr(daemon_mod, "PUSH_GRACE_SEC", 1.2)
    event = parse_message_update([4, 1000, 0, 555, int(time.time()), "только что пришло", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
        assert sent == []  # grace not yet elapsed, thread sleeping
        for _ in range(60):
            if sent:
                break
            time.sleep(0.05)
    assert len(sent) == 1
    assert "rchk=0" in caplog.text and "wait=" in caplog.text


# Regression: minor-edit branch must neither push nor raise (broken indent
# once made it fall through to the bark send with undefined t_bark).
def test_minor_edit_suppresses_without_push_or_error(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    daemon.seen = {"555": {"msg_id": 999, "snippet": "привет мир"}}
    daemon.last_push_time = {"555": time.time()}
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 2, "привет миp", {}, {}])
    assert event is not None
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)  # must not raise
    assert sent == []
    assert "[ПРАВКА ОПЕЧАТКИ]" in caplog.text


def test_parse_muted_peers_semantics():
    from mobile_longpoll_client.parsing import parse_muted_peers

    now = 1_700_000_000
    resp = {"items": [
        {"conversation": {"peer": {"id": 555}, "push_settings": {"disabled_forever": True, "no_sound": True}}},
        {"conversation": {"peer": {"id": 556}, "push_settings": {"disabled_forever": False, "no_sound": True}}},
        {"conversation": {"peer": {"id": 557}, "push_settings": {"disabled_until": now + 60}}},
        {"conversation": {"peer": {"id": 558}, "push_settings": {"disabled_until": now - 60}}},
        {"conversation": {"peer": {"id": 559}}},
        {"conversation": {"peer": {"id": 2000000001}, "push_settings": {"disabled_forever": True}}},
        "junk",
    ]}
    assert parse_muted_peers(resp, now) == {555, 557, 2000000001}
    assert parse_muted_peers(None, now) == set()


def test_vk_skip_muted_default_off(monkeypatch):
    monkeypatch.delenv("VK_SKIP_MUTED", raising=False)
    assert cfg.get_skip_muted() is False  # default: muted chats still notify
    for raw, expected in (("1", True), ("on", True), ("true", True),
                          ("0", False), ("off", False), ("junk", False)):
        monkeypatch.setenv("VK_SKIP_MUTED", raw)
        assert cfg.get_skip_muted() is expected


def test_muted_peer_skipped_only_when_toggle_on(tmp_path, monkeypatch, caplog):
    import logging
    import time

    sent = []
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=sent)
    event = parse_message_update([4, 1000, 0, 555, int(time.time()) - 1, "из мута", {}, {}])
    assert event is not None

    # default (flag off): pushes even though peer is in the muted set
    daemon.skip_muted = False
    daemon.muted_peers = {555}
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert len(sent) == 1 and "[МУТ]" not in caplog.text

    # flag on: suppressed before name resolution / push
    sent.clear()
    daemon.seen = {}
    daemon.skip_muted = True
    with caplog.at_level(logging.INFO, logger="vk_mobile_longpoll.daemon"):
        daemon.handle_message(event)
    assert sent == [] and "[МУТ]" in caplog.text


def test_refresh_access_token_sends_raw_exchange_token():
    from mobile_longpoll_client.client import VkMobileApi

    api = VkMobileApi(token="vk1.old")
    seen = {}

    def fake_post(url, form, timeout):
        seen["url"] = url
        seen["form"] = dict(form)
        return {"response": {"errors": [], "success": [
            {"access_token": {"token": "vk1.new", "expires_in": 259200}}
        ]}}

    api._post_form_json = fake_post
    out = api.refresh_access_token("exch-raw", 2274003, "fake-secret")
    assert out == {"token": "vk1.new", "expires_in": 259200}
    assert seen["url"].endswith("/method/auth.refreshTokens")
    assert seen["form"]["exchange_tokens"] == "exch-raw"
    assert seen["form"]["v"] == "5.291"
    assert seen["form"]["initiator"] == "expired_token"
    assert seen["form"]["scope"] == "all"


def test_call_treats_expired_token_1117_as_auth_error():
    import pytest
    from mobile_longpoll_client.client import VKAuthError, VkMobileApi

    api = VkMobileApi(token="vk1.old")
    api._post_form_json = lambda *a: {
        "error": {"error_code": 1117, "error_msg": "Access token has expired"}
    }
    with pytest.raises(VKAuthError) as exc:
        api.call("utils.getServerTime")
    assert exc.value.code == 1117


def test_refresh_access_token_raises_vk_error():
    import pytest
    from mobile_longpoll_client.client import VKError, VkMobileApi

    api = VkMobileApi(token="vk1.old")
    api._post_form_json = lambda *a: {"response": {"errors": [
        {"index": 0, "code": 5, "description": "Exchange token is invalid"}
    ], "success": []}}
    with pytest.raises(VKError) as exc:
        api.refresh_access_token("bad", 2274003, "fake-secret")
    assert exc.value.code == 5


def test_persist_app_token_updates_env_atomically(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("BARK_KEY=abc\nVK_APP_TOKEN=vk1.old\n", encoding="utf-8")
    assert cfg.persist_app_token("vk1.new", env_file) is True
    assert env_file.read_text(encoding="utf-8") == "BARK_KEY=abc\nVK_APP_TOKEN=vk1.new\n"
    assert (env_file.stat().st_mode & 0o777) == 0o600
    assert not (tmp_path / ".env.tmp").exists()


def test_daemon_refresh_token_via_exchange_updates_api_and_env(monkeypatch):
    import mobile_longpoll_client.notifier_daemon as daemon_mod

    monkeypatch.setattr(daemon_mod, "get_exchange_token", lambda: "exch")
    monkeypatch.setattr(daemon_mod, "get_client_secret", lambda: "fake-secret")
    monkeypatch.setattr(daemon_mod, "get_client_id", lambda: 2274003)
    saved = []
    monkeypatch.setattr(daemon_mod, "persist_app_token", lambda t: saved.append(t) or True)

    class FakeApi:
        token = "vk1.old"
        def update_token(self, value):
            self.token = value
        def refresh_access_token(self, exchange_token, client_id, client_secret):
            assert exchange_token == "exch" and client_secret == "fake-secret"
            return {"token": "vk1.new", "expires_in": 259200}

    daemon = daemon_mod.MobileLongPollDaemon.__new__(daemon_mod.MobileLongPollDaemon)
    daemon.proxy = None
    daemon.api = FakeApi()
    assert daemon._refresh_token_via_exchange() is True
    assert daemon.api.token == "vk1.new"
    assert saved == ["vk1.new"]


def test_refresh_muted_skipped_when_toggle_off(tmp_path, monkeypatch):
    daemon = _daemon_with_fake_api(tmp_path, monkeypatch, watermark=999, sent=[])
    calls = []

    def fake_call(method, params=None, timeout=None):
        calls.append(method)
        return {"items": [{"conversation": {"peer": {"id": 555},
                                            "push_settings": {"disabled_forever": True}}}]}

    daemon.api.call = fake_call
    daemon.muted_peers = set()
    daemon.skip_muted = False
    daemon._refresh_muted(force=True)
    assert calls == [] and daemon.muted_peers == set()

    daemon.skip_muted = True
    daemon._refresh_muted(force=True)
    assert calls == ["messages.getConversations"] and daemon.muted_peers == {555}
    # second call within the refresh window uses the cache
    daemon._refresh_muted()
    assert len(calls) == 1


def test_official_api_headers_and_common_form(monkeypatch):
    from mobile_longpoll_client.client import VkMobileApi

    monkeypatch.setenv("VK_DEVICE_ID", "device-49")
    monkeypatch.setenv("VK_LANG", "en")
    api = VkMobileApi(token="vk1.fake")
    headers = api._api_headers(include_auth=True)
    assert headers["Authorization"] == "Bearer vk1.fake"
    assert headers["X-VK-Android-Client"] == "new"
    assert headers["User-Agent"].startswith("VKAndroidApp/8.205-61462")
    assert "vk-notifier" not in headers["User-Agent"]
    assert "Authorization" not in api._api_headers(include_auth=False)

    seen = {}

    def fake_post(url, form, timeout):
        seen["url"] = url
        seen["form"] = dict(form)
        return {"response": 123}

    api._post_form_json = fake_post
    assert api.call("utils.getServerTime") == 123
    assert seen["url"] == "https://api.vk.ru/method/utils.getServerTime"
    assert seen["form"]["v"] == "5.291"
    assert seen["form"]["device_id"] == "device-49"
    assert seen["form"]["lang"] == "en"
    assert seen["form"]["https"] == "1"
    assert "access_token" not in seen["form"]


def test_post_form_auth_policy(monkeypatch):
    from mobile_longpoll_client.client import VkMobileApi

    class FakeResp:
        def __init__(self, payload):
            self.payload = payload
        def read(self):
            return json.dumps(self.payload).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    seen = []

    class FakeOpener:
        def open(self, req, timeout):
            seen.append((req.full_url, {k.lower(): v for k, v in req.header_items()}))
            return FakeResp({"ok": True})

    api = VkMobileApi(token="vk1.fake")
    api._opener = FakeOpener()
    api._post_form_json("https://api.vk.ru/method/messages.getDiff", {"v": "5.291"}, 5)
    api._post_form_json("https://queuev4.r.vk.com/im0474", {"act": "a_check"}, 5)
    api._post_form_json("https://api.vk.ru/method/auth.refreshTokens", {"v": "5.291"}, 5)
    assert seen[0][1].get("authorization") == "Bearer vk1.fake"
    assert seen[1][1].get("authorization") is None
    assert seen[2][1].get("authorization") is None


def test_get_diff_credentials_parses_credentials(monkeypatch):
    from mobile_longpoll_client.client import VkMobileApi

    monkeypatch.setenv("VK_DEVICE_ID", "device-49")
    api = VkMobileApi(token="vk1.fake")
    seen = {}

    def fake_post(url, form, timeout):
        seen["url"] = url
        seen["form"] = dict(form)
        return {"response": {
            "lp_server_unavailable": False,
            "credentials": {"key": "KEY", "server_lp": "api.vk.com/ruim1", "ts": 777},
        }}

    api._post_form_json = fake_post
    info = api.get_diff_credentials()
    assert seen["url"].endswith("/method/messages.getDiff")
    assert seen["form"]["v"] == "5.291"
    assert seen["form"]["lp_version"] == "21"
    assert seen["form"]["supported_events"] == "2,4,5,6,7,18,20,21"
    assert "extended_filters" in seen["form"] and "credentials" in seen["form"]["extended_filters"]
    assert "counter_filters" in seen["form"] and "messages" in seen["form"]["counter_filters"]
    assert seen["form"]["contacts_last_update"].isdigit()
    assert seen["form"]["device_id"] == "device-49"
    assert info == {"server": "api.vk.com/ruim1", "key": "KEY", "ts": 777, "transport": "diff"}


def test_diff_poll_once_posts_official_form():
    from mobile_longpoll_client.client import VkMobileApi

    api = VkMobileApi(token="vk1.fake")
    seen = {}

    def fake_post(url, form, timeout):
        seen["url"] = url
        seen["form"] = dict(form)
        return {"ts": 1, "updates": []}

    api._post_form_json = fake_post
    out = api.poll_once("api.vk.com/ruim1", "KEY", 777, wait=25, transport="diff")
    assert out == {"ts": 1, "updates": []}
    assert seen["url"] == "https://api.vk.com/ruim1"
    assert seen["form"] == {
        "act": "a_check", "key": "KEY", "ts": "777", "wait": "25",
        "mode": "746", "version": "21",
    }


def test_get_long_poll_credentials_falls_back_to_legacy():
    from mobile_longpoll_client.client import VKError, VkMobileApi

    api = VkMobileApi(token="vk1.fake")

    def fail():
        raise VKError(0, "diff unavailable")

    api.get_diff_credentials = fail
    api.get_long_poll_server = lambda: {
        "server": "api.vk.ru", "key": "KEY", "ts": 1, "transport": "legacy",
    }
    info = api.get_long_poll_credentials()
    assert info["transport"] == "legacy"
    assert info["server"] == "api.vk.ru"


def test_build_diff_poll_params_shape():
    from mobile_longpoll_client.client import build_diff_poll_params

    assert build_diff_poll_params("KEY", 123, wait=25) == {
        "act": "a_check", "key": "KEY", "ts": "123", "wait": "25",
        "mode": "746", "version": "21",
    }


def test_run_loop_backs_off_and_stops_on_persistent_auth_error(monkeypatch):
    import pytest
    import mobile_longpoll_client.notifier_daemon as daemon_mod
    from mobile_longpoll_client.client import VKAuthError

    monkeypatch.setattr(daemon_mod, "AUTH_BACKOFF_BASE_SEC", 5)
    monkeypatch.setattr(daemon_mod, "AUTH_BACKOFF_MAX_SEC", 60)
    monkeypatch.setattr(daemon_mod, "AUTH_MAX_CONSECUTIVE_FAILURES", 5)
    sleeps = []
    monkeypatch.setattr(daemon_mod.time, "sleep", lambda s: sleeps.append(s))
    pushes = []
    monkeypatch.setattr(daemon_mod, "send_bark_push", lambda *a, **k: pushes.append(a))

    class FakeApi:
        def check_token(self):
            return True

        def get_long_poll_credentials(self):
            raise VKAuthError(5, "User authorization failed: access_token has expired.")

    daemon = daemon_mod.MobileLongPollDaemon.__new__(daemon_mod.MobileLongPollDaemon)
    daemon.bark_key = "bark-key"
    daemon.is_running = True
    daemon.api = FakeApi()
    daemon.skip_muted = False
    daemon._reload_token = lambda: True
    daemon._refresh_token_via_exchange = lambda: True

    with pytest.raises(SystemExit):
        daemon.run_loop()
    assert sleeps == [5, 10, 20, 40]
    assert len(pushes) == 1
    assert pushes[0][1] == "VK: аккаунт заморожен"
    assert "остановлены" in pushes[0][2]


def test_run_loop_alerts_immediately_on_account_block(monkeypatch):
    import pytest
    import mobile_longpoll_client.notifier_daemon as daemon_mod
    from mobile_longpoll_client.client import VKAuthError

    pushes = []
    monkeypatch.setattr(daemon_mod, "send_bark_push", lambda *a, **k: pushes.append(a))

    class FakeApi:
        def check_token(self):
            return True

        def get_long_poll_credentials(self):
            raise VKAuthError(18, "User was deleted or banned")

    daemon = daemon_mod.MobileLongPollDaemon.__new__(daemon_mod.MobileLongPollDaemon)
    daemon.bark_key = "bark-key"
    daemon.is_running = True
    daemon.api = FakeApi()
    daemon.skip_muted = False
    daemon._reload_token = lambda: True
    daemon._refresh_token_via_exchange = lambda: True

    with pytest.raises(SystemExit):
        daemon.run_loop()
    assert len(pushes) == 1
    assert pushes[0][1] == "VK: аккаунт заморожен"
    assert "заморожен" in pushes[0][2]
