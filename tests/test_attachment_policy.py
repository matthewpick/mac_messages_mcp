"""Outgoing attachments are limited to an allowlist of folders. Nothing is sent."""

import asyncio
from unittest.mock import patch

from mac_messages_mcp.messages import (
    _ATTACHMENT_DIRS_ENV,
    _prepare_attachment_paths,
    send_message,
)
from mac_messages_mcp.server import tool_schedule_message


def test_file_inside_allowed_root_is_accepted(tmp_path):
    doc = tmp_path / "ok.txt"
    doc.write_text("x", encoding="utf-8")

    paths, error = _prepare_attachment_paths([str(doc)])

    assert error is None
    assert paths == [str(doc.resolve())]


def test_file_outside_allowed_root_is_rejected(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("key", encoding="utf-8")
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(allowed))

    paths, error = _prepare_attachment_paths([str(secret)])

    assert paths == []
    assert "outside the allowed folders" in error


def test_symlink_escaping_allowed_root_is_rejected(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    secret = tmp_path / "id_rsa"
    secret.write_text("key", encoding="utf-8")
    (allowed / "innocent.txt").symlink_to(secret)
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(allowed))

    _, error = _prepare_attachment_paths([str(allowed / "innocent.txt")])

    assert "outside the allowed folders" in error


def test_dotdot_traversal_is_rejected(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("key", encoding="utf-8")
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(allowed))

    _, error = _prepare_attachment_paths([str(allowed / ".." / "secret.txt")])

    assert "outside the allowed folders" in error


def test_hidden_file_inside_allowed_root_is_rejected(tmp_path):
    hidden_dir = tmp_path / ".aws"
    hidden_dir.mkdir()
    (hidden_dir / "credentials").write_text("x", encoding="utf-8")
    dotfile = tmp_path / ".env"
    dotfile.write_text("x", encoding="utf-8")

    for target in (hidden_dir / "credentials", dotfile):
        _, error = _prepare_attachment_paths([str(target)])
        assert "hidden" in error


def test_default_roots_exclude_home_dotfolders(monkeypatch, tmp_path):
    monkeypatch.delenv(_ATTACHMENT_DIRS_ENV)
    monkeypatch.setenv("HOME", str(tmp_path))
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    key = ssh / "id_ed25519"
    key.write_text("k", encoding="utf-8")
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    ok = downloads / "a.txt"
    ok.write_text("a", encoding="utf-8")

    assert _prepare_attachment_paths([str(key)])[1] is not None
    assert _prepare_attachment_paths([str(ok)])[1] is None


def test_one_bad_path_blocks_the_whole_send(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    good = allowed / "a.txt"
    good.write_text("a", encoding="utf-8")
    bad = tmp_path / "b.txt"
    bad.write_text("b", encoding="utf-8")
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(allowed))

    with patch("mac_messages_mcp.messages._send_message_to_recipient") as dispatch:
        result = send_message(
            "+15551234567",
            "hi",
            attachment_paths=[str(good), str(bad)],
        )

    assert "outside the allowed folders" in result
    dispatch.assert_not_called()


def test_schedule_rejects_disallowed_attachment_up_front(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    bad = tmp_path / "b.txt"
    bad.write_text("b", encoding="utf-8")
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(allowed))

    result = asyncio.run(
        tool_schedule_message(
            recipient="+15551234567",
            message="hi",
            send_at="2099-01-01T00:00:00Z",
            attachment_paths=[str(bad)],
        ),
    )

    assert "outside the allowed folders" in result
