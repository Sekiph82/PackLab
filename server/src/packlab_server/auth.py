"""Bearer-token principals and department permissions, checked on the server for every call.

PL-0506 swaps the static token file for OIDC validation; ``Principal`` and ``ROLE_PERMISSIONS``
stay the same.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "design": frozenset({"read", "read_drafts", "edit", "release", "observe", "upload"}),
    # PL-0514: each department writes only its own records; design keeps edit and release
    "production": frozenset({"read", "observe", "record_production"}),
    "qc": frozenset({"read", "observe", "record_qc"}),
    "warehouse": frozenset({"read", "observe"}),
    "admin": frozenset(
        {"read", "read_drafts", "edit", "release", "observe", "upload", "force_checkin"}
    ),
}


class AuthError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Principal:
    user: str
    role: str
    roles: tuple[str, ...] = ()  # every department role (OIDC): permissions are their union

    def can(self, permission: str) -> bool:
        return any(
            permission in ROLE_PERMISSIONS.get(role, frozenset())
            for role in (self.role, *self.roles)
        )


class Authenticator(Protocol):
    def authenticate(self, authorization: str | None) -> Principal: ...


class TokenRegistry:
    """Tokens are kept only as SHA-256 hashes: ``{"<sha256 of token>": {"user", "role"}}``."""

    def __init__(self, entries: dict[str, dict[str, str]]) -> None:
        self._entries: dict[str, Principal] = {}
        for token_hash, entry in entries.items():
            role = entry.get("role", "")
            user = entry.get("user", "")
            reserved = user.startswith(("idp:", "service:"))  # OIDC principal names
            if role not in ROLE_PERMISSIONS or not user or reserved or len(token_hash) != 64:
                raise AuthError(f"invalid token entry for user {user!r}")
            self._entries[token_hash.lower()] = Principal(user=user, role=role)

    @classmethod
    def from_file(cls, path: Path) -> TokenRegistry:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def authenticate(self, authorization: str | None) -> Principal:
        if not authorization or not authorization.startswith("Bearer "):
            raise AuthError("bearer_token_required")
        presented = self.hash_token(authorization[len("Bearer ") :].strip())
        for token_hash, principal in self._entries.items():
            if hmac.compare_digest(token_hash, presented):
                return principal
        raise AuthError("invalid_token")


__all__ = ["ROLE_PERMISSIONS", "AuthError", "Authenticator", "Principal", "TokenRegistry"]
