"""PL-0506: desktop sign-in (authorization code + PKCE) against a local MOCK IdP."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.parse
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from packlab_core.desktop_signin import (
    SignInError,
    TokenSource,
    discover,
    pkce_pair,
    refresh,
    sign_in,
)


class MockIdp(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Idp)
        self.codes: dict[str, dict[str, str]] = {}
        self.refreshes = 0
        self.tamper_state = False
        self.deny = False

    @property
    def issuer(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Idp(BaseHTTPRequestHandler):
    server: MockIdp

    def log_message(self, *_args: object) -> None:
        pass

    def _json(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/.well-known/openid-configuration":
            base = self.server.issuer
            self._json(
                200,
                {
                    "issuer": base,
                    "authorization_endpoint": base + "/authorize",
                    "token_endpoint": base + "/token",
                },
            )
            return
        if url.path != "/authorize":
            self._json(404, {"error": "not_found"})
            return
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        assert query["code_challenge_method"] == "S256" and query["response_type"] == "code"
        code = "code-" + query["state"][:8]
        self.server.codes[code] = query
        answer = {"state": "forged" if self.server.tamper_state else query["state"]}
        answer.update({"error": "access_denied"} if self.server.deny else {"code": code})
        self.send_response(302)
        self.send_header("Location", query["redirect_uri"] + "?" + urllib.parse.urlencode(answer))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
        if form["grant_type"] == "authorization_code":
            sent = self.server.codes.pop(form["code"], None)
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if (
                not sent
                or sent["code_challenge"] != challenge
                or sent["redirect_uri"] != form["redirect_uri"]
            ):
                self._json(400, {"error": "invalid_grant"})
                return
            self._json(200, {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 300})
        elif form["grant_type"] == "refresh_token" and form["refresh_token"] == "rt-1":
            self.server.refreshes += 1
            self._json(200, {"access_token": f"at-r{self.server.refreshes}", "expires_in": 300})
        else:
            self._json(400, {"error": "invalid_grant"})


@pytest.fixture()
def idp() -> Iterator[MockIdp]:
    server = MockIdp()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _browser(url: str) -> None:
    """The system browser: follows the IdP's redirect to the loopback receiver."""
    threading.Thread(
        target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True
    ).start()


def test_pkce_pair_is_s256() -> None:
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert challenge == expected.decode()


def test_sign_in_and_refresh_against_a_mock_idp(idp: MockIdp) -> None:
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    tokens = sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=10)
    assert tokens.access_token == "at-1" and tokens.refresh_token == "rt-1"
    now = [tokens.expires_at - 30]  # inside the refresh margin
    source = TokenSource(endpoints, "packlab-desktop", tokens, clock=lambda: now[0])
    assert source() == "at-r1" and source.tokens.refresh_token == "rt-1"  # kept by the IdP
    now[0] = source.tokens.expires_at - 200
    assert source() == "at-r1"  # still fresh: no new refresh
    assert idp.refreshes == 1


@pytest.mark.parametrize(
    ("setting", "code"), [("tamper_state", "state_mismatch"), ("deny", "idp_refused")]
)
def test_a_forged_or_refused_answer_is_not_accepted(idp: MockIdp, setting: str, code: str) -> None:
    setattr(idp, setting, True)
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    with pytest.raises(SignInError, match=code):
        sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=10)


def test_the_idp_must_be_https_and_honest_about_its_issuer(idp: MockIdp) -> None:
    with pytest.raises(SignInError, match="https"):
        discover(idp.issuer)  # plain http without the test-only loopback allowance
    with pytest.raises(SignInError, match="discovery"):
        discover(idp.issuer + "/other", allow_loopback_http=True)
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    with pytest.raises(SignInError, match="signin_timed_out"):
        sign_in(endpoints, "packlab-desktop", open_browser=lambda _url: None, timeout_s=1)
    tokens: Any = type("T", (), {"refresh_token": None})()
    with pytest.raises(SignInError, match="signin_required"):
        refresh(endpoints, "packlab-desktop", tokens)
