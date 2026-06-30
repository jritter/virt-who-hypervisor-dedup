"""Red Hat SSO authentication."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import requests


@dataclass
class TokenProvider:
    """Fetches and caches short-lived Hybrid Cloud Console access tokens."""

    client_id: str
    client_secret: str
    sso_url: str = (
        "https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token"
    )
    scope: str = "api.console"
    _token: str | None = None
    _expires_at: float = 0.0

    @classmethod
    def from_env(cls, **kwargs) -> TokenProvider:
        client_id = os.environ.get("RH_CLIENT_ID", "")
        client_secret = os.environ.get("RH_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            raise SystemExit(
                "RH_CLIENT_ID and RH_CLIENT_SECRET must be set (see .env.example)."
            )
        return cls(client_id=client_id, client_secret=client_secret, **kwargs)

    def get_token(self, force_refresh: bool = False) -> str:
        if not force_refresh and self._token and time.time() < self._expires_at:
            return self._token

        resp = requests.post(
            self.sso_url,
            data={
                "grant_type": "client_credentials",
                "scope": self.scope,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            timeout=30,
        )
        if resp.status_code != 200:
            raise SystemExit(
                f"SSO token request failed ({resp.status_code}): {resp.text}"
            )

        payload = resp.json()
        self._token = payload["access_token"]
        expires_in = int(payload.get("expires_in", 900))
        # Refresh one minute before expiry.
        self._expires_at = time.time() + max(expires_in - 60, 60)
        return self._token

    def auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.get_token()}",
            "Accept": "application/json",
        }
