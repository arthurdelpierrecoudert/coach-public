import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_LINEAR_GRAPHQL_ENDPOINT = "https://api.linear.app/graphql"


class LinearError(RuntimeError):
    pass


def _linear_headers() -> dict[str, str]:
    api_key = settings.LINEAR_API_KEY.strip()
    if not api_key:
        raise LinearError("Linear is not configured (missing LINEAR_API_KEY)")
    return {
        # Linear personal API keys are sent without "Bearer"
        "Authorization": api_key,
        "Content-Type": "application/json",
    }


def _label_ids_for_category(category: str) -> list[str]:
    c = category.strip().lower()
    if c == "bug":
        label_id = settings.LINEAR_LABEL_BUG_ID.strip()
        return [label_id] if label_id else []
    if c in {"improvement", "improvements"}:
        label_id = settings.LINEAR_LABEL_IMPROVEMENT_ID.strip()
        return [label_id] if label_id else []
    return []


def create_feedback_issue(
    *,
    user_id: str,
    page: str,
    subpage: str,
    category: str,
    summary: str,
    message: str,
    client_path: str | None = None,
    user_agent: str | None = None,
    chat_thread_id: str | None = None,
    chat_message_id: str | None = None,
    conversation_markdown: str | None = None,
) -> dict[str, str | None]:
    team_id = settings.LINEAR_TEAM_ID.strip()
    if not team_id:
        raise LinearError("Linear is not configured (missing LINEAR_TEAM_ID)")

    page_clean = page.strip() or "unknown"
    subpage_clean = subpage.strip() or "unknown"
    category_clean = category.strip() or "Feedback"

    raw_title = (summary or "").strip()
    if not raw_title:
        raw_title = f"[{category_clean}] {page_clean} / {subpage_clean}"
    title = f"[{user_id}] {raw_title}"

    lines: list[str] = []
    lines.append("## Information")
    lines.append("")
    lines.append(f"- **User ID**: `{user_id}`")
    lines.append(f"- **Category**: {category_clean}")
    lines.append(f"- **Location**: {page_clean} / {subpage_clean}")
    lines.append(f"- **Summary**: {raw_title}")
    if client_path:
        lines.append(f"- **Client path**: `{client_path}`")
    if user_agent:
        lines.append(f"- **User agent**: `{user_agent}`")
    if chat_thread_id:
        lines.append(f"- **Chat thread**: `{chat_thread_id}`")
    if chat_message_id:
        lines.append(f"- **Chat message**: `{chat_message_id}`")
    lines.append("")
    lines.append("### Feedback")
    lines.append("")
    lines.append(message.strip())
    if conversation_markdown and conversation_markdown.strip():
        lines.append("")
        lines.append(conversation_markdown.strip())
    description = "\n".join(lines).strip() + "\n"

    label_ids = _label_ids_for_category(category_clean)
    project_id = settings.LINEAR_PROJECT_ID.strip() or None

    mutation = """
      mutation IssueCreate($input: IssueCreateInput!) {
        issueCreate(input: $input) {
          success
          issue {
            id
            url
            title
          }
        }
      }
    """

    input_obj: dict = {
        "teamId": team_id,
        "title": title,
        "description": description,
    }
    if project_id:
        input_obj["projectId"] = project_id
    if label_ids:
        input_obj["labelIds"] = label_ids

    payload = {"query": mutation, "variables": {"input": input_obj}}

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(_LINEAR_GRAPHQL_ENDPOINT, json=payload, headers=_linear_headers())
            resp.raise_for_status()
            body = resp.json()
    except LinearError:
        raise
    except Exception as e:
        logger.exception("Linear request failed: %s", e)
        raise LinearError("Failed to reach Linear API")

    errors = body.get("errors")
    if isinstance(errors, list) and errors:
        logger.warning("Linear GraphQL errors: %s", errors)
        raise LinearError("Linear API returned errors")

    issue_create = (body.get("data") or {}).get("issueCreate") or {}
    if issue_create.get("success") is not True:
        logger.warning("Linear issueCreate unsuccessful: %s", issue_create)
        raise LinearError("Linear issue creation failed")

    issue = issue_create.get("issue") or {}
    issue_id = issue.get("id")
    issue_url = issue.get("url")
    if not issue_id or not isinstance(issue_id, str):
        logger.warning("Linear issueCreate missing issue id: %s", issue)
        raise LinearError("Linear issue creation failed")

    return {"id": issue_id, "url": issue_url if isinstance(issue_url, str) else None}

