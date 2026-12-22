"""Parsing helpers for mobile longpoll updates (LP v2 and LP v21).

Update shapes:
- LP v2 (classic): ``[4, msg_id, flags, peer_id, timestamp, text, extra_data, attachments]``
  — new message; ``[61/63, user_id, ...]`` / ``[62/64, user_id, chat_id]`` — typing.
- LP v21 (official getDiff/a_check): ``[10004, msg_id, flags, peer_id?, timestamp,
  text, extra_data, attachments, ...]`` — new message. Layout confirmed by the
  official 8.205 parser (``com.vk.im.engine.internal.api_parsers.a``): peer at [4],
  timestamp seconds at [5], text at [6], extra JSON at [7], attachments JSON at [8].
"""

import html
import re
from difflib import SequenceMatcher
from typing import Any, Dict, Optional

try:
    from .config import EDIT_SIMILARITY_THRESHOLD, EDIT_SUPPRESSION_WINDOW_SEC
except Exception:  # pragma: no cover
    EDIT_SIMILARITY_THRESHOLD = 0.80
    EDIT_SUPPRESSION_WINDOW_SEC = 25


def parse_message_update(update: list) -> Optional[Dict[str, Any]]:
    if not isinstance(update, list) or len(update) < 6:
        return None
    code = update[0]
    if code == 4:
        extra_data = update[6] if len(update) > 6 and isinstance(update[6], dict) else {}
        attachments = update[7] if len(update) > 7 and isinstance(update[7], (dict, list)) else {}
        flags = int(update[2])
        return {
            "message_id": int(update[1]),
            "flags": flags,
            "is_outbox": bool(flags & 2),  # FLAGS_OUTBOX
            "peer_id": int(update[3]),
            "timestamp": int(update[4]),
            "text": str(update[5] or ""),
            "extra_data": extra_data,
            "attachments": attachments,
        }
    if code == 10004 and len(update) >= 7:
        # LP v21 (messages.getDiff / a_check v21): [10004, msg_id, flags,
        # <aux>, peer_id, ts, text, extra_data, attachments, ...]
        extra_data = update[7] if len(update) > 7 and isinstance(update[7], dict) else {}
        attachments = update[8] if len(update) > 8 and isinstance(update[8], (dict, list)) else {}
        flags = int(update[2])
        return {
            "message_id": int(update[1]),
            "flags": flags,
            "is_outbox": bool(flags & 2),  # FLAGS_OUTBOX
            "peer_id": int(update[4]),
            "timestamp": int(update[5]),
            "text": str(update[6] or ""),
            "extra_data": extra_data,
            "attachments": attachments,
        }
    return None


def parse_typing_update(update: list) -> Optional[Dict[str, Any]]:
    if not isinstance(update, list) or len(update) < 2:
        return None
    code = int(update[0])
    if code in (61, 63) and len(update) >= 2:  # private typing / emoji typing
        user_id = int(update[1])
        return {"peer_id": user_id, "user_id": user_id, "is_chat": False}
    if code in (62, 64) and len(update) >= 3:  # group typing / emoji typing
        user_id = int(update[1])
        chat_id = int(update[2])
        return {"peer_id": 2000000000 + chat_id, "user_id": user_id, "is_chat": True}
    return None


_ATTACHMENT_LABELS = {
    "photo": "[Фотография]",
    "sticker": "[Стикер]",
    "doc": "[Файл]",
    "audiomsg": "[Голосовое сообщение]",
    "audio_message": "[Голосовое сообщение]",
    "video": "[Видеозапись]",
    "audio": "[Аудиозапись]",
    "wall": "[Запись на встрече]",
    "link": "[Ссылка]",
    "gift": "[Подарок]",
    "market": "[Товар]",
}


def attachment_label(extra_data: Dict[str, Any], attachments: Any) -> str:
    kind = ""
    if isinstance(extra_data, dict):
        kind = str(extra_data.get("attach1_type") or "")
    if not kind and isinstance(attachments, dict):
        kind = str(attachments.get("attach1_type") or attachments.get("type") or "")
    return _ATTACHMENT_LABELS.get(kind.lower(), "[Вложение]")


def _html_to_text(text: str) -> str:
    """Convert VK LongPoll HTML markup to readable plain text."""
    # Real VK line breaks first, then strip remaining tags; unescape last so
    # literal escaped markup (e.g. &lt;br&gt;) stays visible text.
    text = re.sub(r"<br\b[^>]*>", "\n", text or "", flags=re.IGNORECASE)
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    return html.unescape(text)


def _collapse_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def normalize_text(text: str) -> str:
    clean = _collapse_whitespace(_html_to_text(text or ""))
    return re.sub(
        r"\[(Файл|Фотография|Стикер|Голосовое сообщение|Видеозапись|Аудиозапись|Запись на стене|Вложение[^\]]*)\]",
        r"\1",
        clean,
        flags=re.IGNORECASE,
    )


def is_minor_edit(old_text: str, new_text: str) -> bool:
    if not old_text or not new_text or old_text == new_text:
        return False
    return SequenceMatcher(None, old_text, new_text).ratio() >= EDIT_SIMILARITY_THRESHOLD


def parse_muted_peers(conversations_resp: Any, now_sec: float) -> set:
    """Peer ids with notifications muted from a messages.getConversations response.

    Muted = push_settings.disabled_forever or disabled_until in the future.
    no_sound alone means "silent notifications" (still delivered) -> not muted.
    Unknown/malformed entries are skipped (fail-open: not muted).
    """
    muted = set()
    if not isinstance(conversations_resp, dict):
        return muted
    for item in conversations_resp.get("items") or []:
        if not isinstance(item, dict):
            continue
        conv = item.get("conversation")
        if not isinstance(conv, dict):
            continue
        peer = conv.get("peer")
        peer_id = peer.get("id") if isinstance(peer, dict) else None
        settings = conv.get("push_settings")
        if not isinstance(peer_id, int) or isinstance(peer_id, bool) or not isinstance(settings, dict):
            continue
        until = settings.get("disabled_until")
        until_future = (
            isinstance(until, int) and not isinstance(until, bool) and until > now_sec
        )
        if settings.get("disabled_forever") is True or until_future:
            muted.add(peer_id)
    return muted


__all__ = [
    "EDIT_SUPPRESSION_WINDOW_SEC",
    "attachment_label",
    "is_minor_edit",
    "normalize_text",
    "parse_message_update",
    "parse_muted_peers",
    "parse_typing_update",
]
