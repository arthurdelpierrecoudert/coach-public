"""Chat endpoint (Phase 3).

Task 3.3: Provide a single `POST /api/chat` endpoint that rebuilds context,
detects intent, loads required extensions, orchestrates constraints, then makes
one main LLM call to produce the final response.
"""

import logging
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_current_user_id
from app.services.chat_service import CHAT_MAIN_PROMPT_VERSION, get_chat_response
from app.services.chat_history_service import (
    derive_thread_title,
    ensure_thread,
    insert_message,
    list_threads,
    load_thread,
    new_thread_id,
    seed_thread_messages,
    set_assistant_message_thumb,
    update_thread_metadata,
)
from app.services.llm_pricing import pricing_version
from app.services.llm_telemetry import TelemetryRun
from app.services.llm_telemetry_store import persist_llm_telemetry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"], dependencies=[Depends(get_current_user)])


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    conversation_history: list[ChatHistoryMessage] = Field(default_factory=list)
    thread_id: str | None = None
    persist: bool = True
    garmin_activity_id: int | None = None
    # Client clock context (optional). Used to interpret "today" in the user's locale.
    # Expected formats:
    # - client_local_date: "YYYY-MM-DD"
    # - client_tz_offset_minutes: minutes to add to local time to get UTC (JS Date.getTimezoneOffset()).
    client_local_date: str | None = None
    client_tz_offset_minutes: int | None = None
    # Attribution for telemetry (do not infer from message text).
    surface: Literal["coach", "activities", "trends"] = "coach"
    # Trends analysis window dates (ISO YYYY-MM-DD); required when surface="trends".
    trends_week_start: str | None = None
    trends_week_end: str | None = None
    # If true and garmin_activity_id is provided, anchor base context "as of" the activity date
    # (exclude any future sessions). Regular chat should leave this false.
    anchor_context_to_activity_date: bool = False


class ChatResponse(BaseModel):
    response: str
    thread_id: str | None = None
    user_message_id: str | None = None
    assistant_message_id: str | None = None


class ChatThreadSummary(BaseModel):
    id: str
    title: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    last_message_at: str | None = None
    last_message_preview: str | None = None


class StoredChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: str | None = None
    thumb: Literal["up", "down"] | None = None


class ChatThreadDetail(BaseModel):
    id: str
    title: str | None = None
    messages: list[StoredChatMessage] = Field(default_factory=list)


class ThumbRequest(BaseModel):
    thumb: Literal["up", "down"] | None = None


class ThumbResponse(BaseModel):
    success: bool
    thumb: Literal["up", "down"] | None = None


def _truncate_history_for_disambiguation(history: list[ChatHistoryMessage]) -> list[dict]:
    """Only keep the last 1–2 turns (up to 4 messages) for continuity."""
    if not history:
        return []
    trimmed = history[-4:]
    return [{"role": m.role, "content": m.content} for m in trimmed]


@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    """Generate a coaching response to a user message."""
    t0 = perf_counter()
    pv = pricing_version()

    # Classify the "run" for telemetry.
    surface = request.surface
    if surface == "trends":
        run_kind: Literal["chat", "activity_analysis", "trends_analysis"] = "trends_analysis"
    elif (
        surface == "activities"
        and not request.persist
        and request.garmin_activity_id is not None
        and bool(request.anchor_context_to_activity_date)
    ):
        run_kind = "activity_analysis"
    else:
        run_kind = "chat"

    run = TelemetryRun(user_id=user_id, kind=run_kind, surface=surface, pricing_version=pv)
    run.garmin_activity_id = request.garmin_activity_id
    run.trends_week_start = request.trends_week_start
    run.trends_week_end = request.trends_week_end
    if run_kind == "trends_analysis":
        run.prompt_version = "trends_analysis_v1"
    elif run_kind == "chat":
        # Run-level label for the chat pipeline; activity analyses may override this downstream.
        run.prompt_version = CHAT_MAIN_PROMPT_VERSION

    try:
        response_text = get_chat_response(
            user_id=user_id,
            user_message=request.message,
            conversation_history=_truncate_history_for_disambiguation(request.conversation_history),
            garmin_activity_id=request.garmin_activity_id,
            anchor_context_to_activity_date=request.anchor_context_to_activity_date,
            client_local_date=request.client_local_date,
            client_tz_offset_minutes=request.client_tz_offset_minutes,
            telemetry=run,
        )
        if not request.persist:
            run.thread_id = request.thread_id
            run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
            should_persist = run.has_any_llm_call() or (not run.ok)
            if should_persist:
                background_tasks.add_task(persist_llm_telemetry, run)
            return ChatResponse(response=response_text, thread_id=request.thread_id)

        is_new_thread = not (request.thread_id or "").strip()
        thread_id = new_thread_id() if is_new_thread else request.thread_id.strip()

        # Best-effort persistence: failures should never break chat.
        try:
            title = derive_thread_title(request.message) if is_new_thread else None
            ensure_thread(user_id=user_id, thread_id=thread_id, title=title)
            if is_new_thread and request.conversation_history:
                seed_thread_messages(
                    user_id=user_id,
                    thread_id=thread_id,
                    conversation_history=[m.model_dump() for m in request.conversation_history],
                )

            user_message_id = insert_message(
                user_id=user_id, thread_id=thread_id, role="user", content=request.message
            )
            assistant_message_id = insert_message(
                user_id=user_id, thread_id=thread_id, role="assistant", content=response_text
            )
            update_thread_metadata(user_id=user_id, thread_id=thread_id, last_message_text=response_text)
        except Exception:
            logger.debug("Chat persistence failed", exc_info=True)
            user_message_id = None
            assistant_message_id = None
            # If persistence failed, don't claim a usable thread id.
            thread_id = request.thread_id

        run.thread_id = thread_id
        run.user_message_id = user_message_id
        run.assistant_message_id = assistant_message_id
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        should_persist = run.has_any_llm_call() or (not run.ok)
        if should_persist:
            background_tasks.add_task(persist_llm_telemetry, run)

        return ChatResponse(
            response=response_text,
            thread_id=thread_id,
            user_message_id=user_message_id,
            assistant_message_id=assistant_message_id,
        )
    except HTTPException:
        raise
    except Exception as e:
        # Persist telemetry for failures too (background tasks won't run for exceptions).
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        logger.exception("Chat failed: %s", e)
        raise HTTPException(status_code=500, detail="Chat failed")


@router.get("/threads", response_model=list[ChatThreadSummary])
async def get_threads(user_id: str = Depends(get_current_user_id)):
    rows = list_threads(user_id=user_id, limit=75)
    # Defensive: coerce to the response shape.
    out: list[ChatThreadSummary] = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        out.append(
            ChatThreadSummary(
                id=str(r.get("id")),
                title=r.get("title"),
                created_at=r.get("created_at"),
                updated_at=r.get("updated_at"),
                last_message_at=r.get("last_message_at"),
                last_message_preview=r.get("last_message_preview"),
            )
        )
    return out


@router.get("/threads/{thread_id}", response_model=ChatThreadDetail)
async def get_thread(thread_id: str, user_id: str = Depends(get_current_user_id)):
    thread = load_thread(user_id=user_id, thread_id=thread_id, message_limit=800)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    msgs_raw = thread.get("messages") if isinstance(thread, dict) else []
    msgs: list[StoredChatMessage] = []
    if isinstance(msgs_raw, list):
        for m in msgs_raw:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            role = (m.get("role") or "").strip().lower()
            if role not in ("user", "assistant"):
                continue
            msgs.append(
                StoredChatMessage(
                    id=str(m.get("id")),
                    role=role,  # type: ignore[arg-type]
                    content=m.get("content") or "",
                    created_at=m.get("created_at"),
                    thumb=m.get("thumb"),
                )
            )
    return ChatThreadDetail(id=str(thread.get("id")), title=thread.get("title"), messages=msgs)


@router.post("/messages/{message_id}/thumb", response_model=ThumbResponse)
async def set_thumb(message_id: str, request: ThumbRequest, user_id: str = Depends(get_current_user_id)):
    ok = set_assistant_message_thumb(user_id=user_id, message_id=message_id, thumb=request.thumb)
    if not ok:
        raise HTTPException(status_code=400, detail="Unable to update thumb")
    return ThumbResponse(success=True, thumb=request.thumb)
