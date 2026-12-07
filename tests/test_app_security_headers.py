"""Security headers on the real app, including error paths and /docs.

ZAP baseline (7 Dec 2026, local staging f05bb7f) reported on /docs: CSP not set,
anti-clickjacking missing, X-Content-Type-Options missing, Permissions-Policy
not set. Error responses are checked on purpose: they are built by exception
handlers, a place where per-endpoint headers are easy to forget.
"""

import base64
import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

BASE = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}
STRICT = "default-src 'none'; frame-ancestors 'none'"


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/health", 200),
        ("GET", "/me", 401),
        ("GET", "/no-such-route", 404),
        ("HEAD", "/health", 405),
    ],
)
def test_every_api_response_has_the_security_headers(client, method, path, status):
    response = client.request(method, path)

    assert response.status_code == status
    for name, value in BASE.items():
        assert response.headers[name] == value
    assert response.headers["content-security-policy"] == STRICT


def test_request_id_header_is_still_sent(client):
    assert client.get("/health").headers["x-request-id"]


def test_cors_preflight_still_works_and_gets_the_headers(client):
    response = client.options(
        "/me",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["x-frame-options"] == "DENY"


def test_docs_page_policy_allows_exactly_its_own_inline_script(client):
    """Guard: if FastAPI changes the Swagger page, the hash no longer matches and this fails."""
    response = client.get("/docs")

    assert response.status_code == 200
    inline = re.findall(r"<script>(.*?)</script>", response.text, flags=re.DOTALL)
    assert len(inline) == 1
    digest = base64.b64encode(hashlib.sha256(inline[0].encode()).digest()).decode()
    policy = response.headers["content-security-policy"]
    assert f"'sha256-{digest}'" in policy
    assert "'unsafe-inline'" not in policy.split("script-src", 1)[1].split(";", 1)[0]
    assert response.headers["x-frame-options"] == "DENY"


def test_openapi_json_gets_the_strict_policy(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.headers["content-security-policy"] == STRICT


def test_redoc_page_is_not_served(client):
    """A second docs UI that nobody uses, loading more third-party script: switched off."""
    assert client.get("/redoc").status_code == 404


def test_container_does_not_announce_the_server_software():
    """ZAP/curl on 7 Dec: the API answered with `server: uvicorn`."""
    dockerfile = (ROOT / "Dockerfile").read_text()
    cmd = [line for line in dockerfile.splitlines() if line.startswith("CMD ")]

    assert len(cmd) == 1
    assert '"--no-server-header"' in cmd[0]
