"""Looks what waits for the station or is broken, and sends at most one mail a day, for open requests and for new things.

The scheduler of the web host starts it every 15 minutes.
"""

import asyncio
import json
from datetime import timedelta

from station import mail, settings, times
from station.admin import Admin, state_of
from station.errors import ApiError
from station.folder import Folder
from station.hosts import Hosts
from station.remote import Remote
from station.state import State
from station.uploads import Uploads, handle_of

FILE = "check.json"  # { unreachable, mailed, known }: result of the last check, time of the last mail, keys of what was there then
PAUSE = timedelta(hours=24)


class Check:
    def __init__(self, chosen: settings.Settings):
        self.settings = chosen
        self.state = State(chosen.state_dir)

    def _notes(self) -> dict:
        return {"unreachable": False, "mailed": None, "known": [], **json.loads(self.state.read(FILE) or "{}")}

    def _note(self, **changes) -> None:
        with self.state.lock():
            self.state.write(FILE, json.dumps({**self._notes(), **changes}))

    async def _overview(self) -> tuple[dict, set[str]]:
        """What the admin page shows, and a key without the ID for each show with a problem."""
        remote = Remote(self.settings)
        hosts, folder = Hosts(self.state), Folder(remote, self.state)
        uploads = Uploads(self.settings, hosts, folder, times.now)
        try:
            admin = Admin(self.settings, self.state, hosts, folder, uploads, times.now)
            overview, now = await admin.overview(), times.now()
            states = {upload: state_of(record, admin.last, now) for upload, record in admin.last.records.items()}
            return overview, {
                f"show {handle_of(upload)} {state}" for upload, state in states.items() if state not in (None, "waiting", "processing")
            }
        finally:
            await remote.close()

    async def run(self) -> str:
        """One check. Returns the line for the log."""
        (overview, keys), notes = await self._overview(), self._notes()
        found = overview["system"]["problems"]
        is_unreachable = "unreachable" in found
        # One failed connection is not a problem yet.
        problems = [problem for problem in found if problem != "unreachable" or notes["unreachable"]]
        keys |= {f"request {request['number']}" for request in overview["requests"]}
        keys |= {f"message {message['handle']}" for message in overview["messages"]}
        keys |= {f"problem {problem}" for problem in problems}
        # What is gone is forgotten. Nobody knows what is gone while the second server cannot be reached.
        known = {key for key in notes["known"] if key in keys or is_unreachable}
        self._note(unreachable=is_unreachable, known=sorted(known))
        messages = len(overview["messages"])
        requests, shows = overview["counts"]["requests"], overview["counts"]["attention"] - len(found) - messages
        result = await self._mail(notes["mailed"], {
            "Requests to decide": requests,
            "Shows with problems": shows,
            "Server messages": messages + len(problems),
        }, keys, known)
        names = f" ({', '.join(problems)})" if problems else ""
        first = ", second server not reached for the first time" if is_unreachable and not problems else ""
        return f"{times.text_of(times.now())} requests {requests}, shows {shows}, messages {messages}, problems {len(problems)}{names}{first}, {result}"

    async def _mail(self, mailed: str | None, counts: dict[str, int], keys: set[str], known: set[str]) -> str:
        """Sends the mail if it is due. The time is noted first, so that there are never two mails. A mail that failed is not noted.

        keys: everything that is there. known: what of it was there at the last mail.
        """
        now = times.now()
        if not any(counts.values()):
            return "no mail needed"
        if not self.settings.alert_to:
            return "no address for a mail"
        if mailed and now - times.time_of(mailed) < PAUSE:
            return "mail already sent"
        if not counts["Requests to decide"] and keys <= known:
            return "nothing new"
        self._note(mailed=times.text_of(now))
        try:
            await mail.send_alert(self.settings, counts)
        except ApiError:
            self._note(mailed=mailed)
            return "mail failed"
        self._note(known=sorted(keys | known))
        return "mail sent"


def main() -> None:
    print(asyncio.run(Check(settings.load()).run()))


if __name__ == "__main__":
    main()
