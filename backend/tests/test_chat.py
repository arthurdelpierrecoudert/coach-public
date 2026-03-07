"""Manual chat endpoint tester (Task 3.3).

Runs a few real HTTP requests against the running backend to validate:
- POST /api/chat returns JSON with a `response` string
- optional focused-activity analysis works with `garmin_activity_id`
- follow-up continuity works when passing `conversation_history`

Usage:
  ./venv/bin/python test_chat.py
  ./venv/bin/python test_chat.py --base-url http://localhost:8000
  ./venv/bin/python test_chat.py --activity-id 21801656685
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any
import socket


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def http_get_json(url: str, timeout_s: float) -> Any:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        raise RuntimeError(f"GET {url} failed: HTTP {e.code}. body={body!r}") from e
    except Exception as e:
        raise RuntimeError(f"GET {url} failed: {e}") from e


def http_post_json(url: str, payload: dict[str, Any], timeout_s: float) -> Any:
    data = _json_dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        method="POST",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except socket.timeout as e:
        raise RuntimeError(
            f"POST {url} failed: timed out after {timeout_s:.0f}s (the model may still be generating; "
            f"try a larger --timeout, e.g. --timeout 120)"
        ) from e
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        raise RuntimeError(f"POST {url} failed: HTTP {e.code}. body={body!r}") from e
    except Exception as e:
        raise RuntimeError(f"POST {url} failed: {e}") from e


def _assert_response_shape(obj: Any) -> str:
    if not isinstance(obj, dict):
        raise AssertionError(f"Expected dict JSON, got {type(obj).__name__}")
    response = obj.get("response")
    if not isinstance(response, str) or not response.strip():
        raise AssertionError("Expected non-empty string field `response`")
    return response


def _pick_activity_id(base_url: str, timeout_s: float) -> int | None:
    """Try to pick a running activity id from GET /api/activities."""
    try:
        # Use activity_type=running to match app semantics (may include trail runs depending on preferences).
        activities = http_get_json(f"{base_url}/api/activities?limit=10&activity_type=running", timeout_s=timeout_s)
    except Exception:
        return None
    if not isinstance(activities, list):
        return None
    for row in activities:
        if not isinstance(row, dict):
            continue
        aid = row.get("garmin_activity_id")
        if isinstance(aid, int):
            return aid
        if isinstance(aid, str) and aid.isdigit():
            return int(aid)
    return None


def interactive_chat(base_url: str, timeout_s: float, activity_id: int | None) -> int:
    """Interactive loop: type exactly what a user would type in chat."""
    chat_url = f"{base_url}/api/chat"
    history: list[dict[str, str]] = []

    print(f"Base URL: {base_url}")
    print(f"Chat URL: {chat_url}")
    print("Interactive chat mode. Commands: /exit, /reset, /activity <id>, /activity off, /timeout <seconds>")

    # Light sanity check
    try:
        health = http_get_json(f"{base_url}/health", timeout_s=timeout_s)
        if not (isinstance(health, dict) and health.get("status") == "ok"):
            raise AssertionError(f"Unexpected /health payload: {health!r}")
    except Exception as e:
        print(f"FAIL health check: {e}")
        return 2

    while True:
        try:
            user_text = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            return 0

        if not user_text:
            continue

        if user_text.startswith("/"):
            parts = user_text.split()
            cmd = parts[0].lower()
            if cmd in ("/exit", "/quit"):
                return 0
            if cmd == "/reset":
                history = []
                print("History cleared.")
                continue
            if cmd == "/activity":
                if len(parts) == 2 and parts[1].lower() in ("off", "none"):
                    activity_id = None
                    print("Activity focus: off")
                    continue
                if len(parts) == 2 and parts[1].isdigit():
                    activity_id = int(parts[1])
                    print(f"Activity focus set to garmin_activity_id={activity_id}")
                    continue
                print("Usage: /activity <id>  OR  /activity off")
                continue
            if cmd == "/timeout":
                if len(parts) == 2:
                    try:
                        new_timeout = float(parts[1])
                        if new_timeout <= 0:
                            raise ValueError()
                        timeout_s = new_timeout
                        print(f"Timeout set to {timeout_s:.0f}s")
                        continue
                    except ValueError:
                        pass
                print("Usage: /timeout <seconds>  (e.g. /timeout 120)")
                continue

            print("Unknown command. Commands: /exit, /reset, /activity <id>, /activity off, /timeout <seconds>")
            continue

        payload: dict[str, Any] = {
            "message": user_text,
            # The backend will truncate to last 1–2 turns; we keep short here too.
            "conversation_history": history[-4:],
        }
        if activity_id is not None:
            payload["garmin_activity_id"] = activity_id

        try:
            res = http_post_json(chat_url, payload, timeout_s=timeout_s)
            assistant_text = _assert_response_shape(res)
        except Exception as e:
            print(f"\n[error] {e}")
            continue

        print("\nAssistant:\n")
        print(assistant_text.rstrip())

        history.append({"role": "user", "content": user_text})
        history.append({"role": "assistant", "content": assistant_text})


def _print_chat_response_as_user_sees_it(label: str, response_text: str) -> None:
    print(f"\n[{label}] Chat response text:\n")
    print(response_text.rstrip())
    print("\n" + ("-" * 60))


def run_tests(base_url: str, activity_id: int | None, timeout_s: float, only_response: bool) -> int:
    chat_url = f"{base_url}/api/chat"

    print(f"Base URL: {base_url}")
    print(f"Chat URL: {chat_url}")

    # Test 0: health check (helps catch wrong base url)
    try:
        health = http_get_json(f"{base_url}/health", timeout_s=timeout_s)
        if not (isinstance(health, dict) and health.get("status") == "ok"):
            raise AssertionError(f"Unexpected /health payload: {health!r}")
        print("PASS health check")
    except Exception as e:
        print(f"FAIL health check: {e}")
        return 2

    # Test 1: basic summary
    print("\n--- Test 1: Basic (trend summary) ---")
    try:
        res1 = http_post_json(chat_url, {"message": "Summarize my last 4 weeks."}, timeout_s=timeout_s)
        a1 = _assert_response_shape(res1)
        if only_response:
            _print_chat_response_as_user_sees_it("test 1", a1)
        else:
            print(_json_dumps(res1))
        print("PASS test 1")
    except Exception as e:
        print(f"FAIL test 1: {e}")
        return 3

    # Test 2: activity focus (optional)
    chosen_activity_id = activity_id or _pick_activity_id(base_url, timeout_s=timeout_s)
    print("\n--- Test 2: Activity focus (optional) ---")
    if chosen_activity_id is None:
        print("SKIP test 2: no activity id provided and none found from /api/activities")
    else:
        try:
            payload2 = {
                "message": "Analyze this run — was my pacing steady?",
                "garmin_activity_id": chosen_activity_id,
            }
            res2 = http_post_json(chat_url, payload2, timeout_s=timeout_s)
            a2 = _assert_response_shape(res2)
            print(f"Using garmin_activity_id={chosen_activity_id}")
            if only_response:
                _print_chat_response_as_user_sees_it("test 2", a2)
            else:
                print(_json_dumps(res2))
            print("PASS test 2")
        except Exception as e:
            print(f"FAIL test 2: {e}")
            return 4

    # Test 3: follow-up continuity
    print("\n--- Test 3: Follow-up continuity ---")
    try:
        payload3 = {
            "message": "How did this compare to the previous week?",
            "conversation_history": [
                {"role": "user", "content": "Summarize my last 4 weeks."},
                {"role": "assistant", "content": a1},
            ],
        }
        res3 = http_post_json(chat_url, payload3, timeout_s=timeout_s)
        a3 = _assert_response_shape(res3)
        if only_response:
            _print_chat_response_as_user_sees_it("test 3", a3)
        else:
            print(_json_dumps(res3))
        print("PASS test 3")
    except Exception as e:
        print(f"FAIL test 3: {e}")
        return 5

    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Test POST /api/chat responses.")
    parser.add_argument("--base-url", default="http://localhost:8000", help="Backend base URL")
    parser.add_argument("--activity-id", type=int, default=None, help="Garmin activity id to focus on")
    parser.add_argument("--timeout", type=float, default=90.0, help="HTTP timeout in seconds")
    parser.add_argument(
        "--only-response",
        action="store_true",
        help="Print only the chat response text (what the UI would show), not the full JSON.",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Interactive mode: type messages like the chat UI and see responses.",
    )
    args = parser.parse_args(argv)
    if args.interactive:
        return interactive_chat(
            base_url=args.base_url.rstrip("/"),
            timeout_s=args.timeout,
            activity_id=args.activity_id,
        )
    return run_tests(
        base_url=args.base_url.rstrip("/"),
        activity_id=args.activity_id,
        timeout_s=args.timeout,
        only_response=args.only_response,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

