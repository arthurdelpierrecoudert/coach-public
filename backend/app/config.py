import os
import re
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class CoachUserConfig:
    user_id: str
    supabase_uid: str
    garmin_email: str
    garmin_password: str


_USER_ID_RE = re.compile(r"^[a-z0-9_-]+$")


class Settings:
    def __init__(self) -> None:
        self.COACH_ENV: str = (os.environ.get("COACH_ENV", "development") or "development").strip().lower()
        # Safety valve. Default: secure (do not allow public single-user/no-auth deployments).
        self.COACH_ALLOW_INSECURE_SINGLE_USER: bool = (os.environ.get("COACH_ALLOW_INSECURE_SINGLE_USER", "") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "y",
            "on",
        }

        self.GARMIN_EMAIL: str = os.environ.get("GARMIN_EMAIL", "")
        self.GARMIN_PASSWORD: str = os.environ.get("GARMIN_PASSWORD", "")
        # Where Garmin OAuth tokens are stored on disk.
        # In multi-user mode we store tokens under a per-user subdirectory to avoid cross-user token reuse.
        self.GARMIN_TOKEN_ROOT: str = os.environ.get("GARMIN_TOKEN_ROOT", "~/.garminconnect/coach")
        self.SUPABASE_URL: str = os.environ.get("SUPABASE_URL", "")
        self.SUPABASE_SERVICE_ROLE_KEY: str = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        self.OPENAI_API_KEY: str = os.environ.get("OPENAI_API_KEY", "")
        # Training plan generation model (keep chat model settings separate/unchanged)
        self.OPENAI_TRAINING_MODEL: str = os.environ.get("OPENAI_TRAINING_MODEL", "gpt-5.2")
        # LLM pricing (used for telemetry). Keep versioned so historical costs remain stable.
        # Expected rates JSON shape:
        # {"gpt-5.2":{"input_usd_per_1m_tokens":10.0,"output_usd_per_1m_tokens":30.0}}
        self.OPENAI_PRICING_VERSION: str = os.environ.get("OPENAI_PRICING_VERSION", "manual_v1")
        self.OPENAI_PRICING_RATES_JSON: str = os.environ.get("OPENAI_PRICING_RATES_JSON", "")
        # For MVP, single-user mode — user_id is a fixed string
        self.DEFAULT_USER_ID: str = os.environ.get("DEFAULT_USER_ID", "default_user")

        # CORS (backend → browser)
        # Comma-separated list, e.g. "http://localhost:3000,https://your-app.vercel.app"
        self.CORS_ALLOW_ORIGINS: str = os.environ.get("CORS_ALLOW_ORIGINS", "http://localhost:3000")
        self._cors_allow_origins: list[str] = [
            o.strip() for o in (self.CORS_ALLOW_ORIGINS or "").split(",") if o.strip()
        ]

        # Admin access (internal user_ids, not Supabase UIDs).
        # Comma-separated list, e.g. "arthur".
        self.COACH_ADMIN_USER_IDS: str = os.environ.get("COACH_ADMIN_USER_IDS", "")
        self._admin_user_ids: set[str] = {
            u.strip().lower() for u in (self.COACH_ADMIN_USER_IDS or "").split(",") if u.strip()
        }

        # Linear (feedback)
        self.LINEAR_API_KEY: str = os.environ.get("LINEAR_API_KEY", "")
        self.LINEAR_TEAM_ID: str = os.environ.get("LINEAR_TEAM_ID", "")
        self.LINEAR_PROJECT_ID: str = os.environ.get("LINEAR_PROJECT_ID", "")
        self.LINEAR_LABEL_BUG_ID: str = os.environ.get("LINEAR_LABEL_BUG_ID", "")
        self.LINEAR_LABEL_IMPROVEMENT_ID: str = os.environ.get("LINEAR_LABEL_IMPROVEMENT_ID", "")

        self._coach_users_raw: str | None = os.environ.get("COACH_USERS")
        self._multi_user_enabled: bool = False
        self._users_by_supabase_uid: dict[str, CoachUserConfig] = {}
        self._users_by_user_id: dict[str, CoachUserConfig] = {}

        if self._coach_users_raw is not None:
            raw = self._coach_users_raw.strip()
            if raw == "":
                raise ValueError(
                    "COACH_USERS is set but empty. Either unset COACH_USERS (single-user mode) "
                    "or set it to a comma-separated list like 'arthur,zack'."
                )
            self._load_multi_user_registry(raw)
            self._multi_user_enabled = True

        # Hosted deployments should never run in insecure single-user mode by accident.
        if self.COACH_ENV == "production" and not self._multi_user_enabled and not self.COACH_ALLOW_INSECURE_SINGLE_USER:
            raise ValueError(
                "In production, COACH_USERS must be set (multi-user/auth-required mode). "
                "To intentionally run without auth (not recommended), set COACH_ALLOW_INSECURE_SINGLE_USER=true."
            )

    @property
    def multi_user_enabled(self) -> bool:
        return self._multi_user_enabled

    @property
    def cors_allow_origins(self) -> list[str]:
        return self._cors_allow_origins

    def resolve_user(self, supabase_uid: str) -> CoachUserConfig | None:
        """
        Resolve a Supabase Auth UID (JWT `sub`) to the configured internal `user_id`
        and Garmin credentials.

        - Multi-user mode: returns None if the UID is not allowed/configured.
        - Single-user mode: returns the legacy DEFAULT_USER_ID + GARMIN creds.
        """
        uid = supabase_uid.strip()
        if uid == "":
            return None

        if self._multi_user_enabled:
            return self._users_by_supabase_uid.get(uid)

        return CoachUserConfig(
            user_id=self.DEFAULT_USER_ID,
            supabase_uid=uid,
            garmin_email=self.GARMIN_EMAIL,
            garmin_password=self.GARMIN_PASSWORD,
        )

    def is_admin_user_id(self, user_id: str | None) -> bool:
        uid = (user_id or "").strip().lower()
        if not uid:
            return False
        return uid in self._admin_user_ids

    def _load_multi_user_registry(self, raw: str) -> None:
        user_ids = [u.strip() for u in raw.split(",") if u.strip()]
        if not user_ids:
            raise ValueError("COACH_USERS did not contain any user_ids.")

        # Validate internal user_id slugs and uniqueness.
        seen_user_ids: set[str] = set()
        for user_id in user_ids:
            if user_id != user_id.lower():
                raise ValueError(f"Invalid user_id '{user_id}' in COACH_USERS: must be lowercase.")
            if " " in user_id:
                raise ValueError(f"Invalid user_id '{user_id}' in COACH_USERS: spaces are not allowed.")
            if _USER_ID_RE.fullmatch(user_id) is None:
                raise ValueError(
                    f"Invalid user_id '{user_id}' in COACH_USERS: use only a-z, 0-9, '_' or '-'."
                )
            if user_id in seen_user_ids:
                raise ValueError(f"Duplicate user_id '{user_id}' in COACH_USERS.")
            seen_user_ids.add(user_id)

        # Load each user's required env vars and validate uniqueness of Supabase UIDs.
        for user_id in user_ids:
            env_user = user_id.upper()
            uid_var = f"COACH_USER_{env_user}_SUPABASE_UID"
            email_var = f"COACH_USER_{env_user}_GARMIN_EMAIL"
            password_var = f"COACH_USER_{env_user}_GARMIN_PASSWORD"

            supabase_uid = os.environ.get(uid_var, "").strip()
            garmin_email = os.environ.get(email_var, "").strip()
            garmin_password = os.environ.get(password_var, "").strip()

            if not supabase_uid:
                raise ValueError(f"Missing required env var: {uid_var}")
            if not garmin_email:
                raise ValueError(f"Missing required env var: {email_var}")
            if not garmin_password:
                raise ValueError(f"Missing required env var: {password_var}")

            if supabase_uid in self._users_by_supabase_uid:
                existing = self._users_by_supabase_uid[supabase_uid].user_id
                raise ValueError(
                    "Duplicate Supabase UID configured for multiple users: "
                    f"'{existing}' and '{user_id}'."
                )

            cfg = CoachUserConfig(
                user_id=user_id,
                supabase_uid=supabase_uid,
                garmin_email=garmin_email,
                garmin_password=garmin_password,
            )
            self._users_by_supabase_uid[supabase_uid] = cfg
            self._users_by_user_id[user_id] = cfg


settings = Settings()
