from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

Thumb = Literal["up", "down"]
Role = Literal["user", "assistant"]

_DEFAULT_WELCOME_MESSAGE = (
    "Hey! I'm your running coach AI. Ask me anything about your activities, training plan, or running tips. "
    "How can I help you today?"
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_WS_RE = re.compile(r"\s+")


def _collapse_ws(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip())


def _is_default_welcome_message(text: str) -> bool:
    return _collapse_ws(text) == _collapse_ws(_DEFAULT_WELCOME_MESSAGE)


def _preview(text: str, *, max_len: int = 180) -> str:
    s = _collapse_ws(text)
    if len(s) <= max_len:
        return s
    return s[:max_len].rstrip() + "…"


def _title_from_first_user_message(text: str) -> str:
    s = _collapse_ws(text)
    if not s:
        return "Chat"
    return s[:60].rstrip() + ("…" if len(s) > 60 else "")


def _safe_uuid(value: str | None) -> UUID | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except Exception:
        return None


def ensure_thread(*, user_id: str, thread_id: str, title: str | None = None) -> bool:
    """Ensure a thread row exists (upsert by id). Returns True on success."""
    sb = get_supabase()
    now = _utc_now_iso()
    payload: dict[str, Any] = {"id": thread_id, "user_id": user_id, "updated_at": now}
    if title:
        payload["title"] = title
    try:
        sb.table("chat_threads").upsert(payload, on_conflict="id").execute()
        return True
    except Exception as e:
        logger.debug("Failed to ensure chat thread: %s", e)
        return False


def seed_thread_messages(
    *,
    user_id: str,
    thread_id: str,
    conversation_history: list[dict[str, Any]],
) -> bool:
    """Best-effort seed of initial messages for a brand new thread."""
    rows: list[dict[str, Any]] = []
    base_ts = datetime.now(timezone.utc)
    for m in conversation_history or []:
        role = (m.get("role") or "").strip().lower()
        content = (m.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if role == "assistant" and _is_default_welcome_message(content):
            # Never persist the static onboarding greeting.
            continue
        rows.append(
            {
                "id": str(uuid4()),
                "thread_id": thread_id,
                "user_id": user_id,
                "role": role,
                "content": content,
                # Preserve display order for seeded messages (avoid identical timestamps).
                "created_at": (base_ts + timedelta(microseconds=len(rows))).isoformat(),
            }
        )

    if not rows:
        return True

    sb = get_supabase()
    try:
        sb.table("chat_messages").insert(rows).execute()
        return True
    except Exception as e:
        logger.debug("Failed to seed chat messages: %s", e)
        return False


def insert_message(
    *,
    user_id: str,
    thread_id: str,
    role: Role,
    content: str,
) -> str | None:
    """Insert a single message row and return its UUID string, or None on failure."""
    text = (content or "").strip()
    if not text:
        return None
    sb = get_supabase()
    message_id = str(uuid4())
    try:
        sb.table("chat_messages").insert(
            {
                "id": message_id,
                "thread_id": thread_id,
                "user_id": user_id,
                "role": role,
                "content": text,
            }
        ).execute()
        return message_id
    except Exception as e:
        logger.debug("Failed to insert chat message: %s", e)
        return None


def update_thread_metadata(
    *,
    user_id: str,
    thread_id: str,
    last_message_text: str,
) -> bool:
    sb = get_supabase()
    now = _utc_now_iso()
    try:
        sb.table("chat_threads").update(
            {
                "updated_at": now,
                "last_message_at": now,
                "last_message_preview": _preview(last_message_text),
            }
        ).eq("id", thread_id).eq("user_id", user_id).execute()
        return True
    except Exception as e:
        logger.debug("Failed to update chat thread metadata: %s", e)
        return False


def list_threads(*, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    sb = get_supabase()
    try:
        resp = (
            sb.table("chat_threads")
            .select("id, title, updated_at, last_message_at, last_message_preview, created_at")
            .eq("user_id", user_id)
            .order("updated_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception as e:
        logger.debug("Failed to list chat threads: %s", e)
        return []


def load_thread(
    *,
    user_id: str,
    thread_id: str,
    message_limit: int = 500,
) -> dict[str, Any] | None:
    sb = get_supabase()
    try:
        t = (
            sb.table("chat_threads")
            .select("id, title, created_at, updated_at, last_message_at, last_message_preview")
            .eq("user_id", user_id)
            .eq("id", thread_id)
            .limit(1)
            .execute()
        )
        thread = t.data[0] if t.data else None
        if not isinstance(thread, dict):
            return None

        msgs = (
            sb.table("chat_messages")
            .select("id, role, content, created_at, thumb")
            .eq("user_id", user_id)
            .eq("thread_id", thread_id)
            .order("created_at", desc=False)
            .limit(message_limit)
            .execute()
        )
        thread["messages"] = msgs.data or []
        return thread
    except Exception as e:
        logger.debug("Failed to load chat thread: %s", e)
        return None


def set_assistant_message_thumb(
    *,
    user_id: str,
    message_id: str,
    thumb: Thumb | None,
) -> bool:
    if _safe_uuid(message_id) is None:
        return False
    if thumb is not None and thumb not in ("up", "down"):
        return False

    sb = get_supabase()
    now = _utc_now_iso()
    try:
        (
            sb.table("chat_messages")
            .update({"thumb": thumb, "thumb_updated_at": now})
            .eq("id", message_id)
            .eq("user_id", user_id)
            .eq("role", "assistant")
            .execute()
        )
        return True
    except Exception as e:
        logger.debug("Failed to set chat message thumb: %s", e)
        return False


def format_thread_transcript_markdown(
    *,
    thread: dict[str, Any],
    max_messages: int = 30,
    max_chars: int = 8000,
) -> str | None:
    """Return a compact markdown transcript for Linear, or None if empty."""
    messages = thread.get("messages")
    if not isinstance(messages, list) or not messages:
        return None

    trimmed = messages[-max_messages:]
    lines: list[str] = []
    for m in trimmed:
        if not isinstance(m, dict):
            continue
        role = (m.get("role") or "").strip().lower()
        content = (m.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if role == "assistant" and _is_default_welcome_message(content):
            continue
        content = _collapse_ws(content)
        if len(content) > 900:
            content = content[:900].rstrip() + "…"
        lines.append(f"{role}: {content}")

    if not lines:
        return None

    body = "\n".join(lines).strip()
    if len(body) > max_chars:
        body = body[:max_chars].rstrip() + "…"

    thread_id = thread.get("id")
    title = thread.get("title")
    header_bits = []
    if isinstance(thread_id, str) and thread_id:
        header_bits.append(f"thread_id={thread_id}")
    if isinstance(title, str) and title.strip():
        header_bits.append(f"title={title.strip()}")
    header = ", ".join(header_bits) if header_bits else "chat thread"

    return f"### Conversation ({header})\n\n```text\n{body}\n```\n"


def new_thread_id() -> str:
    return str(uuid4())


def derive_thread_title(user_message: str) -> str:
    return _title_from_first_user_message(user_message)

