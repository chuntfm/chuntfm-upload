"""Looks what waits for the station or is broken, and sends at most one mail a day. The scheduler of the web host starts it every 15 minutes."""

import asyncio
import json
from datetime import timedelta

from station import mail, settings, times
from station.admin import Admin
from station.errors import ApiError
from station.folder import Folder
from station.hosts import Hosts
from station.remote import Remote
from station.state import State
from station.uploads import Uploads

FILE = "check.json"  # { unreachable, mailed }: result of the last check, time of the last mail
PAUSE = timedelta(hours=24)


class Check:
    def __init__(self, chosen: settings.Settings):
        self.settings = chosen
        self.state = State(chosen.state_dir)

    def _notes(self) -> dict:
        return json.loads(self.state.read(FILE) or '{"unreachable": false, "mailed": null}')

    def _note(self, **changes) -> None:
        with self.state.lock():
            self.state.write(FILE, json.dumps({**self._notes(), **changes}))

    async def _overview(self) -> dict:
        """What the admin page shows."""
        remote = Remote(self.settings)
        hosts, folder = Hosts(self.state), Folder(remote, self.state)
        uploads = Uploads(self.settings, hosts, folder, times.now)
        try:
            return await Admin(self.settings, self.state, hosts, folder, uploads, times.now).overview()
        finally:
            await remote.close()

    async def run(self) -> str:
        """One check. Returns the line for the log."""
        overview, notes = await self._overview(), self._notes()
        found = overview["system"]["problems"]
        is_unreachable = "unreachable" in found
        self._note(unreachable=is_unreachable)
        # One failed connection is not a problem yet.
        problems = [problem for problem in found if problem != "unreachable" or notes["unreachable"]]
        messages = len(overview["messages"])
        requests, shows = overview["counts"]["requests"], overview["counts"]["attention"] - len(found) - messages
        result = await self._mail(notes["mailed"], {
            "Requests that wait for a decision": requests,
            "Shows that need attention": shows,
            "Messages and problems of the servers": messages + len(problems),
        })
        names = f" ({', '.join(problems)})" if problems else ""
        first = ", second server not reached for the first time" if is_unreachable and not problems else ""
        return f"{times.text_of(times.now())} requests {requests}, shows {shows}, messages {messages}, problems {len(problems)}{names}{first}, {result}"

    async def _mail(self, mailed: str | None, counts: dict[str, int]) -> str:
        """Sends the mail if it is due. The time is noted first, so that there are never two mails. A mail that failed is not noted."""
        now = times.now()
        if not any(counts.values()):
            return "no mail needed"
        if not self.settings.alert_to:
            return "no address for a mail"
        if mailed and now - times.time_of(mailed) < PAUSE:
            return "mail already sent"
        self._note(mailed=times.text_of(now))
        try:
            await mail.send_alert(self.settings, counts)
        except ApiError:
            self._note(mailed=mailed)
            return "mail failed"
        return "mail sent"


def main() -> None:
    print(asyncio.run(Check(settings.load()).run()))


if __name__ == "__main__":
    main()
