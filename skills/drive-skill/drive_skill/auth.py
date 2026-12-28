"""OAuth2 credentials for the Drive API (design §4.1, §5.2).

Reuses the token written by the Hermes Google Workspace skill
(``$HERMES_HOME/google_token.json``), which already grants the full
``drive`` scope. This skill never runs its own OAuth flow; set the token
up with the Workspace skill's ``setup.py`` instead.
"""

import json
import os
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
TOKEN_PATH_ENV = "DRIVE_TOKEN_PATH"
TOKEN_FILENAME = "google_token.json"


def default_token_path() -> Path:
    env = os.environ.get(TOKEN_PATH_ENV)
    if env:
        return Path(env)
    home = os.environ.get("HERMES_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".hermes"
    return base / TOKEN_FILENAME


class DriveAuth:
    """Loads and refreshes Google OAuth2 credentials for Drive."""

    def __init__(self, token_path: str | None = None):
        self._token_path = Path(token_path) if token_path else default_token_path()
        self._creds: Credentials | None = None

    @property
    def token_path(self) -> Path:
        return self._token_path

    def get_credentials(self) -> Credentials | None:
        """Return valid credentials, or None when the token is missing/unrefreshable.

        Raises PermissionError if the token lacks the drive scope.
        """
        if self._creds and self._creds.valid:
            return self._creds
        if not self._token_path.exists():
            return None

        payload = json.loads(self._token_path.read_text())
        scopes = payload.get("scopes") or []
        if isinstance(scopes, str):
            scopes = scopes.split()
        if DRIVE_SCOPE not in scopes:
            raise PermissionError(
                f"Token at {self._token_path} lacks the drive scope ({DRIVE_SCOPE}). "
                "Report this to the user; do not create or refresh token files."
            )

        # scopes=None keeps the token's own granted scopes on refresh.
        creds = Credentials.from_authorized_user_info(payload)
        if not creds.valid and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                return None
        self._creds = creds if creds.valid else None
        return self._creds

    def is_authenticated(self) -> bool:
        return self.get_credentials() is not None

    def status(self) -> dict:
        try:
            ok = self.is_authenticated()
            error = None
        except PermissionError as e:
            ok, error = False, str(e)
        return {"authenticated": ok, "token_path": str(self._token_path), "error": error}
