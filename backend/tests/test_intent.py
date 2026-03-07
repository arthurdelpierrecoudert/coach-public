#!/usr/bin/env python3
"""
Simple intent tester for the Running Coach backend.

Usage:
  cd backend
  source venv/bin/activate
  python test_intent.py

If OPENAI_API_KEY is set in backend/.env the script will call the LLM; otherwise
the keyword fallback classifier will be used.
"""
import json
from dotenv import load_dotenv

load_dotenv(dotenv_path=".env")

from app.config import settings
from app.services.chat_service import build_base_context, detect_intent, orchestrate_reasoning


def main() -> None:
    msg = input("Enter the message you want to classify: ").strip()
    if not msg:
        print("No input provided. Exiting.")
        return

    base = build_base_context(settings.DEFAULT_USER_ID)
    intent = detect_intent(msg)
    constraints = orchestrate_reasoning(intent, base)

    print("\nIntent result:")
    print(json.dumps(intent, indent=2))

    print("\nOrchestrator constraints:")
    print(json.dumps(constraints, indent=2))

    print("\nBase context keys:", list(base.keys()))


if __name__ == "__main__":
    main()

