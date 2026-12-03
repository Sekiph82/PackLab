"""PL-0506: desktop sign-in (authorization code + PKCE) against a local MOCK IdP."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.error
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
        self.trailing_slash = False
        self.seen_queries: list[dict[str, str]] = []
        self.revocation_endpoint: str | None = "/revoke"  # None: the IdP announces none
        self.revocations: list[dict[str, str]] = []
        self.send_iss: str | None = None  # RFC 9207 ``iss`` in the authorization answer
        self.iss_supported = False  # discovery: authorization_response_iss_parameter_supported
        self.refresh_status = 0  # e.g. 503: the token endpoint fails without an error code
        self.token_posts = 0

    @property
    def issuer(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}" + ("/" if self.trailing_slash else "")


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
            base = self.server.issuer.rstrip("/")
            self._json(
                200,
                {
                    "issuer": self.server.issuer,
                    "authorization_endpoint": base + "/authorize",
                    "token_endpoint": base + "/token",
                    "authorization_response_iss_parameter_supported": self.server.iss_supported,
                    **(
                        {
                            "revocation_endpoint": (
                                self.server.revocation_endpoint
                                if self.server.revocation_endpoint.startswith("http")
                                else base + self.server.revocation_endpoint
                            )
                        }
                        if self.server.revocation_endpoint
                        else {}
                    ),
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
        self.server.seen_queries.append(query)
        answer = {"state": "forged" if self.server.tamper_state else query["state"]}
        answer.update({"error": "access_denied"} if self.server.deny else {"code": code})
        if self.server.send_iss is not None:
            answer["iss"] = self.server.send_iss
        self.send_response(302)
        self.send_header("Location", query["redirect_uri"] + "?" + urllib.parse.urlencode(answer))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
        if urllib.parse.urlsplit(self.path).path == "/revoke":
            self.server.revocations.append(form)
            self.send_response(200)  # RFC 7009: empty 200, also for an unknown token
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.server.token_posts += 1
        if form["grant_type"] == "refresh_token" and self.server.refresh_status:
            self._json(self.server.refresh_status, {"detail": "down for maintenance"})
            return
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
    ("setting", "code"), [("tamper_state", "signin_timed_out"), ("deny", "idp_refused")]
)
def test_a_forged_or_refused_answer_is_not_accepted(idp: MockIdp, setting: str, code: str) -> None:
    setattr(idp, setting, True)
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    with pytest.raises(SignInError, match=code):
        # a forged state is ignored, so the real answer never comes: the sign-in times out
        sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=3)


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


def test_strangers_on_the_loopback_port_cannot_block_or_crash_sign_in(idp: MockIdp) -> None:
    """Review V01 R1-R3: an idle connection and wrong or odd states are ignored."""
    import socket

    endpoints = discover(idp.issuer, allow_loopback_http=True)
    held: list[socket.socket] = []

    def hostile_then_real_browser(url: str) -> None:
        redirect = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["redirect_uri"]
        port = urllib.parse.urlsplit(redirect).port
        held.append(socket.create_connection(("127.0.0.1", port)))  # idle, never sends
        for state in ("wrong", "%C3%A9"):
            try:
                urllib.request.urlopen(f"{redirect}?code=evil&state={state}", timeout=10)
            except urllib.error.HTTPError as error:
                assert error.code == 400
        _browser(url)

    tokens = sign_in(
        endpoints, "packlab-desktop", open_browser=hostile_then_real_browser, timeout_s=20
    )
    assert tokens.access_token == "at-1"
    for sock in held:
        sock.close()


def test_an_issuer_with_a_trailing_slash_is_matched_exactly(idp: MockIdp) -> None:
    """Review V01 R4 (Auth0 issuers end in "/")."""
    idp.trailing_slash = True
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    assert endpoints.issuer.endswith("/")
    assert (
        sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=10).access_token
        == "at-1"
    )


def test_step_up_parameters_reach_the_idp(idp: MockIdp) -> None:
    """ERP device registration asks for a fresh second factor (acr + max_age)."""
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    sign_in(
        endpoints,
        "packlab-desktop",
        audience="povu-erp-api",
        acr_values="urn:povu:acr:mfa",
        max_age_s=300,
        open_browser=_browser,
        timeout_s=10,
    )
    sent = idp.seen_queries[-1]
    assert sent["acr_values"] == "urn:povu:acr:mfa" and sent["max_age"] == "300"
    assert sent["audience"] == "povu-erp-api"


def test_revoke_signs_out_at_the_idp_and_never_fails_the_sign_out(idp: MockIdp) -> None:
    """RFC 7009: the refresh token is revoked; no endpoint, an unsafe one or an unreachable
    IdP only answer False."""
    from packlab_core.desktop_signin import IdpEndpoints, revoke

    endpoints = discover(idp.issuer, allow_loopback_http=True)
    assert endpoints.revocation_endpoint == idp.issuer + "/revoke"
    assert revoke(endpoints, "packlab-desktop", "rt-1") is True
    assert idp.revocations == [
        {"token": "rt-1", "token_type_hint": "refresh_token", "client_id": "packlab-desktop"}
    ]
    assert revoke(endpoints, "packlab-desktop", "") is False  # nothing to revoke
    idp.revocation_endpoint = None
    assert discover(idp.issuer, allow_loopback_http=True).revocation_endpoint is None
    idp.revocation_endpoint = "http://idp.example/revoke"  # plain http, not loopback: unsafe
    assert discover(idp.issuer, allow_loopback_http=True).revocation_endpoint is None
    gone = IdpEndpoints(idp.issuer, "x", "y", "http://127.0.0.1:9/revoke")
    assert revoke(gone, "packlab-desktop", "rt-1", timeout_s=2) is False
    assert len(idp.revocations) == 1


@pytest.mark.parametrize(
    ("supported", "sent", "accepted", "deny"),
    [
        (False, None, True, False),  # an IdP without RFC 9207: no iss, nothing to check
        (False, "same", True, False),
        (False, "http://evil.example", False, False),  # mix-up: another IdP's answer
        (False, "", False, False),
        (True, "same", True, False),
        (True, None, False, False),  # the IdP promised iss and the answer has none
        # review V01 F1: iss is checked before an error answer is trusted
        (False, "http://evil.example", False, True),
        (True, None, False, True),
    ],
)
def test_rfc9207_the_authorization_answer_must_come_from_this_issuer(
    idp: MockIdp, supported: bool, sent: str | None, accepted: bool, deny: bool
) -> None:
    idp.iss_supported = supported
    idp.deny = deny
    idp.send_iss = idp.issuer if sent == "same" else sent
    endpoints = discover(idp.issuer, allow_loopback_http=True)
    assert endpoints.authorization_response_iss_parameter_supported is supported
    if accepted:
        assert sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=10)
        return
    with pytest.raises(SignInError, match="idp_issuer_mismatch"):
        sign_in(endpoints, "packlab-desktop", open_browser=_browser, timeout_s=10)
    assert idp.token_posts == 0  # the code was never exchanged


def test_invalid_grant_drops_the_refresh_token_once_and_other_failures_keep_it(
    idp: MockIdp,
) -> None:
    """A refresh token the IdP refuses for good is forgotten (on_refresh sees None) and never
    sent again; an IdP that is down (503, no error code) keeps it for the next try."""
    from packlab_core.desktop_signin import INVALID_GRANT, TokenSet

    endpoints = discover(idp.issuer, allow_loopback_http=True)
    seen: list[str | None] = []
    idp.refresh_status = 503
    source = TokenSource(
        endpoints, "packlab-desktop", TokenSet("old", 0.0, "rt-1"), on_refresh=lambda t: None
    )
    with pytest.raises(SignInError, match="token_refused") as down:
        source()
    assert str(down.value) != INVALID_GRANT and source.tokens.refresh_token == "rt-1"
    idp.refresh_status = 0
    assert source() == "at-r1"  # the IdP is back: the kept token works

    source = TokenSource(
        endpoints,
        "packlab-desktop",
        TokenSet("old", 0.0, "revoked"),
        on_refresh=lambda t: seen.append(t.refresh_token),
    )
    posts = idp.token_posts
    with pytest.raises(SignInError) as refused:
        source()
    assert str(refused.value) == INVALID_GRANT
    assert seen == [None] and source.tokens.refresh_token is None
    with pytest.raises(SignInError, match="signin_required"):
        source()  # no silent loop: the IdP is not asked again
    assert idp.token_posts == posts + 1
