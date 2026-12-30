"""Token and Host checks, plus the response headers every reply carries."""

from __future__ import annotations

import hmac
import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; "
    "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
)


_ATTACHMENT_PATH = re.compile(r"^/api/v1/attachments/[0-9a-f]{64}$")


class LocalSecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str, allowed_hosts: set[str], media_key: str = "") -> None:
        super().__init__(app)
        self._token = token
        self._media_key = media_key
        self._hosts = {host.lower() for host in allowed_hosts}

    async def dispatch(self, request: Request, call_next) -> Response:
        # Host check first: stops DNS-rebinding pages that resolve their own name to 127.0.0.1.
        if request.headers.get("host", "").lower() not in self._hosts:
            return self._finish(JSONResponse({"detail": "Host not allowed"}, status_code=400))
        if request.url.path.startswith("/api/"):
            header = request.headers.get("authorization", "")
            supplied = header[7:] if header.lower().startswith("bearer ") else ""
            if not hmac.compare_digest(supplied.encode(), self._token.encode()) and not self._media_allowed(request):
                return self._finish(JSONResponse({"detail": "Unauthorized"}, status_code=401))
        return self._finish(await call_next(request))

    def _media_allowed(self, request: Request) -> bool:
        """<img>/<video>/<audio> cannot send headers: they carry the media key, which opens nothing but attachments."""
        if not self._media_key or request.method not in ("GET", "HEAD") or not _ATTACHMENT_PATH.match(request.url.path):
            return False
        return hmac.compare_digest(request.query_params.get("k", "").encode(), self._media_key.encode())

    @staticmethod
    def _finish(response: Response) -> Response:
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        if "content-security-policy" not in response.headers:
            response.headers["Content-Security-Policy"] = UI_CSP
        return response
