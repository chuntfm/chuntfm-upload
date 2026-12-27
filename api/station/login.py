"""The single admin login of the station: stored hashes, sessions and the block after wrong logins."""

import hashlib
import hmac
import ipaddress
import json
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta

from station.errors import ApiError
from station.state import State

FILE = "admin.json"
ROUNDS = 600_000
MIN_PASSWORD = 16
MAX_WRONG = 5
BLOCK = timedelta(hours=1)
SESSION = timedelta(hours=12)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def proof_of(password: str, admin_key: str) -> str:
    """Derives the login proof as the admin page does."""
    salt = hashlib.sha256(f"chunt-admin-salt:{admin_key}".encode()).digest()
    main = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    return hmac.new(main, b"login", "sha256").hexdigest()


def store_key(state: State, admin_key: str) -> None:
    """Stores a new admin key. The proof depends on the key, so the old one is dropped."""
    with state.lock():
        state.write(FILE, json.dumps({"key": digest(admin_key), "proof": None}))


def is_admin_key(state: State, admin_key: str) -> bool:
    stored = json.loads(state.read(FILE) or "{}").get("key")
    return bool(stored) and hmac.compare_digest(stored, digest(admin_key))


def store_proof(state: State, proof: str) -> None:
    with state.lock():
        state.write(FILE, json.dumps({**json.loads(state.read(FILE)), "proof": digest(proof)}))


def address_group(address: str) -> str:
    """An IPv6 connection usually owns a whole /64 network, so that counts as one address."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((parsed, 64), strict=False)) if parsed.version == 6 else str(parsed)


class Login:
    def __init__(self, state: State, clock: Callable[[], datetime]):
        self.state = state
        self.clock = clock
        self.wrong: dict[str, tuple[int, datetime]] = {}  # number and time of the last wrong logins
        self.sessions: dict[str, tuple[datetime, str]] = {}  # hash of the token: end, admin file at the login

    def login(self, key: str, proof: str, address: str) -> tuple[str, datetime]:
        now = self.clock()
        address = address_group(address)
        self.wrong = {name: entry for name, entry in self.wrong.items() if entry[1] + BLOCK > now}
        count, last = self.wrong.get(address, (0, now))
        if count >= MAX_WRONG:
            raise ApiError(429, "blocked", "There were too many wrong attempts. Please try again later.",
                           retry_after=max(1, round((last + BLOCK - now).total_seconds())))
        saved = self.state.read(FILE)
        stored = json.loads(saved or "{}")
        key_fits = hmac.compare_digest(stored.get("key") or "", digest(key))
        proof_fits = hmac.compare_digest(stored.get("proof") or "", digest(proof))
        if not (key_fits & proof_fits):
            self.wrong[address] = (count + 1, now)
            if count + 1 == MAX_WRONG:
                self.state.log(now, "login blocked after wrong attempts")
            raise ApiError(401, "login_failed", "The admin link or the password is not correct.")
        self.wrong.pop(address, None)
        self.sessions = {name: entry for name, entry in self.sessions.items() if entry[0] > now}
        token = secrets.token_urlsafe(32)
        self.sessions[digest(token)] = (now + SESSION, saved)
        self.state.log(now, "login")
        return token, now + SESSION

    def check(self, token: str) -> None:
        """A session ends after its time, by a logout, and when the admin link or the password is replaced."""
        end, saved = self.sessions.get(digest(token), (None, None))
        if end is None or end <= self.clock() or saved != self.state.read(FILE):
            self.sessions.pop(digest(token), None)
            raise ApiError(401, "session_expired", "The session has ended.")

    def logout(self, token: str) -> None:
        if self.sessions.pop(digest(token), None):
            self.state.log(self.clock(), "logout")
