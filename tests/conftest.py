"""Shared pytest fixtures."""

import pytest

from mac_messages_mcp.messages import _ATTACHMENT_DIRS_ENV


@pytest.fixture(autouse=True)
def _allow_tmp_path_attachments(tmp_path, monkeypatch):
    """Allow each test's tmp_path as an attachment root.

    Tests build their attachment files under tmp_path; the default allowlist
    (~/Downloads and friends) would otherwise reject them.
    """
    monkeypatch.setenv(_ATTACHMENT_DIRS_ENV, str(tmp_path))
