"""Signed session cookies for the dashboard. The cookie holds only the account id."""

import uuid

from itsdangerous import BadSignature, URLSafeTimedSerializer

_SALT = "relay.session.v1"


class SessionCodec:
    def __init__(self, secret_key: str, max_age_s: int) -> None:
        self._serializer = URLSafeTimedSerializer(secret_key, salt=_SALT)
        self._max_age_s = max_age_s

    def encode(self, account_id: uuid.UUID) -> str:
        return self._serializer.dumps(str(account_id))

    def decode(self, token: str) -> uuid.UUID | None:
        """Return the account id, or None if the token is forged, malformed or expired."""
        try:
            raw = self._serializer.loads(token, max_age=self._max_age_s)
            return uuid.UUID(str(raw))
        except (BadSignature, ValueError):
            return None
