"""PL-0506: IdP Bearer tokens on the PackLab Server, against a local MOCK IdP (generated keys)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from packlab_server.api import PackLabServer
from packlab_server.auth import AuthError, TokenRegistry
from packlab_server.oidc import JwksCache, OidcAuthenticator
from packlab_server.store import LibraryStore

ISSUER = "https://idp.example.test/realms/povu"
AUDIENCE = "packlab-server"
NOW = 1_800_000_000.0
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _uint(value: int, size: int | None = None) -> str:
    length = size or (value.bit_length() + 7) // 8
    return _b64(value.to_bytes(length, "big"))


def _jwks(rsa_kid: str = "r1") -> dict[str, Any]:
    rn = RSA_KEY.public_key().public_numbers()
    en = EC_KEY.public_key().public_numbers()
    return {
        "keys": [
            {"kty": "RSA", "kid": rsa_kid, "use": "sig", "n": _uint(rn.n), "e": _uint(rn.e)},
            {"kty": "EC", "kid": "e1", "crv": "P-256", "x": _uint(en.x, 32), "y": _uint(en.y, 32)},
        ]
    }


def _token(claims: dict[str, Any], alg: str = "RS256", kid: str = "r1") -> str:
    head = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    signed = f"{head}.{body}".encode()
    if alg == "RS256":
        signature = RSA_KEY.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    elif alg == "ES256":
        r, s = decode_dss_signature(EC_KEY.sign(signed, ec.ECDSA(hashes.SHA256())))
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    elif alg == "HS256":  # the classic confusion attack: HMAC keyed with the public key
        pem = RSA_KEY.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        signature = hmac.new(pem, signed, hashlib.sha256).digest()
    else:
        signature = b""
    return f"{head}.{body}.{_b64(signature)}"


def _claims(**changes: Any) -> dict[str, Any]:
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": [AUDIENCE, "povu-erp-api"],
        "sub": "6f1c2a9e-person",
        "azp": "packlab-desktop",
        "iat": NOW - 10,
        "exp": NOW + 300,
        "realm_access": {"roles": ["packlab-design", "packlab-qc", "offline_access"]},
    }
    claims.update(changes)
    return {k: v for k, v in claims.items() if v is not None}


def _auth(**kwargs: Any) -> OidcAuthenticator:
    options: dict[str, Any] = {
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "jwks": JwksCache.static(_jwks()),
        "role_map": {"packlab-design": "design", "packlab-qc": "qc", "packlab-wh": "warehouse"},
        "role_claim": "realm_access.roles",
        "service_accounts": {"formulab-server": "production"},
        "clock": lambda: NOW,
    }
    options.update(kwargs)
    return OidcAuthenticator(**options)


def test_a_person_gets_the_union_of_their_department_roles() -> None:
    for alg, kid in (("RS256", "r1"), ("ES256", "e1")):
        who = _auth().authenticate("Bearer " + _token(_claims(), alg, kid))
        assert who.user == "6f1c2a9e-person" and set(who.roles) == {"design", "qc"}
        assert who.can("release") and who.can("observe") and not who.can("force_checkin")


def test_a_listed_service_account_gets_its_role_and_nothing_else() -> None:
    claims = _claims(azp="formulab-server", sub="svc-1", realm_access={"roles": []})
    who = _auth().authenticate("Bearer " + _token(claims))
    assert who.user == "service:formulab-server" and who.can("read") and not who.can("edit")


@pytest.mark.parametrize(
    ("token", "code"),
    [
        (_token(_claims(iss="https://evil.example")), "token_issuer_not_trusted"),
        (_token(_claims(aud="povu-erp-api")), "token_audience_wrong"),
        (_token(_claims(exp=NOW - 61)), "token_expired"),
        (_token(_claims(iat=NOW + 600)), "token_not_yet_valid"),
        (_token(_claims(nbf=NOW + 600)), "token_not_yet_valid"),
        (_token(_claims(exp=None)), "token_times_missing"),
        (_token(_claims(sub=None)), "token_subject_missing"),
        (_token(_claims(realm_access={"roles": ["offline_access"]})), "no_packlab_role"),
        (_token(_claims(), alg="none"), "token_algorithm_not_allowed"),
        (_token(_claims(), alg="HS256"), "token_algorithm_not_allowed"),
        (_token(_claims(), alg="ES256", kid="r1"), "token_algorithm_not_allowed"),
        (_token(_claims(), kid="unknown"), "unknown_signing_key"),
        ("a.b.c", "invalid_token"),
        ("not-a-jwt", "invalid_token"),
    ],
)
def test_bad_tokens_are_refused(token: str, code: str) -> None:
    with pytest.raises(AuthError, match=code):
        _auth().authenticate("Bearer " + token)


def test_a_tampered_payload_fails_the_signature() -> None:
    head, _body, signature = _token(_claims()).split(".")
    forged = _b64(json.dumps(_claims(realm_access={"roles": ["packlab-design"]}, sub="x")).encode())
    with pytest.raises(AuthError, match="invalid_token_signature"):
        _auth().authenticate(f"Bearer {head}.{forged}.{signature}")


def test_a_rotated_key_is_fetched_once_and_old_static_tokens_still_work() -> None:
    sets = iter([_jwks("old"), _jwks("r1")])
    ticks = iter([0.0, 0.0, 120.0, 120.0])
    cache = JwksCache(fetch=lambda: next(sets), clock=lambda: next(ticks))
    with pytest.raises(AuthError, match="unknown_signing_key"):
        _auth(jwks=cache).authenticate("Bearer " + _token(_claims()))  # first fetch: old set
    who = _auth(jwks=cache).authenticate("Bearer " + _token(_claims()))  # refetch after 60 s
    assert who.user == "6f1c2a9e-person"
    fallback = TokenRegistry(
        {TokenRegistry.hash_token("script-token"): {"user": "ci", "role": "qc"}}
    )
    assert _auth(fallback=fallback).authenticate("Bearer script-token").user == "ci"


def test_a_misconfigured_role_map_is_refused_at_start() -> None:
    with pytest.raises(AuthError, match="unknown PackLab role"):
        _auth(role_map={"packlab-design": "superuser"})


def test_the_server_answers_idp_tokens(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    server = PackLabServer(("127.0.0.1", 0), store, _auth(clock=lambda: NOW))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1/items"
    try:
        good = urllib.request.Request(
            base, headers={"Authorization": "Bearer " + _token(_claims())}
        )
        with urllib.request.urlopen(good, timeout=5) as answer:
            assert answer.status == 200 and json.loads(answer.read()) == {"items": []}
        expired = _token(_claims(exp=NOW - 3600))
        bad = urllib.request.Request(base, headers={"Authorization": "Bearer " + expired})
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(bad, timeout=5)
        assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        store.close()
