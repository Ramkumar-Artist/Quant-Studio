"""
Request guard: keeps other websites and other machines away from the admin parts of the API.

  * Host check (DNS rebinding): the Host header must name this machine - 127.0.0.1, localhost,
    one of its own IP addresses or its computer name. Add more names (a reverse proxy domain,
    for example) with QS_ALLOWED_HOSTS=name1,name2.
  * Cross-site check (CSRF): API calls made by another website's page are refused.
  * Local-only actions: tokens, network settings, config files, updates, app control and
    anything that touches folders outside the app answer only to the computer the app runs on.
    Other machines (when the app listens on 0.0.0.0) can still quantize, chat and browse models.

Standard library + Starlette only, so it can be tested without PyTorch.
"""

import ipaddress
import os
import socket
import time
from urllib.parse import urlparse

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

LOCAL_ONLY_MSG = "This action is only available on the computer running Quant Studio."

# Any method
LOCAL_ONLY_PREFIXES = (
    "/api/config/", "/api/update/", "/api/app/restart", "/api/app/quit",
    "/api/save-file", "/api/pick-folder", "/api/open-folder", "/api/open-url",
    "/api/open-browser", "/api/output-dir/", "/api/chats",
)
# Reading is fine (no secrets are returned), changing is not
LOCAL_ONLY_WRITES = {"/api/settings", "/api/settings/network"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
HOSTS_TTL = 30.0

_hosts = {"stamp": float("-inf"), "names": frozenset()}


def is_local(request):
    """True when the request comes from this computer (a loopback address)."""
    client = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(client).is_loopback
    except ValueError:
        return False


def require_local(request):
    if not is_local(request):
        raise HTTPException(403, LOCAL_ONLY_MSG)


def host_name(value):
    """'192.168.0.5:7860' -> '192.168.0.5', '[::1]:7860' -> '::1', 'PC.local' -> 'pc.local'."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:value.index("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def allowed_hosts():
    if time.monotonic() - _hosts["stamp"] > HOSTS_TTL:
        from . import desktop, netconfig
        names = {"127.0.0.1", "localhost", "::1", desktop.host}
        names |= {i["ip"] for i in netconfig.interfaces()}
        try:
            pc = socket.gethostname().lower()
            names |= {pc, pc + ".local"}
        except OSError:
            pass
        names.discard("0.0.0.0")   # browsers must not reach the app through 0.0.0.0
        _hosts.update(stamp=time.monotonic(), names=frozenset(names))
    extra = {h.strip().lower() for h in os.environ.get("QS_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return _hosts["names"] | extra


def needs_local(path, method):
    if path.startswith(LOCAL_ONLY_PREFIXES):
        return True
    return path in LOCAL_ONLY_WRITES and method not in SAFE_METHODS


def check(request):
    """Return (status, message) to refuse the request, or None to let it through."""
    path, method = request.scope["path"], request.method
    if host_name(request.headers.get("host")) not in allowed_hosts():
        return 403, ("Unknown host name. Open the app by its IP address, or add the name to "
                     "QS_ALLOWED_HOSTS.")
    if not path.startswith("/api/"):
        return None
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return 403, "Requests from other websites are not allowed."
    origin = request.headers.get("origin")
    if method not in SAFE_METHODS and origin is not None \
            and urlparse(origin).netloc.lower() != (request.headers.get("host") or "").lower():
        return 403, "Requests from other websites are not allowed."
    if needs_local(path, method) and not is_local(request):
        return 403, LOCAL_ONLY_MSG
    return None


class RequestGuard:
    """Pure ASGI middleware (does not buffer the streaming chat replies)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            problem = check(Request(scope))
            if problem:
                await JSONResponse({"detail": problem[1]}, status_code=problem[0])(scope, receive, send)
                return
        await self.app(scope, receive, send)
