"""Pairing a phone without typing the password (plan phone-access 2.4).

On this machine, Settings → Network → **Add a phone** makes a one-time code (`new()`) and shows a QR code of
`https://<address>/pair#<code>`. The phone opens it; `/pair` reads the code from the fragment (never sent in a URL the
server logs) and posts it to `POST /api/lan/pair`, which takes it (`take()`) and gives the device a session exactly as
a password sign-in does. A code works once, for `CODE_S` seconds, and lives only in memory (a restart forgets it).
Wrong codes count toward the address's lockout like wrong passwords.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any, Callable

CODE_S = 300
MAX_CODES = 8


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


class Pairing:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._codes: dict[str, float] = {}              # sha256(code) → when it stops working

    def _prune(self) -> None:
        now = self.clock()
        self._codes = {h: t for h, t in self._codes.items() if t > now}

    def new(self) -> dict[str, Any]:
        """A fresh code; the oldest ones go when more than MAX_CODES wait."""
        self._prune()
        while len(self._codes) >= MAX_CODES:
            self._codes.pop(min(self._codes, key=self._codes.get))
        code = secrets.token_urlsafe(16)
        expires = self.clock() + CODE_S
        self._codes[_hash(code)] = expires
        return {"code": code, "expires": expires}

    def take(self, code: str | None) -> bool:
        """True once for a code that is still good; it can't be used again."""
        self._prune()
        if not code or len(code) > 200:
            return False
        return self._codes.pop(_hash(code), None) is not None

    @property
    def waiting(self) -> int:
        self._prune()
        return len(self._codes)
