#!/usr/bin/env python3
"""Seed deterministic synthetic demo data (contract §8)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.audit.chain import append_event, verify_chain  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.db.connection import connect, init_db, transaction  # noqa: E402
from app.db.repository import Repository  # noqa: E402
from app.domain.models import (  # noqa: E402
    ApplicantNote,
    DocumentUploadMeta,
    Fact,
    FactStatus,
    OverrideAction,
    OverrideCreate,
    Profile,
    Provenance,
    QueueStatus,
    SchemeId,
    canonical_json,
    sha256_hex,
)
from app.ingestion import ingest_extracted, inspect_and_extract  # noqa: E402
from app.rules.loader import (  # noqa: E402
    load_rule_envelopes,
    load_schemes,
    verify_rule_set,
)
from app.services.policy import PolicyService  # noqa: E402

BASE_TIME = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
DECISION_TIME = BASE_TIME + timedelta(minutes=30)


def _chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _reset_data_dir(settings: Settings) -> tuple[Path, Path]:
    data_dir = Path(settings.data_dir).resolve()
    db_path = Path(settings.db_path).resolve()
    if not db_path.is_relative_to(data_dir):
        raise ValueError("db_path_outside_data_dir")
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _chmod(data_dir, 0o700)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()
    documents_dir = data_dir / "documents"
    if documents_dir.exists():
        shutil.rmtree(documents_dir)
    documents_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
    _chmod(documents_dir, 0o700)
    return data_dir, db_path


def _seed_documents(conn, repo: Repository, settings: Settings, documents_dir: Path) -> list[dict[str, str]]:
    manifest_path = _REPO_ROOT / "sources" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    out: list[dict[str, str]] = []
    for entry in manifest["sources"]:
        raw = (_REPO_ROOT / entry["demo_excerpt"]).read_bytes()
        if sha256_hex(raw) != entry["demo_sha256"]:
            raise ValueError("demo_sha256_mismatch")
        doc_id = str(entry["source_id"])
        pages = inspect_and_extract(
            raw,
            filename=Path(str(entry["demo_excerpt"])).name,
            content_type="text/plain",
        )
        stored_path = documents_dir / f"{doc_id}.bin"
        fd = os.open(str(stored_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        _chmod(stored_path, 0o600)
        as_of = date.fromisoformat(str(entry["as_of"]))
        now_doc = datetime.combine(as_of, time(0, 0, 0), tzinfo=timezone.utc)
        meta = DocumentUploadMeta(
            title=str(entry["title"]),
            source_url=str(entry["source_url"]),
            license=str(entry["license"]),
            as_of=as_of,
        )
        with transaction(conn):
            doc = ingest_extracted(
                repo,
                conn,
                doc_id=doc_id,
                meta=meta,
                pages=pages,
                stored_path=str(stored_path),
                now=now_doc,
                verified_at=as_of,
                mime="text/plain",
                manifest_id=doc_id,
            )
            append_event(
                conn,
                type="document.ingested",
                actor="system",
                entity_refs={"doc_id": doc_id},
                payload={
                    "doc_id": doc_id,
                    "doc_version": doc.current.doc_version,
                    "sha256": doc.current.sha256,
                },
                ts=now_doc,
            )
            out.append(
                {
                    "doc_id": doc_id,
                    "doc_version": doc.current.doc_version,
                    "sha256": doc.current.sha256,
                }
            )
    return out


def _insert_profile(
    conn,
    repo: Repository,
    *,
    profile_id: str,
    label: str,
    scheme: SchemeId,
    state: str,
    now_dt: datetime,
) -> Profile:
    profile = Profile(
        profile_id=profile_id,
        synthetic_label=label,
        scheme=scheme,
        state=state,
        as_of=now_dt.date(),
        version=1,
        created_at=now_dt,
        updated_at=now_dt,
        deleted_at=None,
    )
    with transaction(conn):
        repo.insert_profile(profile)
        repo.upsert_queue_item(profile_id, QueueStatus.open, None, now_dt)
        append_event(
            conn,
            type="profile.created",
            actor="system",
            entity_refs={"profile_id": profile_id},
            payload={"profile_id": profile_id, "scheme": str(scheme.value)},
            ts=now_dt,
        )
    return profile


def _insert_note(repo: Repository, profile_id: str, text: str, now_dt: datetime) -> None:
    note = ApplicantNote(
        profile_id=profile_id,
        text=text,
        note_hash=sha256_hex(text),
        created_at=now_dt,
        retention_expires_at=now_dt + timedelta(days=30),
    )
    repo.upsert_note(note)


def _insert_fact(
    conn,
    repo: Repository,
    *,
    fact_id: str,
    profile_id: str,
    field_path: str,
    value,
    provenance: Provenance,
    status: FactStatus,
    now_dt: datetime,
) -> Fact:
    fact = Fact(
        fact_id=fact_id,
        profile_id=profile_id,
        field_path=field_path,
        value=value,
        provenance=provenance,
        method="seed",
        model_version=None,
        status=status,
        version=1,
        supersedes_id=None,
        created_at=now_dt,
        updated_at=now_dt,
        reject_reason=None,
    )
    with transaction(conn):
        repo.insert_fact(fact)
        append_event(
            conn,
            type="fact.created",
            actor="system",
            entity_refs={"fact_id": fact_id, "profile_id": profile_id},
            payload={
                "field_path": field_path,
                "fact_id": fact_id,
                "provenance": str(provenance.value),
            },
            ts=now_dt,
        )
    return fact


def run_seed(settings: Settings) -> dict[str, object]:
    data_dir, db_path = _reset_data_dir(settings)
    documents_dir = data_dir / "documents"
    report = init_db(db_path)
    envelopes = load_rule_envelopes(settings.rules_dir)
    schemes = load_schemes(settings.schemes_dir)
    verify_rule_set(envelopes, schemes)

    conn = connect(db_path)
    try:
        repo = Repository(conn)
        documents = _seed_documents(conn, repo, settings, documents_dir)

        fact_counter = 0

        def next_fact_id() -> str:
            nonlocal fact_counter
            fact_counter += 1
            return f"fact_{fact_counter:012x}"

        case1_time = BASE_TIME
        p1 = _insert_profile(
            conn,
            repo,
            profile_id="prof_000000000001",
            label="SYN-CASE-01",
            scheme=SchemeId.PMEGP,
            state="UP",
            now_dt=case1_time,
        )
        _insert_note(
            repo,
            p1.profile_id,
            "Synthetic case SYN-CASE-01: age 24, new manufacturing unit with "
            "project cost INR 800000 in Uttar Pradesh; Udyam registered and no "
            "prior family PMEGP assistance.",
            case1_time,
        )
        case1_accepted = [
            ("age", 24),
            ("sector", "manufacturing"),
            ("project_type", "new"),
            ("project_cost_inr", 800000),
            ("family_availed_pmegp", False),
            ("udyam_registered", True),
            ("activity_on_negative_list", False),
            ("pmegp_judgement_clear", True),
            ("defaulted_to_bank", False),
        ]
        for field_path, value in case1_accepted:
            _insert_fact(
                conn,
                repo,
                fact_id=next_fact_id(),
                profile_id=p1.profile_id,
                field_path=field_path,
                value=value,
                provenance=Provenance.manual,
                status=FactStatus.accepted,
                now_dt=case1_time,
            )
        for field_path, value in (
            ("education_level", "class_10"),
            ("applicant_category", "woman"),
        ):
            _insert_fact(
                conn,
                repo,
                fact_id=next_fact_id(),
                profile_id=p1.profile_id,
                field_path=field_path,
                value=value,
                provenance=Provenance.llm,
                status=FactStatus.proposed,
                now_dt=case1_time,
            )

        case2_time = BASE_TIME + timedelta(minutes=5)
        p2 = _insert_profile(
            conn,
            repo,
            profile_id="prof_000000000002",
            label="SYN-CASE-02",
            scheme=SchemeId.SUI,
            state="MH",
            now_dt=case2_time,
        )
        _insert_note(
            repo,
            p2.profile_id,
            "Synthetic case SYN-CASE-02: age 30, first-time woman entrepreneur "
            "from SC/ST category applying under Stand-Up India in Maharashtra "
            "for a loan of INR 2000000 with 15% own contribution.",
            case2_time,
        )
        case2_accepted = [
            ("age", 30),
            ("first_time_venture", True),
            ("entity_type", "individual"),
            ("applicant_category", "sc_st"),
            ("defaulted_to_bank", False),
            ("loan_amount_inr", 2000000),
            ("own_contribution_pct", "15"),
        ]
        for field_path, value in case2_accepted:
            _insert_fact(
                conn,
                repo,
                fact_id=next_fact_id(),
                profile_id=p2.profile_id,
                field_path=field_path,
                value=value,
                provenance=Provenance.manual,
                status=FactStatus.accepted,
                now_dt=case2_time,
            )
        for field_path, value in (
            ("education_level", "class_12"),
            ("qualifying_promoter_control_pct", "60"),
        ):
            _insert_fact(
                conn,
                repo,
                fact_id=next_fact_id(),
                profile_id=p2.profile_id,
                field_path=field_path,
                value=value,
                provenance=Provenance.llm,
                status=FactStatus.proposed,
                now_dt=case2_time,
            )
        with transaction(conn):
            repo.upsert_queue_item(
                p2.profile_id, QueueStatus.in_review, None, case2_time
            )

        case3_time = BASE_TIME + timedelta(minutes=10)
        p3 = _insert_profile(
            conn,
            repo,
            profile_id="prof_000000000003",
            label="SYN-CASE-03",
            scheme=SchemeId.PMEGP,
            state="KA",
            now_dt=case3_time,
        )
        _insert_note(
            repo,
            p3.profile_id,
            "Synthetic case SYN-CASE-03: age 28, new service unit with project "
            "cost INR 1500000 in Karnataka, Class 12 education, general "
            "category, Udyam registered and no prior family PMEGP assistance.",
            case3_time,
        )
        case3_accepted = [
            ("age", 28),
            ("sector", "service"),
            ("project_type", "new"),
            ("project_cost_inr", 1500000),
            ("education_level", "class_12"),
            ("applicant_category", "general"),
            ("family_availed_pmegp", False),
            ("udyam_registered", True),
            ("activity_on_negative_list", False),
            ("pmegp_judgement_clear", True),
            ("defaulted_to_bank", False),
        ]
        for field_path, value in case3_accepted:
            _insert_fact(
                conn,
                repo,
                fact_id=next_fact_id(),
                profile_id=p3.profile_id,
                field_path=field_path,
                value=value,
                provenance=Provenance.manual,
                status=FactStatus.accepted,
                now_dt=case3_time,
            )
        _insert_fact(
            conn,
            repo,
            fact_id=next_fact_id(),
            profile_id=p3.profile_id,
            field_path="loan_amount_inr",
            value=1500000,
            provenance=Provenance.llm,
            status=FactStatus.proposed,
            now_dt=case3_time,
        )

        service = PolicyService(
            conn,
            settings=settings,
            now=lambda: DECISION_TIME,
            actor="system",
        )
        decision = service.create_decision(
            p3.profile_id,
            idempotency_key="seed-case-03-decision",
            req=None,
        )
        service.create_override(
            decision.decision_id,
            idempotency_key="seed-case-03-confirm",
            req=OverrideCreate(
                action=OverrideAction.confirm,
                reason="Synthetic seed confirmation of case 3 decision.",
                outcome=None,
            ),
        )
        chain = verify_chain(conn)
        if not chain.ok:
            raise RuntimeError(f"audit_chain_invalid:{chain.reason}")

        queue_items, _total = repo.list_queue_items("all", 0, 100)
        summary = {
            "db_path": str(settings.db_path),
            "data_dir": str(settings.data_dir),
            "recovered": report.recovered,
            "documents": documents,
            "profiles": [
                {
                    "label": "SYN-CASE-01",
                    "profile_id": p1.profile_id,
                    "scheme": str(p1.scheme.value),
                },
                {
                    "label": "SYN-CASE-02",
                    "profile_id": p2.profile_id,
                    "scheme": str(p2.scheme.value),
                },
                {
                    "label": "SYN-CASE-03",
                    "profile_id": p3.profile_id,
                    "scheme": str(p3.scheme.value),
                },
            ],
            "decisions": [
                {
                    "profile_id": decision.profile_id,
                    "decision_id": decision.decision_id,
                    "outcome": str(decision.outcome.value),
                }
            ],
            "queue": [
                {
                    "profile_id": item.profile_id,
                    "synthetic_label": item.synthetic_label,
                    "status": str(item.status.value),
                    "decision_id": item.decision_id,
                }
                for item in queue_items
            ],
            "audit_checked": chain.checked,
            "audit_ok": chain.ok,
        }
        return summary
    finally:
        conn.close()


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
) -> int:
    try:
        resolved = settings or Settings()
        summary = run_seed(resolved)
    except Exception as exc:
        print(f"seed: FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
