"""Operator policy: forced confirmation, send rate limit, read-only mode."""

import asyncio
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

from mac_messages_mcp import policy
from mac_messages_mcp.server import (
    _dispatch_scheduled_message,
    send_limiter,
    tool_schedule_message,
    tool_send_message,
)
from mac_messages_mcp.scheduler import ScheduledMessage


class _Ctx:
    def __init__(self, action="accept", approve=True):
        self.calls = 0
        self._result = SimpleNamespace(
            action=action,
            data=SimpleNamespace(approve=approve),
        )

    async def elicit(self, message, schema):
        self.calls += 1
        return self._result


def _send(ctx, **kw):
    return asyncio.run(
        tool_send_message(recipient="+15551234567", message="hi", ctx=ctx, **kw),
    )


# -- forced confirmation -----------------------------------------------------


def test_confirmation_is_on_by_default(monkeypatch):
    monkeypatch.delenv(policy.REQUIRE_CONFIRM_ENV)
    assert policy.confirmation_required() is True


def test_send_asks_even_when_agent_passes_confirm_false(monkeypatch):
    monkeypatch.setenv(policy.REQUIRE_CONFIRM_ENV, "1")
    ctx = _Ctx()
    with patch("mac_messages_mcp.server.send_message", return_value="SENT") as send:
        result = _send(ctx, confirm=False)

    assert ctx.calls == 1
    assert "SENT" in result
    send.assert_called_once()


def test_send_declined_sends_nothing(monkeypatch):
    monkeypatch.setenv(policy.REQUIRE_CONFIRM_ENV, "1")
    ctx = _Ctx(action="decline")
    with patch("mac_messages_mcp.server.send_message") as send:
        result = _send(ctx)

    assert "did not approve" in result
    send.assert_not_called()


def test_send_without_context_is_refused_when_confirmation_required(monkeypatch):
    monkeypatch.setenv(policy.REQUIRE_CONFIRM_ENV, "1")
    with patch("mac_messages_mcp.server.send_message") as send:
        result = _send(None)

    assert "Nothing was sent" in result
    send.assert_not_called()


def test_schedule_requires_approval_and_queues_nothing_when_declined(monkeypatch):
    monkeypatch.setenv(policy.REQUIRE_CONFIRM_ENV, "1")
    ctx = _Ctx(action="cancel")
    with patch("mac_messages_mcp.server.scheduler.schedule") as schedule:
        result = asyncio.run(
            tool_schedule_message(
                recipient="+15551234567",
                message="later",
                send_at="2099-01-01T00:00:00+00:00",
                ctx=ctx,
            ),
        )

    assert ctx.calls == 1
    assert "did not approve" in result
    schedule.assert_not_called()


# -- rate limit --------------------------------------------------------------


def test_rate_limit_blocks_after_max_sends(monkeypatch):
    monkeypatch.setenv(policy.MAX_SENDS_ENV, "2")
    with patch("mac_messages_mcp.server.send_message", return_value="SENT") as send:
        results = [_send(None) for _ in range(3)]

    assert [("SENT" in r) for r in results] == [True, True, False]
    assert "rate limit" in results[2]
    assert send.call_count == 2


def test_rate_limit_window_expires(monkeypatch):
    monkeypatch.setenv(policy.MAX_SENDS_ENV, "1")
    monkeypatch.setenv(policy.SEND_WINDOW_ENV, "10")
    limiter = policy.SendRateLimiter()
    with patch("mac_messages_mcp.policy.time.monotonic", side_effect=[0, 5, 11]):
        assert limiter.acquire() is None
        assert "rate limit" in limiter.acquire()
        assert limiter.acquire() is None


def test_scheduled_dispatch_counts_against_the_limit(monkeypatch):
    monkeypatch.setenv(policy.MAX_SENDS_ENV, "1")
    job = ScheduledMessage(id="msg-1", recipient="+15551234567", message="x", send_at=0)
    with patch("mac_messages_mcp.server.send_message", return_value="SENT") as send:
        first = _dispatch_scheduled_message(job)
        second = _dispatch_scheduled_message(job)

    assert first == "SENT"
    assert "rate limit" in second
    send.assert_called_once()


def test_zero_disables_rate_limit():
    send_limiter.reset()
    with patch("mac_messages_mcp.server.send_message", return_value="SENT"):
        assert all("SENT" in _send(None) for _ in range(25))


# -- read-only mode ----------------------------------------------------------


def _tool_names(read_only: bool) -> set[str]:
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
    if read_only:
        env[policy.READ_ONLY_ENV] = "1"
    code = (
        "import asyncio, json\n"
        "from mac_messages_mcp.server import mcp\n"
        "print(json.dumps([t.name for t in asyncio.run(mcp.list_tools())]))\n"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return set(json.loads(out.stdout.strip().splitlines()[-1]))


def test_read_only_mode_hides_every_write_tool():
    full = _tool_names(read_only=False)
    read_only = _tool_names(read_only=True)

    hidden = {
        "tool_send_message",
        "tool_schedule_message",
        "tool_cancel_scheduled_message",
        "tool_create_contact",
    }
    assert hidden <= full
    assert not hidden & read_only
    assert "tool_get_recent_messages" in read_only
    assert read_only == full - hidden


def test_schedule_tool_output_is_still_wrapped_as_untrusted():
    result = asyncio.run(
        tool_schedule_message(
            recipient="+15551234567",
            message="later",
            send_at="tomorrow",
        ),
    )

    assert result.startswith("<untrusted-mcp-output>")
