"""The Mixcloud client. Everything that is known or assumed about Mixcloud's answers is in this file."""

import http.client
import json
import os
import re
import secrets
import ssl
from collections.abc import Callable
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from publisher import files, records
from publisher.settings import Settings

FIELD = re.compile(r"name|description|tags-[0-4]-tag|sections-[0-9]+-(artist|song|start_time)|hosts-[01]-username")
BLOCK = 256 * 1024
MAX_ANSWER = 10_000_000
PAGE, PAGES = 100, 10  # shows that are read when the account is searched
MOST_PAGES = 100  # when all shows are listed
SAME_LENGTH = 3  # seconds
CLOCKS = timedelta(minutes=1)  # by how much the clocks of both sides may differ
WAIT = timedelta(hours=1)  # after a rate limit without a time


class NotConnected(Exception):
    """No connection was made, so nothing was sent."""


class Unclear(Exception):
    """The request was sent, but nobody knows whether it was carried out."""


class Unavailable(Exception):
    """Something could not be read."""


class Refused(Exception):
    """Mixcloud refused the request. The message is Mixcloud's."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status

    @property
    def is_about_account(self) -> bool:
        """The login or its rights were refused, not the show."""
        return self.status in (401, 403)


class Gone(Exception):
    """The show does not exist."""


class RateLimited(Exception):
    def __init__(self, until: datetime):
        super().__init__("rate limit")
        self.until = until


def form_fields(name: str, description: str, tags: list[str], tracks: list[dict]) -> list[tuple[str, str]]:
    """The text fields of an upload. The times of the tracks are whole seconds or None."""
    found = [("name", name)]
    if description:
        found.append(("description", description))
    found += [(f"tags-{index}-tag", tag) for index, tag in enumerate(tags)]
    for index, track in enumerate(tracks):
        found += [(f"sections-{index}-artist", track["artist"]), (f"sections-{index}-song", track["title"])]
        if track["start"] is not None:
            found.append((f"sections-{index}-start_time", str(track["start"])))
    return found


def edit_fields(name: str, description: str, tags: list[str], tracks: list[dict], had_tags: bool, had_tracks: bool) -> list[tuple[str, str]]:
    """The text fields of a correction. Mixcloud keeps what is left out, and one tag or section replaces all of them."""
    found = form_fields(name, description, tags, tracks)
    if not description:
        found.append(("description", ""))
    # Assumed, not measured: one empty tag or section removes all, like the documented empty first host
    if had_tags and not tags:
        found.append(("tags-0-tag", ""))
    if had_tracks and not tracks:
        found += [(f"sections-0-{part}", "") for part in ("artist", "song", "start_time")]
    return found


def host_fields(hosts: list[str]) -> list[tuple[str, str]]:
    """The fields that tag accounts as hosts of a show."""
    return [(f"hosts-{index}-username", name) for index, name in enumerate(hosts)]


def changed_host_fields(hosts: list[str], earlier: list[str]) -> list[tuple[str, str]]:
    """The host fields of a correction, none if the hosts are the same. They replace all hosts, and one empty field removes all."""
    if {name.casefold() for name in hosts} == {name.casefold() for name in earlier}:
        return []
    return host_fields(hosts) or [("hosts-0-username", "")]


def _same_name(one: str, other: str) -> bool:
    """Compares letters and digits only. Mixcloud changes names, for example the case of the first letter."""
    plain = [re.sub(r"[\W_]+", "", name).casefold() for name in (one, other)]
    return plain[0] == plain[1] if plain[0] else one.split() == other.split()


class Mixcloud:
    def __init__(self, settings: Settings, clock: Callable[[], datetime]):
        self.api = settings.mixcloud_api
        self.upload_api = settings.mixcloud_upload_api
        self.user = settings.mixcloud_user
        self.timeout = settings.http_timeout
        self.clock = clock
        with files.open_file(settings.mixcloud_token_file) as file:
            self._token = file.read(10_000).decode("ascii", "replace").strip()
        if not re.fullmatch(r"[!-~]+", self._token):
            raise SystemExit("The file with the Mixcloud token does not hold a token.")

    # Requests

    def _connect(self, base: str) -> tuple[http.client.HTTPConnection, str]:
        parts = urlsplit(base)
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=self.timeout, context=ssl.create_default_context())
        else:
            connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=self.timeout)
        try:
            connection.connect()
        except OSError as error:
            raise NotConnected(type(error).__name__) from None
        return connection, parts.path

    def _head(self, connection: http.client.HTTPConnection, method: str, path: str, **headers: str) -> None:
        connection.putrequest(method, path)
        connection.putheader("Authorization", f"Bearer {self._token}")
        connection.putheader("User-Agent", "station-upload")
        connection.putheader("Accept", "application/json")
        for name, value in headers.items():
            connection.putheader(name.replace("_", "-"), value)
        connection.endheaders()

    def _answer(self, connection: http.client.HTTPConnection) -> tuple[int, dict]:
        """Returns status and body. Raises RateLimited, or Unclear if there is no answer."""
        try:
            answer = connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            raise Unclear(type(error).__name__) from None
        try:
            body = json.loads(answer.read(MAX_ANSWER))
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            body = {}
        body = body if isinstance(body, dict) else {}
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        header = answer.getheader("Retry-After")
        if answer.status == 403 and (error.get("type") == "RateLimitException" or (not error and header)):
            raise RateLimited(self._until(header, error.get("retry_after", body.get("retry_after"))))
        return answer.status, body

    def _until(self, header: str | None, number) -> datetime:
        """The later one of both times that Mixcloud gives."""
        now, found = self.clock(), []
        for value in (header, number):
            try:
                found.append(now + timedelta(seconds=float(value)))
            except (TypeError, ValueError, OverflowError):
                pass
        try:
            found.append(parsedate_to_datetime(header))
        except (TypeError, ValueError):
            pass
        return max((time for time in found if time.tzinfo), default=now + WAIT)

    @staticmethod
    def _problem(status: int, body: dict) -> str:
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        return records.clean_reason(message)[:300] if isinstance(message, str) and message.strip() else f"error {status}"

    def _get(self, path: str) -> dict | None:
        """Returns None if there is nothing at this address."""
        try:
            connection, prefix = self._connect(self.api)
            try:
                self._head(connection, "GET", prefix + path)
                status, body = self._answer(connection)
            finally:
                connection.close()
        except (NotConnected, Unclear, OSError) as error:
            raise Unavailable(str(error) or type(error).__name__) from None
        if status == 404:
            return None
        if status != 200 or not body or "error" in body:
            raise Unavailable(self._problem(status, body))
        return body

    # Reading

    def account(self) -> str | None:
        """The name of the account that the token belongs to."""
        name = (self._get("/me/") or {}).get("username")
        return name if isinstance(name, str) else None

    def _read_show(self, data) -> dict:
        """Takes what is needed from Mixcloud's description of a show."""
        try:
            key, name, length = data["key"], data["name"], data.get("audio_length")
            created = datetime.fromisoformat(data["created_time"].replace("Z", "+00:00"))
            if not isinstance(name, str) or not self._is_own(key) or created.tzinfo is None:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise Unavailable("the description of a show is not as expected") from None
        url = data.get("url")
        hosts = data.get("hosts")
        is_address = isinstance(url, str) and re.fullmatch(r"https://\S+", url) and len(url) <= 1000
        return {
            "key": key, "name": name, "created": created, "url": url if is_address else f"https://www.mixcloud.com{key}",
            "length": length if type(length) in (int, float) and length > 0 else None,
            "hosts": [host["username"] for host in hosts if isinstance(host, dict) and isinstance(host.get("username"), str)]
            if isinstance(hosts, list) else None,
        }

    def _is_own(self, key) -> bool:
        """Whether this is the key of a show on the station's account."""
        if not isinstance(key, str) or len(key) > 1000 or not re.fullmatch(r"/[^/\s?#]+/[^/\s?#]+/", key):
            return False
        user, slug = key.strip("/").split("/")
        return user.casefold() == self.user.casefold() and slug not in (".", "..")

    def show(self, key: str) -> dict | None:
        """One show, or None if it does not exist."""
        if not self._is_own(key):
            raise ValueError("not a show of this account")
        body = self._get(quote(key, safe="/%"))
        return None if body is None else self._read_show(body)

    @staticmethod
    def _fits(show: dict, seconds: float, since: datetime) -> bool:
        """Whether a show has this length and was created since a time."""
        has_length = show["length"] is None or abs(show["length"] - seconds) <= SAME_LENGTH
        return has_length and show["created"] >= since - CLOCKS

    def sent(self, key: str, seconds: float, since: datetime) -> dict | None:
        """The show under the key that Mixcloud gave for an upload. Its name is not compared, Mixcloud may have changed it."""
        show = self.show(key)
        return show if show and self._fits(show, seconds, since) else None

    def find(self, name: str, seconds: float, since: datetime, known: set[str]) -> dict | None:
        """Looks on the account for a show with this name and length that was created since a time. known: keys of other shows."""
        for page in range(PAGES):
            body = self._get(f"/{quote(self.user)}/cloudcasts/?limit={PAGE}&offset={page * PAGE}")
            if body is None or not isinstance(body.get("data"), list):
                raise Unavailable("the list of shows is not as expected")
            shows = [self._read_show(item) for item in body["data"]]
            recent = [show for show in shows if show["created"] >= since - CLOCKS]
            for show in recent:
                if show["key"] not in known and self._fits(show, seconds, since) and _same_name(show["name"], name):
                    return show
            if not recent or len(shows) < PAGE:
                return None
        raise Unavailable("the list of shows is too long")

    def all_shows(self) -> dict[str, str]:
        """Key and name of every show of the account. Raises Unavailable if a page cannot be read, so the list is never partial."""
        found, query = {}, f"limit={PAGE}"
        for _ in range(MOST_PAGES):
            body = self._get(f"/{quote(self.user)}/cloudcasts/?{query}")
            try:
                for show in body["data"]:
                    name = show["name"].encode("utf-8", "replace").decode()
                    found[records.mixcloud_key(show["key"])] = records.clean_reason(name) or show["key"]
                following = body["paging"].get("next")
                if following is None:
                    return found
                # Only the query is used, so that the token goes to no other address
                query = records.matching(r"[!-~]+")(urlsplit(following).query)
            except (KeyError, TypeError, ValueError, AttributeError):
                raise Unavailable("the list of shows is not as expected") from None
        raise Unavailable("the list of shows is too long")

    # Publishing and correcting

    def upload(self, fields: list[tuple[str, str]], audio: Path, picture: Path | None, before: Callable[[], None]) -> str | None:
        """Sends a show. before is called when the connection stands and nothing was sent yet. Returns the key if the answer has one."""
        status, body = self._post(self.upload_api, "/", fields, {"mp3": audio, "picture": picture}, before)
        self._check(status, body)
        result = body.get("result") if isinstance(body.get("result"), dict) else {}
        key = result.get("key", body.get("key"))
        return key if self._is_own(key) else None

    def edit_show(self, key: str, fields: list[tuple[str, str]], picture: Path | None, before: Callable[[], None]) -> None:
        """Changes the details of a show. Sending the same fields twice does no harm."""
        if not self._is_own(key):
            raise ValueError("not a show of this account")
        status, body = self._post(self.api, f"/upload{quote(key, safe='/%')}edit/", fields, {"picture": picture}, before)
        if status == 404:
            raise Gone
        self._check(status, body)

    def _post(
        self, base: str, path: str, fields: list[tuple[str, str]], attached: dict[str, Path | None], before: Callable[[], None],
    ) -> tuple[int, dict]:
        """Sends a form with text fields and files. Returns status and body of the answer."""
        if not all(FIELD.fullmatch(name) for name, _ in fields):
            raise ValueError("a field is not on the list")
        boundary = secrets.token_hex(24)
        texts = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n' for name, value in fields)
        parts: list = [texts.encode("utf-8")]
        opened = []
        try:
            for field, source in attached.items():
                if source is None:
                    continue
                file = files.open_file(source)
                opened.append(file)
                parts += [(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{field}{source.suffix}"\r\n'
                    "Content-Type: application/octet-stream\r\n\r\n"
                ).encode(), file, b"\r\n"]
            parts.append(f"--{boundary}--\r\n".encode())
            size = sum(len(part) if isinstance(part, bytes) else os.fstat(part.fileno()).st_size for part in parts)
            connection, prefix = self._connect(base)
            try:
                before()
                try:
                    self._head(
                        connection, "POST", prefix + path,
                        Content_Type=f"multipart/form-data; boundary={boundary}", Content_Length=str(size),
                    )
                    self._send(connection, parts)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Mixcloud may have answered before it had everything
                except OSError as error:
                    raise Unclear(type(error).__name__) from None
                return self._answer(connection)
            finally:
                connection.close()
        finally:
            for file in opened:
                file.close()

    @staticmethod
    def _send(connection: http.client.HTTPConnection, parts: list) -> None:
        for part in parts:
            if isinstance(part, bytes):
                connection.send(part)
            else:
                while block := part.read(BLOCK):
                    connection.send(block)

    def _check(self, status: int, body: dict) -> None:
        """Whether a change was accepted."""
        result = body.get("result") if isinstance(body.get("result"), dict) else {}
        if 200 <= status < 300 and "error" not in body and result.get("success") is not False:
            return
        if 200 <= status < 300 or 400 <= status < 500:
            raise Refused(self._problem(status, {"error": body.get("error") or result.get("message")}), status)
        raise Unclear(f"error {status}")

    # Deleting

    def delete_show(self, key: str, before: Callable[[], None]) -> None:
        """The only delete request. Called by publisher/deletions.py after a signed approval, and by nothing else."""
        if not self._is_own(key):
            raise ValueError("not a show of this account")
        connection, prefix = self._connect(self.api)
        try:
            before()
            try:
                self._head(connection, "DELETE", f"{prefix}/upload{quote(key, safe='/%')}delete/")
            except OSError as error:
                raise Unclear(type(error).__name__) from None
            status, body = self._answer(connection)
        finally:
            connection.close()
        if status == 404:
            raise Gone
        self._check(status, body)
