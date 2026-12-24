"""SQLite connection, transactions, migrations, recovery, and FastAPI dependency (§4)."""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from fastapi import Request

from app.domain.models import InitReport, format_timestamp, utcnow

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA secure_delete=ON")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    else:
        try:
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise


def _chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _create_empty_secure(db_path: Path) -> None:
    fd = os.open(str(db_path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.close(fd)
    _chmod(db_path, 0o600)


def _quarantine(db_path: Path, data_dir: Path) -> Path:
    qroot = data_dir / "quarantine"
    qroot.mkdir(parents=True, exist_ok=True, mode=0o700)
    _chmod(qroot, 0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    qdir = qroot / stamp
    suffix = 1
    while qdir.exists():
        suffix += 1
        qdir = qroot / f"{stamp}-{suffix}"
    qdir.mkdir(parents=False, exist_ok=False, mode=0o700)
    _chmod(qdir, 0o700)
    for suffix_name in ("", "-wal", "-shm"):
        src = Path(str(db_path) + suffix_name)
        if src.exists():
            shutil.move(str(src), str(qdir / src.name))
    return qdir


def _check_integrity(db_path: Path) -> bool:
    """Run integrity_check on a private copy so originals/sidecars are preserved."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="polydae-integrity-"))
    conn: sqlite3.Connection | None = None
    try:
        copy_db = tmp_dir / db_path.name
        shutil.copy2(db_path, copy_db)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(db_path) + suffix)
            if sidecar.exists():
                shutil.copy2(sidecar, tmp_dir / sidecar.name)
        conn = sqlite3.connect(str(copy_db), isolation_level=None, timeout=5.0)
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        return len(rows) == 1 and str(rows[0][0]).lower() == "ok"
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _apply_migrations(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {
        int(row[0]) for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for path in sorted(MIGRATIONS_DIR.glob("*.sql"), key=lambda p: p.name):
        match = re.match(r"^(\d+)_", path.name)
        if not match:
            continue
        version = int(match.group(1))
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        applied_at = format_timestamp(utcnow())
        script = (
            "BEGIN IMMEDIATE;\n"
            f"{sql}\n"
            "INSERT INTO schema_migrations(version, applied_at) VALUES("
            f"{version}, '{applied_at}');\n"
            "COMMIT;\n"
        )
        try:
            conn.executescript(script)
        except BaseException:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise


def init_db(db_path: Path) -> InitReport:
    db_path = Path(db_path)
    data_dir = db_path.parent
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _chmod(data_dir, 0o700)

    recovered = False
    quarantine_dir: str | None = None

    if db_path.exists():
        if not _check_integrity(db_path):
            qdir = _quarantine(db_path, data_dir)
            recovered = True
            quarantine_dir = str(qdir)
    else:
        _create_empty_secure(db_path)

    if not db_path.exists():
        _create_empty_secure(db_path)

    conn = connect(db_path)
    try:
        _apply_migrations(conn)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()

    _chmod(db_path, 0o600)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            _chmod(sidecar, 0o600)

    return InitReport(
        db_path=str(db_path),
        recovered=recovered,
        quarantine_dir=quarantine_dir,
    )


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    settings = request.app.state.settings
    conn = connect(Path(settings.db_path))
    try:
        yield conn
    finally:
        conn.close()
