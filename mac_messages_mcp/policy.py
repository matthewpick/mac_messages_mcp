"""Operator-controlled safety policy for the privileged tools.

Everything here is configured through environment variables set by whoever
launches the server, never through tool arguments, so a prompt-injected agent
cannot loosen it.

``MAC_MESSAGES_MCP_READ_ONLY``
    ``1``/``true`` hides every tool that sends, schedules, or writes Contacts.
``MAC_MESSAGES_MCP_REQUIRE_CONFIRM``
    On by default. Every send and schedule must be approved by the human
    through MCP elicitation; ``0``/``false`` turns this off for clients that
    gate tool calls themselves.
``MAC_MESSAGES_MCP_INCLUDE_RECENTLY_DELETED``
    Off by default. Messages in Messages.app's Recently Deleted stay in
    ``chat.db`` for up to 30 days; they are hidden from every tool unless this
    is ``1``/``true``.
``MAC_MESSAGES_MCP_INCLUDE_JUNK``
    Off by default. Conversations Messages has flagged as junk/spam
    (``chat.is_filtered = 2``) are hidden from every tool unless this is
    ``1``/``true``. Unknown senders (``is_filtered = 1``) stay visible.
``MAC_MESSAGES_MCP_MAX_SENDS`` / ``MAC_MESSAGES_MCP_SEND_WINDOW_SECONDS``
    At most this many sends per sliding window (default 10 per 600 seconds).
    ``MAX_SENDS=0`` disables the limit.
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque

READ_ONLY_ENV = "MAC_MESSAGES_MCP_READ_ONLY"
REQUIRE_CONFIRM_ENV = "MAC_MESSAGES_MCP_REQUIRE_CONFIRM"
INCLUDE_DELETED_ENV = "MAC_MESSAGES_MCP_INCLUDE_RECENTLY_DELETED"
INCLUDE_JUNK_ENV = "MAC_MESSAGES_MCP_INCLUDE_JUNK"
MAX_SENDS_ENV = "MAC_MESSAGES_MCP_MAX_SENDS"
SEND_WINDOW_ENV = "MAC_MESSAGES_MCP_SEND_WINDOW_SECONDS"

DEFAULT_MAX_SENDS = 10
DEFAULT_SEND_WINDOW_SECONDS = 600

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def _env_flag(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip())
    except ValueError:
        return default


def read_only_mode() -> bool:
    """Whether the server should expose only read tools."""
    return _env_flag(READ_ONLY_ENV, default=False)


def confirmation_required() -> bool:
    """Whether every send/schedule needs human approval (default: yes)."""
    return _env_flag(REQUIRE_CONFIRM_ENV, default=True)


def include_recently_deleted() -> bool:
    """Whether Recently Deleted messages should be visible to the tools."""
    return _env_flag(INCLUDE_DELETED_ENV, default=False)


def include_junk() -> bool:
    """Whether conversations flagged as junk/spam should be visible."""
    return _env_flag(INCLUDE_JUNK_ENV, default=False)


class SendRateLimiter:
    """Sliding-window cap on sends, safe to call from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent: deque[float] = deque()

    def acquire(self) -> str | None:
        """Record one send, or return an error message when over the limit."""
        limit = _env_int(MAX_SENDS_ENV, DEFAULT_MAX_SENDS)
        if limit <= 0:
            return None
        window = max(1, _env_int(SEND_WINDOW_ENV, DEFAULT_SEND_WINDOW_SECONDS))
        now = time.monotonic()
        with self._lock:
            while self._sent and now - self._sent[0] >= window:
                self._sent.popleft()
            if len(self._sent) >= limit:
                retry = int(window - (now - self._sent[0])) + 1
                return (
                    f"Error: send rate limit reached ({limit} per {window}s). "
                    f"Nothing was sent; try again in about {retry}s."
                )
            self._sent.append(now)
        return None

    def reset(self) -> None:
        with self._lock:
            self._sent.clear()
