"""Security headers on every API response (OWASP A05, ZAP baseline 26 Oct / 7 Dec 2026).

One policy for the whole API, applied by a pure ASGI middleware so that error
responses built by exception handlers, 404s from the router and CORS preflights
get the same headers as normal endpoints. A path may get its own CSP (only
/docs, which loads Swagger UI from a CDN); every other header stays the same.

Headers an endpoint sets itself win: downloads already send nosniff, and a
future endpoint that needs a different value can set it without touching this
module.
"""

import base64
import hashlib
import re
from collections.abc import Mapping

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# JSON and file downloads never run script or get framed.
API_CONTENT_SECURITY_POLICY = "default-src 'none'; frame-ancestors 'none'"

_BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# FastAPI's Swagger page: bundle and CSS from jsDelivr, favicon from fastapi.tiangolo.com.
_SWAGGER_CDN = "https://cdn.jsdelivr.net"
_SWAGGER_FAVICON_HOST = "https://fastapi.tiangolo.com"

_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", flags=re.DOTALL)


def headers_for(path: str, path_policies: Mapping[str, str]) -> dict[str, str]:
    """Headers for one response. Only an exact path match gets its own CSP."""
    policy = path_policies.get(path, API_CONTENT_SECURITY_POLICY)
    return {**_BASE_HEADERS, "Content-Security-Policy": policy}


def inline_script_hashes(html: str) -> list[str]:
    """CSP hash sources for every attribute-less <script> block, in page order."""
    return [
        "sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        for body in _INLINE_SCRIPT.findall(html)
    ]


def docs_content_security_policy(swagger_html: str) -> str:
    """CSP for the Swagger page: its CDN and its own inline script, nothing else.

    The inline script is allowed by hash, not by 'unsafe-inline', so an injected
    script still cannot run. Style stays 'unsafe-inline' because Swagger UI sets
    style attributes at runtime; that cannot run script.
    """
    hashes = " ".join(f"'{h}'" for h in inline_script_hashes(swagger_html))
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src {_SWAGGER_CDN} {hashes}",
            f"style-src {_SWAGGER_CDN} 'unsafe-inline'",
            f"img-src 'self' data: {_SWAGGER_FAVICON_HOST}",
            "connect-src 'self'",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )


class SecurityHeadersMiddleware:
    """Pure ASGI middleware: adds the headers when the response starts.

    Not BaseHTTPMiddleware: that wraps every response in an extra task and
    stream, which this does not need; here only the start message is touched
    and the body passes through unchanged (also for streaming responses).
    """

    def __init__(self, app: ASGIApp, path_policies: Mapping[str, str]) -> None:
        self.app = app
        self.path_policies = dict(path_policies)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        extra = headers_for(scope["path"], self.path_policies)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in extra.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)
