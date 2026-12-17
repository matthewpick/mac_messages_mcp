"""Shared pytest fixtures.

The suite must never touch the machine it runs on: no real Messages sends, no
reads of the real chat.db or Contacts, no dependence on the operator's policy
environment. These autouse fixtures enforce that for every test.
"""

import subprocess

import pytest

from mac_messages_mcp import policy
from mac_messages_mcp.messages import _ATTACHMENT_DIRS_ENV
from mac_messages_mcp.server import send_limiter

_REAL_POPEN_INIT = subprocess.Popen.__init__
_BLOCKED_PROGRAMS = {"osascript", "open", "sqlite3"}


def _guarded_popen_init(self, args, *a, **k):
    argv = args.split() if isinstance(args, str) else [str(x) for x in args]
    if argv and argv[0].rsplit("/", 1)[-1] in _BLOCKED_PROGRAMS:
        raise AssertionError(
            f"test tried to run {argv[0]!r} for real; mock "
            "mac_messages_mcp.messages.run_applescript instead",
        )
    return _REAL_POPEN_INIT(self, args, *a, **k)


@pytest.fixture(autouse=True)
def _no_real_side_effects(tmp_path, monkeypatch):
    """Block real osascript calls and point ~ at an empty temp directory.

    Redirecting HOME means chat.db, AddressBook and Attachments resolve to
    nothing, so tests never read the developer's real messages. It also makes
    each test's tmp_path the only allowed attachment root.
    """
    monkeypatch.setattr(subprocess.Popen, "__init__", _guarded_popen_init)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(tmp_path))


@pytest.fixture(autouse=True)
def _neutral_policy(monkeypatch):
    """Start every test with confirmation off and no rate limit.

    Policy tests opt in explicitly. Confirmation defaults to on in production,
    but most tests call the tool functions directly with no MCP context.
    """
    monkeypatch.setenv(policy.REQUIRE_CONFIRM_ENV, "0")
    monkeypatch.setenv(policy.MAX_SENDS_ENV, "0")
    monkeypatch.delenv(policy.READ_ONLY_ENV, raising=False)
    monkeypatch.delenv(policy.INCLUDE_JUNK_ENV, raising=False)
    monkeypatch.delenv(policy.INCLUDE_DELETED_ENV, raising=False)
    send_limiter.reset()
