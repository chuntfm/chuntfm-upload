"""The mail with a link. A local command from the settings sends it."""

import asyncio
import logging
from email.message import EmailMessage
from email.utils import formatdate

from station.errors import ApiError
from station.settings import Settings

log = logging.getLogger("station")
SECONDS = 30
TEXT = """Hello,

this is your personal link for uploading shows to {station}:

{link}

Open it in the browser that you use for uploading. Keep it private:
anyone who has it can upload shows in your name.
{renewed}
Problems? Write to {contact}
"""
RENEWED = """
This link replaces your earlier one, which no longer works. The edit
links that you saved no longer work either. Open the new link and copy
the edit links of your shows again.
"""


def build(settings: Settings, address: str, link: str, is_renewed: bool) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = address
    message["Subject"] = f"Your upload link for {settings.station_name}"
    message["Date"] = formatdate()
    message.set_content(TEXT.format(
        station=settings.station_name, link=link, contact=settings.contact, renewed=RENEWED if is_renewed else "",
    ))
    return message


async def send(settings: Settings, address: str, link: str, is_renewed: bool) -> None:
    """Runs the command without a shell. The argument {to} stands for the address."""
    command = [address if part == "{to}" else part for part in settings.mail_command]
    failed = ApiError(502, "mail_failed", "The mail could not be sent.")
    quiet = asyncio.subprocess.DEVNULL
    try:
        process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE, stdout=quiet, stderr=quiet)
    except OSError as error:
        log.error("The mail command cannot be started: %s", type(error).__name__)
        raise failed from None
    try:
        async with asyncio.timeout(SECONDS):
            await process.communicate(bytes(build(settings, address, link, is_renewed)))
    except TimeoutError:
        process.kill()
        await process.wait()
    if process.returncode != 0:
        log.error("The mail command failed with status %s", process.returncode)
        raise failed
