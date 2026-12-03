"""OIDC Bearer validation on the PackLab Server (PL-0506).

The company IdP signs short-lived access tokens (authorization code + PKCE for people on the
desktop, client credentials for the FormuLab/ERP-side service accounts). The server checks every
call itself: signature with the IdP's published keys (JWKS), algorithm RS256 or ES256 only,
``iss``, ``aud``, ``exp`` and ``iat``. A person's department roles come from one configured claim
(``roles`` by default, mapped from IdP role/group names); a service account is recognised only by
an ``azp``/``client_id`` the operator listed. Nothing is cached per user, so a role removed at
the IdP is gone with the next token, and an expired token is never honoured.

Real-IdP acceptance (gate E3) is open: tested against a local mock IdP (generated keys).
"""

from __future__ import annotations

import base64
import json
import math
import re
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from .auth import ROLE_PERMISSIONS, AuthError, Principal, TokenRegistry

ALGORITHMS = {"RS256": "RSA", "ES256": "EC"}
MAX_TOKEN_BYTES = 16 * 1024
MAX_JWKS_BYTES = 256 * 1024
JWKS_TTL_S = 3600.0
JWKS_MIN_REFRESH_S = 60.0  # an unknown key id (or a failed fetch) retries at most once a minute
_B64URL = re.compile(r"^[A-Za-z0-9_-]*$")  # JWT parts: unpadded base64url only


def _b64(part: str) -> bytes:
    if not _B64URL.fullmatch(part):
        raise ValueError("not_base64url")
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _int(part: str) -> int:
    return int.from_bytes(_b64(part), "big")


def fetch_jwks(url: str, timeout_s: float = 10.0) -> dict[str, Any]:
    """The IdP's key set over HTTPS (no redirects to plain HTTP: urllib keeps the scheme check
    below on the final URL)."""
    if not url.startswith("https://"):
        raise AuthError("jwks_url_must_be_https")
    with urllib.request.urlopen(url, timeout=timeout_s) as answer:  # noqa: S310 - https only
        if not answer.geturl().startswith("https://"):
            raise AuthError("jwks_url_must_be_https")
        body = answer.read(MAX_JWKS_BYTES + 1)
    if len(body) > MAX_JWKS_BYTES:
        raise AuthError("jwks_too_large")
    return dict(json.loads(body))


@dataclass
class JwksCache:
    """Public keys by ``kid``: from a fixed set, or fetched and refreshed (key rotation)."""

    fetch: Callable[[], Mapping[str, Any]]
    clock: Callable[[], float] = time.monotonic
    _keys: dict[str, Any] = field(default_factory=dict)
    _fetched_at: float = float("-inf")
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def static(cls, jwks: Mapping[str, Any]) -> JwksCache:
        return cls(fetch=lambda: jwks)

    def key(self, kid: str) -> tuple[str, Any]:
        with self._lock:
            age = self.clock() - self._fetched_at
            if age > JWKS_TTL_S or (kid not in self._keys and age > JWKS_MIN_REFRESH_S):
                # ponytail: the fetch holds the lock (bounded by its timeout and the one-a-minute
                # retry below); a background refresh if sign-in latency ever matters
                self._fetched_at = self.clock()  # a failure also waits a minute before retrying
                try:
                    self._load()
                except Exception:  # noqa: BLE001 - IdP down: keep the last good keys
                    if not self._keys:
                        raise AuthError("idp_keys_unavailable") from None
            if kid not in self._keys:
                raise AuthError("unknown_signing_key")
            return self._keys[kid]

    def _load(self) -> None:
        keys: dict[str, Any] = {}
        seen: set[str] = set()
        for jwk in self.fetch().get("keys", []):
            try:
                if jwk.get("use", "sig") != "sig" or not jwk.get("kid"):
                    continue
                kid = str(jwk["kid"])
                if kid in seen:  # one kid, two keys: ambiguous, trust neither
                    keys.pop(kid, None)
                    continue
                seen.add(kid)
                if jwk.get("kty") == "RSA":
                    public = rsa.RSAPublicNumbers(_int(jwk["e"]), _int(jwk["n"])).public_key()
                    if public.key_size < 2048:
                        continue
                    keys[kid] = ("RSA", public)
                elif jwk.get("kty") == "EC" and jwk.get("crv") == "P-256":
                    numbers = ec.EllipticCurvePublicNumbers(
                        _int(jwk["x"]), _int(jwk["y"]), ec.SECP256R1()
                    )
                    keys[kid] = ("EC", numbers.public_key())
            except (KeyError, TypeError, ValueError):
                continue  # one bad key does not disable the others
        self._keys = keys


@dataclass
class OidcAuthenticator:
    issuer: str
    audience: str
    jwks: JwksCache
    role_map: Mapping[str, str]  # IdP role/group name -> PackLab department role
    role_claim: str = "roles"  # dotted path, e.g. "realm_access.roles" (Keycloak)
    # client id -> {"role", "subject"}: the IdP subject of that client's own service-account
    # identity; a token with the client id but another subject (a person) is refused
    service_accounts: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    leeway_s: float = 60.0
    fallback: TokenRegistry | None = None  # static tokens (scripts, tests) beside the IdP
    clock: Callable[[], float] = time.time

    def __post_init__(self) -> None:
        roles = [*self.role_map.values()]
        for client, account in self.service_accounts.items():
            if not isinstance(account, Mapping) or not account.get("subject"):
                raise AuthError(f"service account {client!r} needs a role and a subject")
            roles.append(str(account.get("role", "")))
        for role in roles:
            if role not in ROLE_PERMISSIONS:
                raise AuthError(f"unknown PackLab role {role!r} in the OIDC configuration")

    def authenticate(self, authorization: str | None) -> Principal:
        if not authorization or not authorization.startswith("Bearer "):
            raise AuthError("bearer_token_required")
        token = authorization[len("Bearer ") :].strip()
        if token.count(".") != 2:
            if self.fallback is not None:
                return self.fallback.authenticate(authorization)
            raise AuthError("invalid_token")
        return self._verify(token)

    def _verify(self, token: str) -> Principal:
        if len(token) > MAX_TOKEN_BYTES:
            raise AuthError("invalid_token")
        try:
            head_b64, body_b64, sig_b64 = token.split(".")
            header = json.loads(_b64(head_b64))
            claims = json.loads(_b64(body_b64))
            signature = _b64(sig_b64)
        except (ValueError, TypeError, RecursionError):
            raise AuthError("invalid_token") from None
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise AuthError("invalid_token")
        algorithm = header.get("alg")
        if algorithm not in ALGORITHMS:  # never "none", never HS* with a public key
            raise AuthError("token_algorithm_not_allowed")
        kind, key = self.jwks.key(str(header.get("kid", "")))
        if kind != ALGORITHMS[algorithm]:
            raise AuthError("token_algorithm_not_allowed")
        signed = f"{head_b64}.{body_b64}".encode("ascii")
        try:
            if kind == "RSA":
                key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
            else:
                if len(signature) != 64:
                    raise AuthError("invalid_token_signature")
                der = encode_dss_signature(
                    int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
                )
                key.verify(der, signed, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            raise AuthError("invalid_token_signature") from None
        self._check_claims(claims)
        return self._principal(claims)

    def _check_claims(self, claims: dict[str, Any]) -> None:
        now = self.clock()
        if claims.get("iss") != self.issuer:
            raise AuthError("token_issuer_not_trusted")
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if self.audience not in audiences:
            raise AuthError("token_audience_wrong")
        exp, iat, nbf = claims.get("exp"), claims.get("iat"), claims.get("nbf", 0)
        if not (_time(exp) and _time(iat) and _time(nbf)):
            raise AuthError("token_times_invalid")
        if float(exp) <= now - self.leeway_s:  # type: ignore[arg-type]
            raise AuthError("token_expired")
        if max(float(iat), float(nbf)) > now + self.leeway_s:  # type: ignore[arg-type]
            raise AuthError("token_not_yet_valid")

    def _principal(self, claims: dict[str, Any]) -> Principal:
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise AuthError("token_subject_missing")
        named = (claims.get("azp"), claims.get("client_id"))
        clients = {c for c in named if isinstance(c, str)} & set(self.service_accounts)
        if clients:
            (client,) = clients if len(clients) == 1 else (None,)
            account = self.service_accounts.get(str(client), {})
            if subject != account.get("subject"):  # a person signed in through that client
                raise AuthError("service_client_used_by_another_subject")
            return Principal(user=f"service:{client}", role=str(account["role"]))
        names: Any = claims
        for part in self.role_claim.split("."):
            names = names.get(part) if isinstance(names, dict) else None
        names = [names] if isinstance(names, str) else names if isinstance(names, list) else []
        roles = sorted(
            {self.role_map[n] for n in names if isinstance(n, str) and n in self.role_map},
            key=lambda role: (-len(ROLE_PERMISSIONS[role]), role),  # widest role first
        )
        if not roles:
            raise AuthError("no_packlab_role")  # authenticated, but nothing to do here
        # "idp:" keeps IdP subjects apart from static-token users and "service:" accounts
        return Principal(user=f"idp:{subject}", role=roles[0], roles=tuple(roles))


def _time(value: object) -> bool:
    """A real, finite NumericDate (never a bool, NaN or infinity)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and abs(value) < 1e11
    )


__all__ = ["ALGORITHMS", "JwksCache", "OidcAuthenticator", "fetch_jwks"]
