import logging

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.config import CoachUserConfig
from app.services.linear_service import LinearError, create_feedback_issue
from app.services.chat_history_service import format_thread_transcript_markdown, load_thread

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/feedback", tags=["feedback"], dependencies=[Depends(get_current_user)])


class FeedbackCategory(str):
    pass


class FeedbackRequest(BaseModel):
    location: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=40)
    summary: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=4000)
    client_path: str | None = Field(default=None, max_length=500)
    chat_thread_id: str | None = Field(default=None, max_length=64)
    chat_message_id: str | None = Field(default=None, max_length=64)


class FeedbackResponse(BaseModel):
    success: bool
    linear_issue_id: str | None = None
    linear_issue_url: str | None = None


@router.post("", response_model=FeedbackResponse)
async def submit_feedback(
    request: FeedbackRequest,
    user: CoachUserConfig = Depends(get_current_user),
    user_agent: str | None = Header(default=None, alias="User-Agent"),
):
    try:
        if "/" in request.location:
            page, subpage = [p.strip() for p in request.location.split("/", 1)]
        else:
            page = request.location.strip()
            subpage = "unknown"

        conversation_markdown = None
        thread_id = (request.chat_thread_id or "").strip() or None
        if thread_id:
            thread = load_thread(user_id=user.user_id, thread_id=thread_id, message_limit=120)
            if thread:
                conversation_markdown = format_thread_transcript_markdown(thread=thread, max_messages=30, max_chars=8000)

        created = create_feedback_issue(
            user_id=user.user_id,
            page=page,
            subpage=subpage,
            category=request.category,
            summary=request.summary,
            message=request.message,
            client_path=request.client_path,
            user_agent=user_agent,
            chat_thread_id=thread_id,
            chat_message_id=(request.chat_message_id or "").strip() or None,
            conversation_markdown=conversation_markdown,
        )
        return FeedbackResponse(success=True, linear_issue_id=created["id"], linear_issue_url=created["url"])
    except LinearError as e:
        # Don't leak configuration details beyond a human-friendly message.
        logger.warning("Feedback submission failed (Linear): %s", str(e))
        raise HTTPException(status_code=500, detail="Feedback logging is temporarily unavailable")
    except Exception as e:
        logger.exception("Feedback submission failed: %s", e)
        raise HTTPException(status_code=500, detail="Feedback submission failed")

