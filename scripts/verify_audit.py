#!/usr/bin/env python3
"""Verify the local audit hash chain (contract §5, §8)."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.audit.chain import verify_chain  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db.connection import connect  # noqa: E402
from app.domain.models import AUDIT_LIMITATION  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    settings = Settings()
    db_path = Path(args[0]) if args else Path(settings.db_path)
    if not db_path.is_file():
        report = {
            "ok": False,
            "checked": 0,
            "first_bad_seq": None,
            "reason": "db_missing",
            "audit_limitation": AUDIT_LIMITATION,
        }
        print(json.dumps(report, sort_keys=True))
        return 1
    conn = connect(db_path)
    try:
        status = verify_chain(conn)
        report = {
            "ok": status.ok,
            "checked": status.checked,
            "first_bad_seq": status.first_bad_seq,
            "reason": status.reason,
            "audit_limitation": AUDIT_LIMITATION,
        }
    finally:
        conn.close()
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
