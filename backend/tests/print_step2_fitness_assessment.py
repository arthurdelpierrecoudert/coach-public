"""One-off dev script for Phase 5 training evidence / generation.

Usage:
- Print evidence payload:
  `python backend/print_step2_fitness_assessment.py`
- Print evidence + generate plan:
  `python backend/print_step2_fitness_assessment.py --generate`
"""

from __future__ import annotations

import argparse
import json

from dotenv import load_dotenv

load_dotenv()

from app.config import settings
from app.services.training_plan_generator_service import generate_and_persist_training_plan
from app.services.training_plan_service import build_training_evidence_payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", default=settings.DEFAULT_USER_ID)
    parser.add_argument("--generate", action="store_true")
    args = parser.parse_args()

    payload = build_training_evidence_payload(args.user_id)
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if args.generate:
        res = generate_and_persist_training_plan(args.user_id)
        print(json.dumps({"generated_plan_id": res.get("plan_id")}, indent=2))


if __name__ == "__main__":
    main()

