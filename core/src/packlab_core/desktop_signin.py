"""Desktop sign-in at the company IdP (PL-0506): authorization code + PKCE (S256).

As the POVU contract asks of every desktop (section 7a): the system browser opens the IdP's
login page, the IdP redirects to a one-time receiver on 127.0.0.1 (loopback, random port),
and the code is exchanged for short-lived tokens with the PKCE verifier; no client secret
lives on the desktop. ``state`` binds the answer to this sign-in. ``TokenSource`` gives the
current access token to the PackLab Server and ERP clients and refreshes it before expiry.

Tokens live in memory; the Warehouse page keeps the refresh token with Windows DPAPI
(``secure_store``) so a restart need not open the browser again. Tested against a local MOCK IdP; real IdP acceptance (E3) open.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import secrets
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .erp_client import _NO_REDIRECT_OPENER, _check_url, _exchange
from .erp_contract import ErpContractError

REFRESH_MARGIN_S = 60.0
# the IdP refused the refresh token for good (expired, revoked, reused): sign in again.
# Anything else (IdP unreachable, 5xx) is temporary and the refresh token is kept.
INVALID_GRANT = "token_refused: invalid_grant"


class SignInError(Exception):
    pass


def pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge), RFC 7636."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge.rstrip(b"=").decode("ascii")


@dataclass(frozen=True, slots=True)
class IdpEndpoints:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    revocation_endpoint: str | None = None  # RFC 7009, when the IdP announces one
    # RFC 9207: the IdP promises ``iss`` in every authorization response
    authorization_response_iss_parameter_supported: bool = False


def discover(
    issuer: str, *, allow_loopback_http: bool = False, timeout_s: float = 10.0
) -> IdpEndpoints:
    """The IdP's endpoints from ``/.well-known/openid-configuration``; its issuer must match."""
    base = _safe_url(issuer, allow_loopback_http)  # exactly as configured (Auth0 ends in "/")
    request = urllib.request.Request(base.rstrip("/") + "/.well-known/openid-configuration")
    status, document = _call(request, timeout_s)
    if status != 200 or not isinstance(document, dict) or document.get("issuer") != base:
        raise SignInError("idp_discovery_failed")
    return IdpEndpoints(
        issuer=base,
        authorization_endpoint=_safe_url(
            str(document.get("authorization_endpoint", "")), allow_loopback_http
        ),
        token_endpoint=_safe_url(str(document.get("token_endpoint", "")), allow_loopback_http),
        revocation_endpoint=_optional_url(document.get("revocation_endpoint"), allow_loopback_http),
        authorization_response_iss_parameter_supported=(
            document.get("authorization_response_iss_parameter_supported") is True
        ),
    )


@dataclass
class TokenSet:
    """``id_token`` is kept as received and NOT verified: PackLab must not trust its claims
    (identity comes from the access token, which the servers verify)."""

    access_token: str
    expires_at: float
    refresh_token: str | None = None
    id_token: str | None = None


class _Receiver(http.server.HTTPServer):
    answer: dict[str, str] | None = None
    expected_state: bytes = b""


class _Callback(http.server.BaseHTTPRequestHandler):
    server: _Receiver
    timeout = 5  # an idle connection (browser preconnect, a local process) cannot hold it

    def log_message(self, *_args: object) -> None:
        pass  # the code is a secret: never logged

    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/callback" or self.server.answer is not None:
            self.send_error(404)
            return
        query = {
            k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()
        }
        state = query.get("state", "").encode("utf-8", "replace")
        if not secrets.compare_digest(state, self.server.expected_state):
            # not this sign-in's answer (another local process, a stale tab): keep waiting
            self.send_error(400)
            return
        self.server.answer = query
        body = b"<html><body>PackLab sign-in finished. You can close this window.</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def sign_in(
    endpoints: IdpEndpoints,
    app_client_id: str,
    scope: str = "openid offline_access",
    *,
    audience: str | None = None,
    acr_values: str | None = None,
    max_age_s: int | None = None,
    open_browser: Callable[[str], object] = webbrowser.open,
    timeout_s: float = 300.0,
    clock: Callable[[], float] = time.time,
) -> TokenSet:
    """Interactive sign-in in the system browser; returns the person's tokens."""
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    receiver = _Receiver(("127.0.0.1", 0), _Callback)
    receiver.expected_state = state.encode("ascii")
    redirect_uri = f"http://127.0.0.1:{receiver.server_address[1]}/callback"
    params = {
        "response_type": "code",
        "client_id": app_client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if audience:
        params["audience"] = audience
    if acr_values:  # step-up, e.g. "urn:povu:acr:mfa" for ERP device registration
        params["acr_values"] = acr_values
    if max_age_s is not None:  # a fresh authentication (auth_time) for step-up
        if max_age_s < 0:
            raise SignInError("max_age_must_not_be_negative")
        params["max_age"] = str(int(max_age_s))
    joiner = "&" if "?" in endpoints.authorization_endpoint else "?"  # e.g. Azure B2C ?p=
    url = endpoints.authorization_endpoint + joiner + urllib.parse.urlencode(params)
    thread = threading.Thread(target=_serve_until_answer, args=(receiver, timeout_s), daemon=True)
    thread.start()
    try:
        open_browser(url)
        thread.join(timeout_s + 1.0)
    finally:
        receiver.server_close()
    answer = receiver.answer
    if answer is None:
        raise SignInError("signin_timed_out")
    # RFC 9207 (mix-up defence): an ``iss`` must be exactly this IdP's; an IdP that
    # promises ``iss`` must send it. Checked before anything else in the answer is used.
    if "iss" in answer or endpoints.authorization_response_iss_parameter_supported:
        if answer.get("iss") != endpoints.issuer:
            raise SignInError("idp_issuer_mismatch")
    if "error" in answer:
        raise SignInError("idp_refused: " + answer["error"][:60])
    code = answer.get("code", "")
    if not code:
        raise SignInError("signin_no_code")
    return _token_request(
        endpoints,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": app_client_id,
            "code_verifier": verifier,
        },
        clock,
    )


def refresh(
    endpoints: IdpEndpoints,
    app_client_id: str,
    tokens: TokenSet,
    clock: Callable[[], float] = time.time,
) -> TokenSet:
    if not tokens.refresh_token:
        raise SignInError("signin_required")
    fresh = _token_request(
        endpoints,
        {
            "grant_type": "refresh_token",
            "refresh_token": tokens.refresh_token,
            "client_id": app_client_id,
        },
        clock,
    )
    if fresh.refresh_token is None:  # IdPs may keep the old refresh token
        fresh.refresh_token = tokens.refresh_token
    return fresh


def revoke(
    endpoints: IdpEndpoints, app_client_id: str, refresh_token: str, timeout_s: float = 10.0
) -> bool:
    """Sign out at the IdP too (RFC 7009): revoke the refresh token so a copy left anywhere
    can no longer be used. Best effort: False when the IdP has no revocation endpoint, is
    unreachable or refuses; signing out on this computer never depends on it."""
    if not endpoints.revocation_endpoint or not refresh_token:
        return False
    form = {"token": refresh_token, "token_type_hint": "refresh_token", "client_id": app_client_id}
    request = urllib.request.Request(
        endpoints.revocation_endpoint,
        data=urllib.parse.urlencode(form).encode("ascii"),
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    try:
        status, _answer = _call(request, timeout_s)
    except SignInError:
        return False
    return status == 200  # RFC 7009: 200 also for a token that was already invalid


class TokenSource:
    """``token()`` for the server/ERP clients: the current access token, refreshed shortly
    before it expires; if refreshing fails the person must sign in again."""

    def __init__(
        self,
        endpoints: IdpEndpoints,
        app_client_id: str,
        tokens: TokenSet,
        clock: Callable[[], float] = time.time,
        on_refresh: Callable[[TokenSet], None] | None = None,
    ) -> None:
        self.endpoints, self.app_client_id, self.tokens, self.clock = (
            endpoints,
            app_client_id,
            tokens,
            clock,
        )
        # e.g. keep a rotated refresh token in the secure store; refresh_token None: forget it
        self.on_refresh = on_refresh
        self._lock = threading.Lock()

    def revoke(self) -> bool:
        """Revoke the current refresh token at the IdP (best effort). Under the same lock as
        refreshing: a refresh in progress finishes first, so its rotated token is revoked."""
        with self._lock:
            token = self.tokens.refresh_token
            return revoke(self.endpoints, self.app_client_id, token) if token else False

    def __call__(self) -> str:
        with self._lock:
            if self.clock() > self.tokens.expires_at - REFRESH_MARGIN_S:
                try:
                    fresh = refresh(self.endpoints, self.app_client_id, self.tokens, self.clock)
                except SignInError as error:
                    if str(error) == INVALID_GRANT:
                        # refused for good: never asked again (next call: signin_required),
                        # and ``on_refresh`` sees no refresh token, so the saved one goes too
                        self.tokens = TokenSet(self.tokens.access_token, self.tokens.expires_at)
                        if self.on_refresh is not None:
                            self.on_refresh(self.tokens)
                    raise  # any other error keeps the refresh token for the next try
                self.tokens = fresh
                if self.on_refresh is not None:
                    self.on_refresh(self.tokens)
            return self.tokens.access_token


def _serve_until_answer(receiver: _Receiver, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    receiver.timeout = 0.5
    while receiver.answer is None and time.monotonic() < deadline:
        receiver.handle_request()


def _token_request(
    endpoints: IdpEndpoints, form: dict[str, str], clock: Callable[[], float]
) -> TokenSet:
    request = urllib.request.Request(
        endpoints.token_endpoint,
        data=urllib.parse.urlencode(form).encode("ascii"),
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    status, answer = _call(request, 30.0)
    token = answer.get("access_token") if isinstance(answer, dict) else None
    if status != 200 or not isinstance(token, str) or not token:
        error = answer.get("error") if isinstance(answer, dict) else None
        raise SignInError("token_refused" + (f": {error}"[:60] if isinstance(error, str) else ""))
    lifetime = answer.get("expires_in", 300)
    lifetime = lifetime if isinstance(lifetime, (int, float)) and 0 < lifetime < 86400 else 300
    refresh_token = answer.get("refresh_token")
    id_token = answer.get("id_token")
    return TokenSet(
        token,
        clock() + float(lifetime),
        refresh_token if isinstance(refresh_token, str) else None,
        id_token if isinstance(id_token, str) else None,
    )


def _call(request: urllib.request.Request, timeout_s: float) -> tuple[int, Any]:
    try:
        return _exchange(_NO_REDIRECT_OPENER, request, timeout_s)
    except ErpContractError as error:  # unreachable IdP, garbled answer
        raise SignInError("idp_unreachable") from error


def _optional_url(url: object, allow_loopback_http: bool) -> str | None:
    if not isinstance(url, str) or not url:
        return None
    try:
        return _safe_url(url, allow_loopback_http)
    except SignInError:  # an unsafe revocation URL is ignored, never used
        return None


def _safe_url(url: str, allow_loopback_http: bool) -> str:
    try:
        return _check_url(url, allow_loopback_http=allow_loopback_http)
    except ErpContractError:
        raise SignInError("idp_url_must_be_https") from None


__all__ = [
    "INVALID_GRANT",
    "IdpEndpoints",
    "SignInError",
    "TokenSet",
    "TokenSource",
    "discover",
    "pkce_pair",
    "refresh",
    "revoke",
    "sign_in",
]
