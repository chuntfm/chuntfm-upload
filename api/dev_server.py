"""Runs the API and both pages on this computer, with a temporary folder instead of the second server."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from standin import StandIn
from station import login, times
from station.app import create_app
from station.hosts import Hosts
from station.settings import parse
from station.state import State

HERE = Path(__file__).parent
PAGE = HERE.parent / "page"
VECTORS = HERE.parent / "tests/fixtures/admin-vectors.json"
# Appends the message to the file that is named as argument, instead of sending it
WRITE_MAIL = "import sys; open(sys.argv[1], 'a').write(sys.stdin.read())"


def with_pages(api, address: str):
    """Serves both pages next to the API. Only config.js is answered from here, so that they use this API."""
    config = json.dumps({"api": f"{address}/upload", "contact": "station@example.org", "demo": ""})

    async def page_config(_):
        return Response(f"window.UPLOAD_CONFIG = {config};\n", media_type="text/javascript")

    return Starlette(routes=[
        Mount("/upload", app=lambda scope, receive, send: api({**scope, "root_path": ""}, receive, send)),
        Route("/config.js", page_config),
        Mount("/", app=StaticFiles(directory=PAGE, html=True)),
    ])


async def run(folder: Path, port: int) -> None:
    stand_in = StandIn(folder / "upload-folder", folder / "access")
    await stand_in.start()
    for jingle in (PAGE / "demo/jingles").glob("*.wav"):
        shutil.copy(jingle, stand_in.root / "jingles")
    address = f"http://127.0.0.1:{port}"
    settings = replace(
        parse((HERE / "settings.example.env").read_text()), station_name="ChuntFM", page_url=address, allowed_origins=(address,),
        listen_port=port, client_address_header="", state_dir=folder / "state",
        mail_command=(sys.executable, "-c", WRITE_MAIL, str(folder / "mails.txt")), **stand_in.settings(),
    )
    state = State(settings.state_dir)
    host = Hosts(state).add("Test host", "host@example.org", False, times.text_of(times.now())[:10])
    vector = json.loads(VECTORS.read_text())["vectors"][0]
    login.store_key(state, vector["admin_key"])
    login.store_proof(state, vector["proof"])

    print(f"API            {address}{settings.path_prefix}")
    print(f"Upload page    {settings.host_link(host.key)}")
    print(f"Admin page     {settings.admin_link(vector['admin_key'])}")
    print("Admin password the first one in tests/fixtures/admin-vectors.json")
    print(f"Upload folder  {stand_in.root}")
    print(f"State folder   {settings.state_dir}")
    print(f"Mails          {folder / 'mails.txt'}", flush=True)
    app = with_pages(create_app(settings), address)
    await uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")).serve()
    await stand_in.stop()


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    with tempfile.TemporaryDirectory(prefix="upload-dev-") as folder:
        asyncio.run(run(Path(folder), port))


if __name__ == "__main__":
    main()
