"""Messages in Recently Deleted are hidden unless the operator opts in."""

import sqlite3

import pytest

from mac_messages_mcp import policy
from mac_messages_mcp.messages import _connect_sqlite_readonly


def _make_db(path, *, with_recoverable_table=True):
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE message (
            ROWID INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, handle_id INTEGER
        );
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        INSERT INTO message (text, handle_id) VALUES ('live one', 1);
        INSERT INTO message (text, handle_id) VALUES ('deleted one', 1);
        INSERT INTO message (text, handle_id) VALUES ('live two', 1);
        INSERT INTO chat_message_join VALUES (1, 1), (1, 2), (1, 3);
        """,
    )
    if with_recoverable_table:
        db.executescript(
            """
            CREATE TABLE chat_recoverable_message_join (
                chat_id INTEGER, message_id INTEGER, delete_date INTEGER
            );
            INSERT INTO chat_recoverable_message_join VALUES (1, 2, 123);
            """,
        )
    db.commit()
    db.close()
    return str(path)


def _texts(conn):
    return [r[0] for r in conn.execute("SELECT text FROM message ORDER BY ROWID")]


def test_recently_deleted_messages_are_hidden_by_default(tmp_path):
    conn = _connect_sqlite_readonly(_make_db(tmp_path / "chat.db"))

    assert _texts(conn) == ["live one", "live two"]


def test_joins_and_aliases_also_exclude_deleted(tmp_path):
    conn = _connect_sqlite_readonly(_make_db(tmp_path / "chat.db"))

    rows = conn.execute(
        "SELECT m.ROWID, m.text FROM chat_message_join cmj "
        "JOIN message m ON m.ROWID = cmj.message_id ORDER BY m.ROWID",
    ).fetchall()
    subquery = conn.execute(
        "SELECT COUNT(*) FROM chat_message_join WHERE message_id IN "
        "(SELECT ROWID FROM message)",
    ).fetchone()[0]

    assert rows == [(1, "live one"), (3, "live two")]
    assert subquery == 2


def test_opt_in_shows_recently_deleted(tmp_path, monkeypatch):
    monkeypatch.setenv(policy.INCLUDE_DELETED_ENV, "1")
    conn = _connect_sqlite_readonly(_make_db(tmp_path / "chat.db"))

    assert _texts(conn) == ["live one", "deleted one", "live two"]


def test_database_without_recoverable_table_is_untouched(tmp_path):
    path = _make_db(tmp_path / "old.db", with_recoverable_table=False)
    conn = _connect_sqlite_readonly(path)

    assert _texts(conn) == ["live one", "deleted one", "live two"]


def test_connection_stays_read_only_and_database_file_is_unchanged(tmp_path):
    path = _make_db(tmp_path / "chat.db")
    before = (tmp_path / "chat.db").read_bytes()
    conn = _connect_sqlite_readonly(path)

    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO main.message (text) VALUES ('x')")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE sneaky (a)")
    conn.close()

    assert (tmp_path / "chat.db").read_bytes() == before
