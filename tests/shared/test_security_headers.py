"""Security headers on every API response (ZAP baseline 26 Oct and 7 Dec 2026).

The policy is a pure function and the middleware is tested on a tiny Starlette
app, so these tests need no database and no login. The real app is covered in
tests/test_app_security_headers.py.
"""

import asyncio
import base64
import hashlib

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.shared.security_headers import (
    API_CONTENT_SECURITY_POLICY,
    SecurityHeadersMiddleware,
    docs_content_security_policy,
    headers_for,
    inline_script_hashes,
)

EXPECTED_BASE = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def _sha256(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


# --- headers_for: the policy per path -------------------------------------------------


def test_api_path_gets_every_header_with_the_strict_policy():
    assert headers_for("/me", {}) == {
        **EXPECTED_BASE,
        "Content-Security-Policy": API_CONTENT_SECURITY_POLICY,
    }


def test_strict_policy_blocks_everything_and_framing():
    assert API_CONTENT_SECURITY_POLICY == "default-src 'none'; frame-ancestors 'none'"


def test_path_with_its_own_policy_keeps_the_other_headers():
    headers = headers_for("/docs", {"/docs": "default-src 'self'"})

    assert headers["Content-Security-Policy"] == "default-src 'self'"
    assert {k: headers[k] for k in EXPECTED_BASE} == EXPECTED_BASE


@pytest.mark.parametrize("path", ["/docs/oauth2-redirect", "/docsx", "/docs/", "/"])
def test_only_the_exact_path_gets_its_own_policy(path):
    headers = headers_for(path, {"/docs": "default-src 'self'"})

    assert headers["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY


def test_headers_for_returns_a_new_dict_each_time():
    first = headers_for("/me", {})
    first["X-Frame-Options"] = "SAMEORIGIN"

    assert headers_for("/me", {})["X-Frame-Options"] == "DENY"


# --- inline_script_hashes and the /docs policy ----------------------------------------


def test_hashes_only_inline_scripts():
    html = '<script src="https://cdn.example/a.js"></script>\n<script>\nconst a = 1;\n</script>'

    assert inline_script_hashes(html) == [_sha256("\nconst a = 1;\n")]


def test_hashes_every_inline_script_in_order():
    html = "<script>one()</script><p>x</p><script>two()</script>"

    assert inline_script_hashes(html) == [_sha256("one()"), _sha256("two()")]


def test_page_without_scripts_has_no_hashes():
    assert inline_script_hashes("<html><body>no script</body></html>") == []


def test_docs_policy_allows_the_cdn_and_the_inline_hash_but_no_unsafe_inline_script():
    html = '<script src="https://cdn.jsdelivr.net/x.js"></script><script>init()</script>'

    policy = docs_content_security_policy(html)
    directives = dict(d.strip().split(" ", 1) for d in policy.split(";"))

    assert directives["default-src"] == "'none'"
    assert directives["script-src"] == f"https://cdn.jsdelivr.net '{_sha256('init()')}'"
    assert "'unsafe-inline'" not in directives["script-src"]
    assert directives["connect-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["base-uri"] == "'none'"
    assert directives["form-action"] == "'none'"


# --- SecurityHeadersMiddleware on a tiny app (isolation from the real app) ------------


async def _plain(_):
    return PlainTextResponse("ok")


async def _own_frame_header(_):
    return JSONResponse({"ok": True}, headers={"X-Frame-Options": "SAMEORIGIN"})


async def _stream(_):
    async def chunks():
        yield b"a"
        yield b"b"

    return StreamingResponse(chunks(), media_type="text/plain")


def _tiny_client() -> TestClient:
    tiny = Starlette(
        routes=[
            Route("/plain", _plain),
            Route("/own", _own_frame_header),
            Route("/stream", _stream),
            Route("/docs", _plain),
        ]
    )
    tiny.add_middleware(SecurityHeadersMiddleware, path_policies={"/docs": "default-src 'self'"})
    return TestClient(tiny)


def _assert_all_headers(response, policy=API_CONTENT_SECURITY_POLICY):
    for name, value in EXPECTED_BASE.items():
        assert response.headers[name] == value
    assert response.headers["Content-Security-Policy"] == policy


def test_middleware_adds_headers_to_a_normal_response():
    response = _tiny_client().get("/plain")

    assert response.status_code == 200
    assert response.text == "ok"
    _assert_all_headers(response)


def test_middleware_keeps_a_header_the_endpoint_set_itself():
    response = _tiny_client().get("/own")

    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert response.headers.get_list("X-Frame-Options") == ["SAMEORIGIN"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_middleware_adds_headers_to_a_streaming_response():
    response = _tiny_client().get("/stream")

    assert response.text == "ab"
    _assert_all_headers(response)


def test_middleware_adds_headers_to_a_404_from_the_router():
    response = _tiny_client().get("/does-not-exist")

    assert response.status_code == 404
    _assert_all_headers(response)


def test_middleware_uses_the_path_policy():
    response = _tiny_client().get("/docs")

    _assert_all_headers(response, policy="default-src 'self'")


def test_middleware_passes_non_http_scopes_through_untouched():
    """Lifespan and websocket messages are not responses: no headers, no change."""
    calls = []

    async def inner(scope, receive, send):
        calls.append(scope["type"])
        await send({"type": "lifespan.startup.complete"})

    sent = []

    async def send(message):
        sent.append(message)

    middleware = SecurityHeadersMiddleware(inner, path_policies={})
    asyncio.run(middleware({"type": "lifespan"}, None, send))

    assert calls == ["lifespan"]
    assert sent == [{"type": "lifespan.startup.complete"}]
