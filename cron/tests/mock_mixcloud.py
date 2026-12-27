"""Stand-in for Mixcloud on this computer. Also a program: python3 tests/mock_mixcloud.py --user NAME [--port 8090]"""

import argparse
import hashlib
import json
import re
import socket
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

REQUESTS: list["Seen"] = []  # every request to every mock of this process


@dataclass
class Seen:
    method: str
    path: str
    fields: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)


def audio_length(content: bytes) -> int:
    with tempfile.NamedTemporaryFile() as file:
        file.write(content)
        file.flush()
        command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file.name]
        return int(float(subprocess.run(command, capture_output=True, text=True).stdout.strip() or 0))


def read_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, bytes]]:
    boundary = b"--" + content_type.split("boundary=")[1].encode()
    fields, sent = {}, {}
    for part in body.split(boundary)[1:-1]:
        head, _, content = part.removeprefix(b"\r\n").partition(b"\r\n\r\n")
        name = re.search(rb'name="([^"]*)"', head)[1].decode()
        content = content.removesuffix(b"\r\n")
        if b"filename=" in head:
            sent[name] = content
        else:
            fields[name] = content.decode()
    return fields, sent


class MockMixcloud:
    """uploads, edits, deletes, lists and looks hold what happens to the next requests, in order. After that everything works.

    uploads: ok, no_key, late, 500, 500_stored, drop, answer_lost, timeout, invalid, rate_limit, forbidden, garbage
    edits: ok, 500, 500_done, answer_lost, refused, refused_200, rate_limit
    deletes: ok, 500, 500_done, answer_lost, refused, rate_limit
    lists (pages of the list of shows) and looks (single shows): ok, 500, answer_lost, garbage, rate_limit
    """

    def __init__(self, user: str, token: str | None = None, clock=lambda: datetime.now(timezone.utc), port: int = 0):
        self.user, self.token, self.clock = user, token, clock
        self.rename = None  # a function that changes the name of an upload, as Mixcloud does
        self.uploads: list[str] = []
        self.edits: list[str] = []
        self.deletes: list[str] = []
        self.lists: list[str] = []
        self.looks: list[str] = []
        self.shows: list[dict] = []
        self.requests: list[Seen] = []
        self.reports_length = True
        self.listing_works = True
        self.limits_account = False
        self.retry_after = 600
        self.settle = 0  # seconds until a new show is listed. Until then its address answers without the usual fields,
        # and another upload replaces it, as seen on the real service.
        self.accepted: set[str] = set()  # the usernames that can be tagged as hosts, as Mixcloud writes them
        self.refuses_hosts = False  # whether a correction with another username is refused. Otherwise only its hosts are ignored
        self.reports_hosts = True  # whether a show has the key hosts
        self.lists_hosts = True  # the same for the list of shows
        self.slug = None  # the slug of the next show, percent-encoded as in a key
        self.on_upload = lambda: None  # called when an upload arrives
        self.stopping = threading.Event()
        mock = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self):
                mock.handle(self)

            do_GET = do_POST = do_DELETE = do_PUT = handle_any

            def log_message(self, *arguments):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, address):
                pass  # connections that a test cuts

        self.server = Server(("127.0.0.1", port), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()
        self.server.shutdown()
        self.server.server_close()

    # What a test looks at

    def sent(self) -> list[Seen]:
        """The uploads."""
        return [seen for seen in self.requests if seen.method == "POST" and seen.path == "/"]

    def edited(self) -> list[Seen]:
        return [seen for seen in self.requests if seen.method == "POST" and seen.path != "/"]

    def deleted(self) -> list[str]:
        """The keys in all delete requests."""
        found = [re.fullmatch(r"/upload(/.*/)delete/", seen.path) for seen in self.requests if seen.method == "DELETE"]
        return [unquote(match[1]) for match in found]

    def visible(self) -> list[dict]:
        return [show for show in self.shows if show["visible"] <= self.clock()]

    # Answers

    def handle(self, handler: BaseHTTPRequestHandler) -> None:
        body = self.read(handler)
        path = urlsplit(handler.path)
        headers = {name: value for name, value in handler.headers.items() if name.lower() != "authorization"}
        seen = Seen(handler.command, handler.path, headers=headers)
        self.requests.append(seen)
        REQUESTS.append(seen)
        given = handler.headers.get("Authorization", "")
        if not given.startswith("Bearer ") or (self.token and given != f"Bearer {self.token}"):
            return self.answer(handler, 401, {"error": {"type": "OAuthException", "message": "Invalid token"}})
        if handler.command == "POST" and path.path == "/":
            return self.upload(handler, seen, body)
        if handler.command == "POST" and (match := re.fullmatch(r"/upload(/[^/]+/[^/]+/)edit/", path.path)):
            return self.edit(handler, seen, body, unquote(match[1]))
        if handler.command == "DELETE" and (match := re.fullmatch(r"/upload(/[^/]+/[^/]+/)delete/", path.path)):
            return self.delete(handler, unquote(match[1]))
        if handler.command == "GET" and path.path == "/me/":
            if self.limits_account:
                return self.limit(handler)
            return self.answer(handler, 200, {"username": self.user, "key": f"/{self.user}/"})
        if handler.command == "GET" and path.path == f"/{self.user}/cloudcasts/":
            if not self.listing_works:
                return self.answer(handler, 500, {})
            if self.fails(handler, self.lists):
                return None
            query = parse_qs(path.query)
            first, count = int(query.get("offset", ["0"])[0]), int(query.get("limit", ["20"])[0])
            newest = sorted(self.visible(), key=lambda show: show["created"], reverse=True)
            following = f"{self.address}{path.path}?limit={count}&offset={first + count}"
            paging = {"next": following} if first + count < len(newest) else {}
            return self.answer(handler, 200, {"data": [self.describe(show, self.lists_hosts) for show in newest[first:first + count]], "paging": paging})
        if handler.command == "GET":
            if self.fails(handler, self.looks):
                return None
            for show in self.shows:
                if unquote(show["key"]) == unquote(path.path) and show["visible"] <= self.clock():
                    return self.answer(handler, 200, self.describe(show))
                if unquote(show["key"]) == unquote(path.path) and show.get("settling"):
                    return self.answer(handler, 200, {"url": f"https://www.mixcloud.com{show['key']}"})
        return self.answer(handler, 404, {"error": {"type": "NotFound", "message": "Not found"}})

    @staticmethod
    def read(handler: BaseHTTPRequestHandler) -> bytes:
        length, blocks = int(handler.headers.get("Content-Length") or 0), []
        while length and (block := handler.rfile.read(min(length, 1 << 20))):
            blocks.append(block)
            length -= len(block)
        return b"".join(blocks)

    @staticmethod
    def answer(handler: BaseHTTPRequestHandler, status: int, content: dict, **headers: str) -> None:
        body = json.dumps(content).encode()
        handler.send_response(status)
        for name, value in {"Content-Type": "application/json", "Content-Length": str(len(body)), **headers}.items():
            handler.send_header(name.replace("_", "-"), value)
        handler.end_headers()
        handler.wfile.write(body)

    def limit(self, handler) -> None:
        error = {"type": "RateLimitException", "message": "Too many requests", "retry_after": self.retry_after}
        self.answer(handler, 403, {"error": error}, Retry_After=str(self.retry_after))

    def fails(self, handler, answers: list[str]) -> bool:
        """Takes the next entry of lists or looks, and answers if it is a failure."""
        how = answers.pop(0) if answers else "ok"
        if how == "500":
            self.answer(handler, 500, {})
        elif how == "answer_lost":
            self.cut(handler)
        elif how == "garbage":
            self.answer(handler, 200, {"unexpected": []})
        elif how == "rate_limit":
            self.limit(handler)
        return how != "ok"

    @staticmethod
    def cut(handler) -> None:
        handler.close_connection = True
        handler.connection.shutdown(socket.SHUT_RDWR)

    def describe(self, show: dict, has_hosts: bool = True) -> dict:
        found = {
            "key": show["key"], "name": show["name"], "url": f"https://www.mixcloud.com{show['key']}",
            "created_time": show["created"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if self.reports_hosts and has_hosts:
            found["hosts"] = [{"username": name} for name in show["hosts"]]
        return {**found, "audio_length": show["length"]} if self.reports_length else found

    def add(self, name: str, length: int, created: datetime | None = None, visible: datetime | None = None) -> str:
        """Adds a show, also for tests that put one there by hand. Returns its key."""
        base = self.slug if self.slug is not None else re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        self.slug = None
        taken = {show["key"] for show in self.shows}
        slug = next(slug for slug in (base, *(f"{base}-{number}" for number in range(2, 999))) if f"/{self.user}/{slug}/" not in taken)
        created = created or self.clock()
        self.shows.append({
            "key": f"/{self.user}/{slug}/", "name": name, "length": length, "created": created, "visible": visible or created,
            "description": "", "tags": [], "sections": [], "picture": None, "hosts": [],
        })
        return f"/{self.user}/{slug}/"

    def tag(self, show: dict, seen: Seen, is_edit: bool) -> bool:
        """Usernames that are not accepted are ignored in an upload. In a correction one of them stops all changes of hosts."""
        sent = [value for name, value in sorted(seen.fields.items()) if re.fullmatch(r"hosts-[01]-username", name)]
        known = {name.lower(): name for name in self.accepted}
        found = [known[name.lower()] for name in sent if name.lower() in known]
        if is_edit and len(found) < len([name for name in sent if name]):
            return False
        if sent:
            show["hosts"] = found
        return True

    @staticmethod
    def change(show: dict, seen: Seen) -> None:
        """What is left out stays as it is. Any tag replaces all tags, any section all sections. Empty values are dropped."""
        show.update({name: seen.fields[name] for name in ("name", "description") if name in seen.fields})
        show.update({"picture": seen.files["picture"]} if "picture" in seen.files else {})
        tags, sections = {}, {}
        for name, value in seen.fields.items():
            if match := re.fullmatch(r"tags-(\d+)-tag", name):
                tags[int(match[1])] = value
            if match := re.fullmatch(r"sections-(\d+)-(\w+)", name):
                sections.setdefault(int(match[1]), {}).update({match[2]: value} if value else {})
        if tags:
            show["tags"] = [tag for _, tag in sorted(tags.items()) if tag]
        if sections:
            show["sections"] = [section for _, section in sorted(sections.items()) if section]

    def upload(self, handler, seen: Seen, body: bytes) -> None:
        seen.fields, seen.files = read_form(handler.headers["Content-Type"], body)
        self.on_upload()
        how = self.uploads.pop(0) if self.uploads else "ok"
        if how == "rate_limit":
            return self.limit(handler)
        if how == "forbidden":
            return self.answer(handler, 403, {"error": {"type": "PermissionError", "message": "Not allowed"}})
        if how == "invalid":
            return self.answer(handler, 400, {"error": {"type": "ValidationError", "message": "The audio\nis not valid"}})
        if how == "500":
            return self.answer(handler, 500, {})
        if how == "drop":
            return self.cut(handler)
        if how == "timeout":
            self.stopping.wait(30)
            return self.cut(handler)
        visible = self.clock() + timedelta(minutes=30) if how == "late" else None
        if self.settle and not visible:
            self.shows = [show for show in self.shows if not (show.get("settling") and show["visible"] > self.clock())]
            visible = self.clock() + timedelta(seconds=self.settle)
        key = self.add(seen.fields["name"], audio_length(seen.files["mp3"]), visible=visible)
        self.shows[-1]["settling"] = bool(self.settle) and how != "late"
        self.shows[-1]["sha256"] = hashlib.sha256(seen.files["mp3"]).hexdigest()
        self.change(self.shows[-1], seen)
        if self.rename:
            self.shows[-1]["name"] = self.rename(self.shows[-1]["name"])
        self.tag(self.shows[-1], seen, is_edit=False)
        if how == "500_stored":
            return self.answer(handler, 502, {})
        if how == "answer_lost":
            return self.cut(handler)
        result = {"success": True, "message": "Uploaded"} | ({"key": key} if how in ("ok", "late") else {})
        return self.answer(handler, 200, {"unexpected": []} if how == "garbage" else {"result": result})

    def edit(self, handler, seen: Seen, body: bytes, key: str) -> None:
        """The key stays the same after a new name, as seen on the real service."""
        seen.fields, seen.files = read_form(handler.headers["Content-Type"], body)
        how = self.edits.pop(0) if self.edits else "ok"
        if how == "rate_limit":
            return self.limit(handler)
        if how == "refused":
            return self.answer(handler, 400, {"error": {"type": "Error", "message": "The name\nis not valid"}})
        if how == "refused_200":
            return self.answer(handler, 200, {"result": {"success": False, "message": "The name\nis not valid"}})
        if how == "500":
            return self.answer(handler, 500, {})
        found = [show for show in self.shows if unquote(show["key"]) == key]
        if not found:
            return self.answer(handler, 404, {"error": {"type": "NotFound", "message": "Not found"}})
        if not self.tag(found[0], seen, is_edit=True) and self.refuses_hosts:
            return self.answer(handler, 400, {"error": {"type": "Error", "message": "A host is not valid"}})
        self.change(found[0], seen)
        if how == "500_done":
            return self.answer(handler, 500, {})
        if how == "answer_lost":
            return self.cut(handler)
        return self.answer(handler, 200, {"result": {"success": True, "message": "Edited"}})

    def delete(self, handler, key: str) -> None:
        how = self.deletes.pop(0) if self.deletes else "ok"
        if how == "rate_limit":
            return self.limit(handler)
        if how == "refused":
            return self.answer(handler, 400, {"error": {"type": "Error", "message": "This show is locked"}})
        if how == "500":
            return self.answer(handler, 500, {})
        found = [show for show in self.shows if unquote(show["key"]) == key]
        if not found:
            return self.answer(handler, 404, {"error": {"type": "NotFound", "message": "Not found"}})
        self.shows.remove(found[0])
        if how == "500_done":
            return self.answer(handler, 500, {})
        if how == "answer_lost":
            return self.cut(handler)
        return self.answer(handler, 200, {"result": {"success": True}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True, help="name of the account")
    parser.add_argument("--port", type=int, default=8090)
    options = parser.parse_args()
    server = MockMixcloud(options.user, port=options.port)
    print(f"Mock of Mixcloud for the account {options.user} on {server.address}", flush=True)
    server.server.serve_forever()
