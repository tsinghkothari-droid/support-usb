"""Loopback-only owner console. Remote machines connect through pinned SSH."""
from contextlib import asynccontextmanager
from ipaddress import ip_address
from math import isfinite
from pathlib import Path
import secrets
import subprocess
import time
from typing import Literal

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .catalog import CATALOG
from .desktop import HermesTunnels
from .service import Service
from . import transport
from .transport import RECONNECT_HOSTNAME_MAX_LENGTH


class Scan(BaseModel):
    host: str
    port: int = Field(default=22222, ge=1, le=65535)


class Pair(Scan):
    label: str = Field(min_length=1, max_length=80)
    username: str = Field(default="root", pattern=r"^[A-Za-z_][A-Za-z0-9_.@\\-]{0,63}$")
    host_key: str
    verified_fingerprint: str
    platform: str = "linux"
    transport: str = "session"
    mode: str = "assisted"
    minutes: int = Field(default=30, ge=1, le=120)
    local_hostname: str = Field(default="", max_length=RECONNECT_HOSTNAME_MAX_LENGTH)


class ConnectionCard(BaseModel):
    addresses: str = Field(min_length=1, max_length=4096)
    fingerprint: str = Field(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")


class LinuxConnectionCard(ConnectionCard):
    port: Literal[22222]
    username: Literal["root"]
    transport: Literal["session"]
    mode: Literal["diagnostics", "assisted"]
    expires: float


class WindowsConnectionCard(ConnectionCard):
    platform: Literal["windows"]
    transport: Literal["ssh"]
    port: int = Field(ge=1, le=65535)
    username: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.@\\-]{0,63}$")


class Command(BaseModel):
    command: str = Field(min_length=1, max_length=8192)


class Approval(BaseModel):
    digest: str


class Reconnect(BaseModel):
    host: str
    local_hostname: str | None = Field(default=None, max_length=RECONNECT_HOSTNAME_MAX_LENGTH)


def create_app(store, runner=transport.execute):
    hermes = HermesTunnels(store)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            hermes.close()

    app = FastAPI(title="Support USB", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    service = Service(store, runner)
    assets = Path(__file__).with_name("static")

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        hostname = request.url.hostname
        if hostname not in ("127.0.0.1", "localhost", "::1"):
            return JSONResponse({"detail": "The owner console accepts loopback hosts only"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Cross-origin requests are refused"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        return response

    def owner(authorization: str = Header(default="")):
        if not secrets.compare_digest(authorization, "Bearer " + store.token):
            raise PermissionError("Enter the owner token from this computer to unlock the console")

    @app.exception_handler(PermissionError)
    async def forbidden(request, error):
        return JSONResponse({"detail": str(error)}, status_code=403)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(subprocess.SubprocessError)
    async def process_failed(request, error):
        return JSONResponse({"detail": "The SSH helper failed or timed out. Check the target session and network."},
                            status_code=502)

    @app.exception_handler(OSError)
    async def system_failed(request, error):
        return JSONResponse({"detail": "A local helper or state file is unavailable. Check OpenSSH and directory permissions."},
                            status_code=502)

    auth = [Depends(owner)]

    @app.get("/")
    def index():
        return FileResponse(assets / "index.html")

    @app.get("/api/overview", dependencies=auth)
    def overview():
        return {"devices": store.devices(), "jobs": store.jobs(), "catalog": CATALOG,
                "audit": store.audit(), "hermes": hermes.addresses()}

    @app.get("/api/controller-key", dependencies=auth)
    def controller_key():
        key = store.ensure_identity()
        return {"public_key": key, "fingerprint": transport.fingerprint(key)}

    @app.post("/api/connection-card", dependencies=auth)
    def connection_card(card: LinuxConnectionCard | WindowsConnectionCard):
        if isinstance(card, LinuxConnectionCard):
            now = time.time()
            if not isfinite(card.expires) or card.expires <= now:
                raise ValueError("This support session has expired. Start a new session on the target.")
            mode = card.mode
            minutes = max(1, int(min(card.expires - now, 30 * 60) // 60))
            platform = "linux"
        else:
            mode = "diagnostics"
            minutes = 30
            platform = "windows"
        addresses = {}
        for value in card.addresses.split():
            try:
                address = ip_address(transport.host_address(value))
            except ValueError:
                continue
            if not (address.is_loopback or address.is_unspecified or address.is_multicast
                    or (address.version == 6 and address.is_link_local)):
                addresses[address] = None
        if not addresses:
            raise ValueError("The target did not report a usable IP address. Connect its network and start a new session.")
        return card.model_dump(exclude={"expires"}) | {
            "addresses": [str(address) for address in sorted(addresses, key=lambda address: address.version)],
            "minutes": minutes, "mode": mode, "platform": platform,
        }

    @app.post("/api/scan", dependencies=auth)
    def scan(data: Scan):
        return transport.scan(data.host, data.port)

    @app.post("/api/devices", dependencies=auth)
    def pair(data: Pair):
        return store.pair(data.model_dump())

    @app.post("/api/devices/{identifier}/revoke", dependencies=auth)
    def revoke(identifier: str):
        store.revoke(identifier)
        hermes.close(identifier)
        return {"revoked": True}

    @app.post("/api/devices/{identifier}/reconnect", dependencies=auth)
    def reconnect(identifier: str, data: Reconnect):
        device = service.reconnect(identifier, data.host, data.local_hostname)
        hermes.close(identifier)
        return device

    @app.post("/api/devices/{identifier}/diagnose/{name}", dependencies=auth)
    def diagnose(identifier: str, name: str):
        return service.diagnose(identifier, name)

    @app.post("/api/devices/{identifier}/hermes", dependencies=auth)
    def open_hermes(identifier: str):
        return {"url": hermes.open(identifier)}

    @app.post("/api/devices/{identifier}/hermes/close", dependencies=auth)
    def close_hermes(identifier: str):
        hermes.close(identifier)
        return {"url": None}

    @app.post("/api/devices/{identifier}/commands", dependencies=auth)
    def propose(identifier: str, data: Command):
        return store.propose(identifier, data.command)

    @app.post("/api/jobs/{identifier}/approve", dependencies=auth)
    def approve(identifier: str, data: Approval):
        return service.approve(identifier, data.digest)

    @app.post("/api/devices/{identifier}/plans/{distribution}", dependencies=auth)
    def plan(identifier: str, distribution: str):
        return service.installation_plan(identifier, distribution)

    app.mount("/static", StaticFiles(directory=assets), name="static")
    return app
