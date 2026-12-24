from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.db.connection import connect, get_db, init_db, transaction


def test_connect_pragmas_and_transaction_rollback(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "polydae.sqlite3"
    init_db(db_path)
    conn = connect(db_path)
    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.isolation_level is None
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1

        conn.execute("CREATE TABLE IF NOT EXISTS _tx_test (x INTEGER)")
        conn.execute("DELETE FROM _tx_test")
        with pytest.raises(RuntimeError):
            with transaction(conn):
                conn.execute("INSERT INTO _tx_test(x) VALUES (1)")
                raise RuntimeError("rollback")
        assert conn.execute("SELECT COUNT(*) FROM _tx_test").fetchone()[0] == 0

        with transaction(conn):
            conn.execute("INSERT INTO _tx_test(x) VALUES (2)")
        assert conn.execute("SELECT COUNT(*) FROM _tx_test").fetchone()[0] == 1
    finally:
        conn.close()


def test_init_db_permissions_idempotent_and_corrupt_quarantine(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "polydae.sqlite3"
    first = init_db(db_path)
    assert first.recovered is False
    assert first.quarantine_dir is None
    assert (db_path.stat().st_mode & 0o777) == 0o600
    assert (db_path.parent.stat().st_mode & 0o777) == 0o700

    conn = connect(db_path)
    try:
        versions = [
            int(row[0])
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        ]
        assert versions == [1]
    finally:
        conn.close()

    second = init_db(db_path)
    assert second.recovered is False

    db_path.write_bytes(b"not a sqlite database at all")
    third = init_db(db_path)
    assert third.recovered is True
    assert third.quarantine_dir is not None
    qdir = Path(third.quarantine_dir)
    assert qdir.is_dir()
    assert any(qdir.iterdir())

    conn = connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
    finally:
        conn.close()


def test_get_db_dependency_closes_connection(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "polydae.sqlite3"
    init_db(db_path)
    settings = Settings(
        data_dir=tmp_path / "data",
        db_path=db_path,
        allowed_hosts=["127.0.0.1:8000"],
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))
    gen = get_db(request)
    conn = next(gen)
    assert conn.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(StopIteration):
        next(gen)
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
