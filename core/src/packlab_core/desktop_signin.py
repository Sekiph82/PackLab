"""Desktop sign-in at the company IdP (PL-0506): authorization code + PKCE (S256).

As the POVU contract asks of every desktop (section 7a): the system browser opens the IdP's
login page, the IdP redirects to a one-time receiver on 127.0.0.1 (loopback, random port),
and the code is exchanged for short-lived tokens with the PKCE verifier; no client secret
lives on the desktop. ``state`` binds the answer to this sign-in. ``TokenSource`` gives the
current access token to the PackLab Server and ERP clients and refreshes it before expiry.

Tokens stay in memory: a desktop restart signs in again (persisting the refresh token with
Windows DPAPI is a later step). Tested against a local MOCK IdP; real IdP acceptance (E3) open.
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


def discover(
    issuer: str, *, allow_loopback_http: bool = False, timeout_s: float = 10.0
) -> IdpEndpoints:
    """The IdP's endpoints from ``/.well-known/openid-configuration``; its issuer must match."""
    base = _safe_url(issuer.rstrip("/"), allow_loopback_http)
    request = urllib.request.Request(base + "/.well-known/openid-configuration")
    status, document = _call(request, timeout_s)
    if status != 200 or not isinstance(document, dict) or document.get("issuer") != base:
        raise SignInError("idp_discovery_failed")
    return IdpEndpoints(
        issuer=base,
        authorization_endpoint=_safe_url(
            str(document.get("authorization_endpoint", "")), allow_loopback_http
        ),
        token_endpoint=_safe_url(str(document.get("token_endpoint", "")), allow_loopback_http),
    )


@dataclass
class TokenSet:
    access_token: str
    expires_at: float
    refresh_token: str | None = None
    id_token: str | None = None


class _Receiver(http.server.HTTPServer):
    answer: dict[str, str] | None = None


class _Callback(http.server.BaseHTTPRequestHandler):
    server: _Receiver

    def log_message(self, *_args: object) -> None:
        pass  # the code is a secret: never logged

    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/callback" or self.server.answer is not None:
            self.send_error(404)
            return
        query = urllib.parse.parse_qs(url.query)
        self.server.answer = {k: v[0] for k, v in query.items() if v}
        body = b"<html><body>PackLab sign-in finished. You can close this window.</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def sign_in(
    endpoints: IdpEndpoints,
    client_id: str,
    scope: str = "openid offline_access",
    *,
    audience: str | None = None,
    open_browser: Callable[[str], object] = webbrowser.open,
    timeout_s: float = 300.0,
    clock: Callable[[], float] = time.time,
) -> TokenSet:
    """Interactive sign-in in the system browser; returns the person's tokens."""
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    receiver = _Receiver(("127.0.0.1", 0), _Callback)
    redirect_uri = f"http://127.0.0.1:{receiver.server_address[1]}/callback"
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if audience:
        params["audience"] = audience
    url = endpoints.authorization_endpoint + "?" + urllib.parse.urlencode(params)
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
    if not secrets.compare_digest(answer.get("state", ""), state):
        raise SignInError("signin_state_mismatch")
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
            "client_id": client_id,
            "code_verifier": verifier,
        },
        clock,
    )


def refresh(
    endpoints: IdpEndpoints,
    client_id: str,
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
            "client_id": client_id,
        },
        clock,
    )
    if fresh.refresh_token is None:  # IdPs may keep the old refresh token
        fresh.refresh_token = tokens.refresh_token
    return fresh


class TokenSource:
    """``token()`` for the server/ERP clients: the current access token, refreshed shortly
    before it expires; if refreshing fails the person must sign in again."""

    def __init__(
        self,
        endpoints: IdpEndpoints,
        client_id: str,
        tokens: TokenSet,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.endpoints, self.client_id, self.tokens, self.clock = (
            endpoints,
            client_id,
            tokens,
            clock,
        )
        self._lock = threading.Lock()

    def __call__(self) -> str:
        with self._lock:
            if self.clock() > self.tokens.expires_at - REFRESH_MARGIN_S:
                self.tokens = refresh(self.endpoints, self.client_id, self.tokens, self.clock)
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
        access_token=token,
        expires_at=clock() + float(lifetime),
        refresh_token=refresh_token if isinstance(refresh_token, str) else None,
        id_token=id_token if isinstance(id_token, str) else None,
    )


def _call(request: urllib.request.Request, timeout_s: float) -> tuple[int, Any]:
    try:
        return _exchange(_NO_REDIRECT_OPENER, request, timeout_s)
    except ErpContractError as error:  # unreachable IdP, garbled answer
        raise SignInError("idp_unreachable") from error


def _safe_url(url: str, allow_loopback_http: bool) -> str:
    try:
        return _check_url(url, allow_loopback_http=allow_loopback_http)
    except ErpContractError:
        raise SignInError("idp_url_must_be_https") from None


__all__ = [
    "IdpEndpoints",
    "SignInError",
    "TokenSet",
    "TokenSource",
    "discover",
    "pkce_pair",
    "refresh",
    "sign_in",
]
