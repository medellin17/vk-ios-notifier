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
