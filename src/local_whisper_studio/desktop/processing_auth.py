"""Single-account authentication for the processing service."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from collections import deque
from threading import Lock


def validate_login(username: str, password: str) -> None:
    if not isinstance(username, str) or not re.fullmatch(r"[\w.@+-]{1,80}", username):
        raise ValueError("Enter a username without spaces.")
    if not isinstance(password, str) or not 15 <= len(password) <= 256:
        raise ValueError("Use a password of 15 to 256 characters.")


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, dklen=32, maxmem=256 * 1024**2,
    )


def create_account(username: str, password: str) -> str:
    validate_login(username, password)
    salt = secrets.token_bytes(16)
    return json.dumps({
        "username": username, "salt": salt.hex(), "verifier": _derive(password, salt).hex(),
    })


class LoginBusy(Exception):
    pass


class Account:
    def __init__(self, record: str) -> None:
        data = json.loads(record)
        self.username = data["username"].encode()
        self.salt = bytes.fromhex(data["salt"])
        self.verifier = bytes.fromhex(data["verifier"])
        if not self.username or len(self.salt) != 16 or len(self.verifier) != 32:
            raise ValueError("Invalid processing account.")
        self._sessions: dict[str, float] = {}
        self._failures: deque[float] = deque()
        self._lock = Lock()

    def login(self, credentials: dict) -> str | None:
        if not isinstance(credentials, dict):
            raise ValueError("Expected login credentials.")
        username = credentials.get("username")
        password = credentials.get("password")
        validate_login(username, password)
        # Bound memory use and failed attempts even behind a shared reverse proxy.
        if not self._lock.acquire(timeout=2):
            raise LoginBusy
        try:
            now = time.monotonic()
            while self._failures and self._failures[0] <= now - 60:
                self._failures.popleft()
            if len(self._failures) >= 6:
                raise LoginBusy
            actual = _derive(password, self.salt)
            if not (secrets.compare_digest(actual, self.verifier)
                    and secrets.compare_digest(username.encode(), self.username)):
                self._failures.append(now)
                return None
            token = secrets.token_urlsafe(32)
            self._sessions = {k: end for k, end in self._sessions.items() if end > now}
            if len(self._sessions) >= 64:
                del self._sessions[next(iter(self._sessions))]
            self._sessions[token] = now + 3600
            return token
        finally:
            self._lock.release()

    def valid(self, token: str) -> bool:
        return self._sessions.get(token, 0) > time.monotonic()

    def logout(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)
