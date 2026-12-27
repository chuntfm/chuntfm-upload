"""The requests of the upload page and of the admin page."""

import logging
import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect

from station import times
from station.admin import Admin, HostForm, LoginForm, MessageForm, NameForm, SendForm, no_host
from station.errors import ApiError, invalid, invalid_key, too_large
from station.folder import Folder
from station.forms import NO_TARGET, CorrectionForm, DeleteForm, StartForm
from station.hosts import Host, Hosts, UnknownHost
from station.login import Login
from station.records import Decision
from station.remote import Remote
from station.settings import Settings
from station.state import State
from station.uploads import Uploads

log = logging.getLogger("station")
MAX_BODY = 500_000
SENTENCES = {
    "date": "Enter the full date when the show was on air.",
    "tracklist": "The tracklist cannot be read.",
    "tags": "The tags cannot be read.",
    "hosts": "The hosts on Mixcloud cannot be read.",
    "targets": NO_TARGET,
    "reason": "The reason has at most 500 characters.",
    "mail": "Enter a complete mail address, or leave the field empty.",
    "name": "Enter a valid name.",
}


async def read[Body: BaseModel](request: Request, model: type[Body]) -> Body:
    """Reads a JSON body of limited size. The answer to a wrong one does not repeat its content."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise too_large("The request is too large.")
    try:
        return model.model_validate_json(bytes(body))
    except ValidationError as error:
        fields = [str(part) for problem in error.errors() for part in problem["loc"][:1]]
        raise invalid({field: SENTENCES.get(field, "This entry is not valid.") for field in fields if field in model.model_fields}) from None


def content_length(request: Request) -> int | None:
    text = request.headers.get("content-length", "")
    return int(text) if re.fullmatch(r"[0-9]{1,15}", text) else None


def create_app(settings: Settings, clock: Callable[[], datetime] = times.now) -> CORSMiddleware:
    state = State(settings.state_dir)
    hosts, login = Hosts(state), Login(state, clock)
    remote = Remote(settings)
    folder = Folder(remote, state)
    uploads = Uploads(settings, hosts, folder, clock)
    admin = Admin(settings, state, hosts, folder, uploads, clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await remote.close()

    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False, lifespan=lifespan,
        telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False},
    )
    base = settings.path_prefix

    # Errors

    def answer(error: ApiError) -> JSONResponse:
        return JSONResponse(error.body, error.status)

    @app.exception_handler(ApiError)
    async def known(_: Request, error: ApiError):
        return answer(error)

    @app.exception_handler(UnknownHost)
    async def unknown_host(_: Request, error: UnknownHost):
        return answer(no_host())

    @app.exception_handler(HTTPException)
    async def no_route(_: Request, error: HTTPException):
        return answer(ApiError(error.status_code, "not_found", "There is nothing at this address."))

    @app.exception_handler(ClientDisconnect)
    async def disconnected(_: Request, error: ClientDisconnect):
        return answer(ApiError(400, "interrupted", "The connection was lost."))

    @app.exception_handler(Exception)
    async def unexpected(_: Request, error: Exception):
        return answer(ApiError(500, "internal", "The server could not process the request."))

    # Who is asking

    def host_of(request: Request) -> Host:
        host = hosts.by_key(request.headers.get("x-upload-key", ""))
        if host is None:
            raise invalid_key()
        return host

    def need_session(request: Request) -> None:
        login.check(request.headers.get("x-admin-session", ""))

    def address_of(request: Request) -> str:
        """The address of the browser. The proxy adds it at the end of the header."""
        header = settings.client_address_header
        forwarded = request.headers.getlist(header)[-1:] if header else []
        found = forwarded[0].split(",")[-1].strip() if forwarded else ""
        return found or (request.client.host if request.client else "")

    # Upload page

    @app.get(f"{base}/config")
    async def config(request: Request):
        return await uploads.config(host_of(request))

    @app.get(f"{base}/jingles/{{name}}")
    async def jingle(request: Request, name: str):
        host_of(request)
        content, content_type = await uploads.jingle(name)
        return Response(content, media_type=content_type)

    @app.get(f"{base}/uploads")
    async def shows(request: Request):
        return await uploads.shows(host_of(request))

    @app.post(f"{base}/uploads")
    async def start(request: Request):
        host = host_of(request)
        return await uploads.start(host, await read(request, StartForm))

    @app.put(f"{base}/uploads/{{upload}}/audio")
    async def audio(request: Request, upload: str):
        host = host_of(request)
        offset = request.query_params.get("offset", "")
        if not re.fullmatch(r"[0-9]{1,15}", offset):
            raise invalid(message="The position of the part is missing.")
        return await uploads.put_audio(host, upload, int(offset), content_length(request), request.stream())

    @app.put(f"{base}/uploads/{{upload}}/cover")
    async def cover(request: Request, upload: str):
        host = host_of(request)
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        return await uploads.put_cover(host, upload, content_type, content_length(request), request.stream())

    @app.post(f"{base}/uploads/{{upload}}/finish")
    async def finish(request: Request, upload: str):
        return await uploads.finish(host_of(request), upload)

    @app.get(f"{base}/uploads/{{upload}}")
    async def status(request: Request, upload: str):
        return await uploads.status(host_of(request), upload)

    @app.post(f"{base}/uploads/{{upload}}/delete")
    async def delete(request: Request, upload: str):
        host = host_of(request)
        return await uploads.delete(host, upload, await read(request, DeleteForm))

    @app.post(f"{base}/uploads/{{upload}}/edit")
    async def edit(request: Request, upload: str):
        host = host_of(request)
        return await uploads.correct(host, upload, await read(request, CorrectionForm))

    # Admin page

    @app.post(f"{base}/admin/login")
    async def admin_login(request: Request):
        body = await read(request, LoginForm)
        session, end = login.login(request.headers.get("x-admin-key", ""), body.proof, address_of(request))
        return {"session": session, "expires": times.text_of(end)}

    @app.post(f"{base}/admin/logout")
    async def admin_logout(request: Request):
        login.logout(request.headers.get("x-admin-session", ""))
        return {}

    @app.get(f"{base}/admin/overview")
    async def overview(request: Request):
        need_session(request)
        return await admin.overview()

    @app.post(f"{base}/admin/decisions")
    async def decisions(request: Request):
        need_session(request)
        return await admin.decide(await read(request, Decision))

    @app.post(f"{base}/admin/messages/dismiss")
    async def dismiss_message(request: Request):
        need_session(request)
        return await admin.dismiss(await read(request, MessageForm))

    @app.get(f"{base}/admin/hosts")
    async def list_hosts(request: Request):
        need_session(request)
        return await admin.list_hosts()

    @app.post(f"{base}/admin/hosts")
    async def add_host(request: Request):
        need_session(request)
        return admin.add(await read(request, HostForm))

    @app.put(f"{base}/admin/hosts")
    async def change_host(request: Request):
        need_session(request)
        return admin.change(await read(request, HostForm))

    @app.post(f"{base}/admin/hosts/link")
    async def host_link(request: Request):
        need_session(request)
        return admin.link(await read(request, NameForm))

    @app.post(f"{base}/admin/hosts/renew")
    async def renew_link(request: Request):
        need_session(request)
        return admin.renew(await read(request, NameForm))

    @app.post(f"{base}/admin/hosts/revoke")
    async def revoke_link(request: Request):
        need_session(request)
        return await admin.revoke(await read(request, NameForm))

    @app.post(f"{base}/admin/hosts/send")
    async def send_link(request: Request):
        need_session(request)
        return await admin.send(await read(request, SendForm))

    # Around everything, so that the page can also read the answers to unexpected errors
    return CORSMiddleware(
        app, allow_origins=settings.allowed_origins, allow_methods=["GET", "POST", "PUT"],
        allow_headers=["X-Upload-Key", "X-Admin-Key", "X-Admin-Session", "Content-Type"],
    )
