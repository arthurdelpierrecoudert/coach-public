import logging
import json
from pathlib import Path

import garth
from garminconnect import Garmin

logger = logging.getLogger(__name__)


class GarminConnectClient:
    def __init__(self, token_dir: str | None = None):
        self._client: Garmin | None = None
        self._token_dir = Path(
            token_dir or "~/.garminconnect/coach/default"
        ).expanduser()

    def connect(self, email: str, password: str) -> None:
        self._token_dir.mkdir(parents=True, exist_ok=True)
        identity_path = self._token_dir / "coach_identity.json"

        expected_email = email.strip().lower()
        identity_email: str | None = None
        if identity_path.exists():
            try:
                payload = json.loads(identity_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    val = payload.get("email")
                    if isinstance(val, str) and val.strip():
                        identity_email = val.strip().lower()
            except Exception:
                # If identity is unreadable, ignore it and proceed with normal logic.
                identity_email = None

        # Step 1: Try resuming existing tokens
        resumed = False
        try:
            if identity_email is None or identity_email == expected_email:
                garth.resume(str(self._token_dir))
                resumed = True
                logger.info("Resumed existing Garmin tokens from %s", self._token_dir)
            else:
                logger.warning(
                    "Garmin token dir identity mismatch (dir=%s). Forcing fresh login.",
                    self._token_dir,
                )
        except Exception:
            logger.info("No existing tokens found, will do fresh login")

        # Step 2: Fresh login if needed
        if not resumed:
            # Clear any stale tokens if the directory exists but doesn't match the requested account.
            try:
                for p in self._token_dir.glob("*.json"):
                    if p.name != "coach_identity.json":
                        p.unlink(missing_ok=True)
            except Exception:
                logger.warning("Failed to clear stale token files in %s", self._token_dir)

            try:
                garth.login(email, password)
                garth.save(str(self._token_dir))
                try:
                    identity_path.write_text(
                        json.dumps({"email": expected_email}, indent=2),
                        encoding="utf-8",
                    )
                except Exception:
                    logger.warning("Failed to write Garmin token identity file in %s", self._token_dir)
                logger.info("Fresh Garmin login successful, tokens saved")
            except Exception as e:
                logger.error("Garmin login failed: %s", e)
                raise

        # Step 3: Initialize the garminconnect client with tokens
        self._client = Garmin()
        try:
            self._client.login(tokenstore=str(self._token_dir))
            logger.info("Garmin client initialized with token store")
        except Exception:
            # If token-based login fails, do fresh login again
            logger.warning("Token-based login failed, retrying fresh login")
            try:
                garth.login(email, password)
                garth.save(str(self._token_dir))
                try:
                    identity_path.write_text(
                        json.dumps({"email": expected_email}, indent=2),
                        encoding="utf-8",
                    )
                except Exception:
                    logger.warning("Failed to write Garmin token identity file in %s", self._token_dir)
                self._client.login(tokenstore=str(self._token_dir))
                logger.info("Fresh login retry successful")
            except Exception as e:
                logger.error("Garmin login retry failed: %s", e)
                raise

    @property
    def client(self) -> Garmin:
        if self._client is None:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._client
