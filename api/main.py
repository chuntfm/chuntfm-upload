"""Starts the API with the settings file named in UPLOAD_API_SETTINGS."""

import logging

import uvicorn

from station import settings
from station.app import create_app


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("asyncssh").setLevel(logging.WARNING)
    chosen = settings.load()
    # One worker: sessions, the block after wrong logins and running transfers are in the memory of the process.
    # No access log: the addresses contain upload IDs.
    uvicorn.run(
        create_app(chosen), host=chosen.listen_host, port=chosen.listen_port, workers=1,
        access_log=False, proxy_headers=False, server_header=False,
    )


if __name__ == "__main__":
    run()
