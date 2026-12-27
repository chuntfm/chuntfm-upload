"""The mail with a link and the daily mail to the station. A local command from the settings sends them."""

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

Please keep it private. Anyone who has it can upload shows in your name.
{renewed}
Problems? Discuss here: {contact}
"""
RENEWED = """
This link replaces your earlier one, which no longer works. The edit
links that you saved no longer work either. Open the new link and copy
the edit links of your shows again.
"""


ALERT = """Hello,

the upload system has something for the station.

{lines}

The details are on the admin page.

This mail comes at most once a day, and only while something waits.
"""


async def send(settings: Settings, address: str, link: str, is_renewed: bool) -> None:
    """Sends a link to a host."""
    await _deliver(settings, address, f"Your upload link for {settings.station_name}", TEXT.format(
        station=settings.station_name, link=link, contact=settings.contact, renewed=RENEWED if is_renewed else "",
    ))


async def send_alert(settings: Settings, counts: dict[str, int]) -> None:
    """Tells the station how much waits. counts: text and number for each kind."""
    number = sum(counts.values())
    await _deliver(
        settings, settings.alert_to, f"{settings.station_name} uploads: {number} {'thing needs' if number == 1 else 'things need'} the station",
        ALERT.format(lines="\n".join(f"{text}: {count}" for text, count in counts.items() if count)),
    )


async def _deliver(settings: Settings, address: str, subject: str, text: str) -> None:
    """Runs the command without a shell. The argument {to} stands for the address."""
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = address
    message["Subject"] = subject
    message["Date"] = formatdate()
    message.set_content(text)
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
            await process.communicate(bytes(message))
    except TimeoutError:
        process.kill()
        await process.wait()
    if process.returncode != 0:
        log.error("The mail command failed with status %s", process.returncode)
        raise failed
