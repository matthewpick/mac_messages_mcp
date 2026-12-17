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


# -- junk conversations ------------------------------------------------------


def _make_chat_db(path, *, with_is_filtered=True, null_filter=False):
    """Three chats (normal, unknown sender, junk) with one message each."""
    db = sqlite3.connect(path)
    col = ", is_filtered INTEGER" if with_is_filtered else ""
    db.executescript(
        f"""
        CREATE TABLE chat (
            ROWID INTEGER PRIMARY KEY AUTOINCREMENT, chat_identifier TEXT{col}
        );
        CREATE TABLE message (
            ROWID INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, handle_id INTEGER
        );
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        INSERT INTO message (text, handle_id) VALUES
            ('normal text', 1), ('unknown sender text', 2), ('junk text', 3);
        INSERT INTO chat_message_join VALUES (1, 1), (2, 2), (3, 3);
        """,
    )
    values = (None, None, None) if null_filter else (0, 1, 2)
    for ident, value in zip(("+1normal", "+1unknown", "+1junk"), values, strict=True):
        if with_is_filtered:
            db.execute(
                "INSERT INTO chat (chat_identifier, is_filtered) VALUES (?, ?)",
                (ident, value),
            )
        else:
            db.execute("INSERT INTO chat (chat_identifier) VALUES (?)", (ident,))
    db.commit()
    db.close()
    return str(path)


def _chats(conn):
    return [r[0] for r in conn.execute("SELECT chat_identifier FROM chat ORDER BY ROWID")]


def test_junk_chats_and_their_messages_are_hidden_by_default(tmp_path):
    conn = _connect_sqlite_readonly(_make_chat_db(tmp_path / "chat.db"))

    assert _chats(conn) == ["+1normal", "+1unknown"]
    assert _texts(conn) == ["normal text", "unknown sender text"]


def test_unknown_senders_stay_visible(tmp_path):
    conn = _connect_sqlite_readonly(_make_chat_db(tmp_path / "chat.db"))

    assert "unknown sender text" in _texts(conn)


def test_opt_in_shows_junk(tmp_path, monkeypatch):
    monkeypatch.setenv(policy.INCLUDE_JUNK_ENV, "1")
    conn = _connect_sqlite_readonly(_make_chat_db(tmp_path / "chat.db"))

    assert _chats(conn) == ["+1normal", "+1unknown", "+1junk"]
    assert "junk text" in _texts(conn)


def test_null_is_filtered_is_not_treated_as_junk(tmp_path):
    conn = _connect_sqlite_readonly(_make_chat_db(tmp_path / "chat.db", null_filter=True))

    assert len(_chats(conn)) == 3
    assert len(_texts(conn)) == 3


def test_database_without_is_filtered_column_is_untouched(tmp_path):
    conn = _connect_sqlite_readonly(
        _make_chat_db(tmp_path / "chat.db", with_is_filtered=False),
    )

    assert len(_chats(conn)) == 3
    assert len(_texts(conn)) == 3


def test_deleted_and_junk_filters_combine(tmp_path):
    path = _make_chat_db(tmp_path / "chat.db")
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE chat_recoverable_message_join (
            chat_id INTEGER, message_id INTEGER, delete_date INTEGER
        );
        INSERT INTO chat_recoverable_message_join VALUES (1, 1, 5);
        """,
    )
    db.commit()
    db.close()

    conn = _connect_sqlite_readonly(path)

    assert _texts(conn) == ["unknown sender text"]


def test_null_message_ids_in_join_tables_do_not_hide_everything(tmp_path):
    path = _make_chat_db(tmp_path / "chat.db")
    db = sqlite3.connect(path)
    db.execute("INSERT INTO chat_message_join VALUES (3, NULL)")
    db.commit()
    db.close()

    conn = _connect_sqlite_readonly(path)

    assert _texts(conn) == ["normal text", "unknown sender text"]
