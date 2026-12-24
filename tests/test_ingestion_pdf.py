from __future__ import annotations

import io
import socket
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.actions import JavaScript

from app.config import Settings
from app.db.connection import connect, init_db, transaction
from app.db.repository import Repository
from app.domain.models import DocumentUploadMeta, ExtractedPage, sha256_hex
from app.ingestion import (
    CitationMismatchError,
    DocumentUploadRejected,
    chunk_pages,
    ingest_extracted,
    inspect_and_extract,
    search_chunks,
    verify_policy_ref,
)
import app.ingestion.pdf as pdf_module
from app.rules.loader import load_rule_envelopes

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_TIME = datetime(2026, 12, 23, 0, 0, 0, tzinfo=timezone.utc)


def make_pdf(pages: int = 1, *, js: bool = False, attach: bool = False, enc: bool = False) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if js:
        writer.add_open_action(JavaScript("app.alert('x')"))
    if attach:
        writer.add_attachment("a.txt", b"hello")
    if enc:
        writer.encrypt("pw")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_text_and_pdf_mime_size_and_content_validation(monkeypatch) -> None:
    pages = inspect_and_extract(
        b"line1\r\nline2\rpage2\fthird",
        filename="notes.txt",
        content_type="text/plain; charset=utf-8",
    )
    assert [p.page for p in pages] == [1, 2]
    assert pages[0].text == "line1\nline2\npage2"
    assert pages[1].text == "third"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"a\x00b", filename="x.txt", content_type="text/plain")
    assert exc.value.status == 415 and exc.value.code == "unsupported_media_type"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"\xff\xfe", filename="x.txt", content_type="text/plain")
    assert exc.value.status == 415

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"hello", filename="x.bin", content_type="application/octet-stream")
    assert exc.value.status == 415

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"not a pdf", filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 415 and exc.value.code == "unsupported_media_type"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"not a pdf at all", filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 415

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"%PDF-1.7\ngarbage", filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 422 and exc.value.code == "invalid_pdf"
    assert exc.value.detail == "malformed"

    monkeypatch.setattr(pdf_module, "MAX_UPLOAD_BYTES", 4)
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"hello", filename="x.txt", content_type="text/plain")
    assert exc.value.status == 413 and exc.value.code == "upload_too_large"


def test_pdf_plain_encrypted_js_launch_embedded_and_caps(monkeypatch) -> None:
    plain = make_pdf(2)
    pages = inspect_and_extract(plain, filename="x.pdf", content_type="application/pdf")
    assert [p.page for p in pages] == [1, 2]

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            make_pdf(enc=True), filename="x.pdf", content_type="application/pdf"
        )
    assert exc.value.status == 422 and exc.value.detail == "encrypted_pdf"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            make_pdf(js=True), filename="x.pdf", content_type="application/pdf"
        )
    assert exc.value.status == 422 and exc.value.detail == "active_content"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            plain + b"\n% /Launch action\n",
            filename="x.pdf",
            content_type="application/pdf",
        )
    assert exc.value.status == 422 and exc.value.detail == "active_content"

    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            make_pdf(attach=True), filename="x.pdf", content_type="application/pdf"
        )
    assert exc.value.status == 422 and exc.value.detail == "embedded_files"

    monkeypatch.setattr(pdf_module, "MAX_PAGES", 1)
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(plain, filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 422 and exc.value.detail == "page_limit"
    monkeypatch.setattr(pdf_module, "MAX_PAGES", 200)

    monkeypatch.setattr(pdf_module, "MAX_TEXT_CHARS", 3)
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(b"abcdef", filename="x.txt", content_type="text/plain")
    assert exc.value.status == 422 and exc.value.detail == "text_limit"
    monkeypatch.setattr(pdf_module, "MAX_TEXT_CHARS", 1_000_000)

    ticks = iter([0.0, 100.0, 200.0])
    monkeypatch.setattr(pdf_module.time, "monotonic", lambda: next(ticks, 999.0))
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(make_pdf(), filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 422 and exc.value.detail == "parse_timeout"


def test_chunker_offsets_hash_and_token_bounds() -> None:
    words = [f"w{i}" for i in range(1500)]
    text = " ".join(words)
    chunks = chunk_pages([ExtractedPage(page=1, text=text)])
    assert len(chunks) >= 3
    total = 0
    for chunk in chunks:
        assert chunk.page == 1
        assert 300 <= chunk.token_count <= 700
        assert chunk.text == text[chunk.start_char:chunk.end_char]
        assert chunk.text_hash == sha256_hex(chunk.text)
        assert chunk.token_count == len(chunk.text.split())
        total += chunk.token_count
    assert total == 1500

    short = chunk_pages([ExtractedPage(page=1, text="one two three")])
    assert len(short) == 1
    assert short[0].token_count == 3
    assert short[0].start_char == 0 and short[0].end_char == len("one two three")

    multi = chunk_pages(
        [
            ExtractedPage(page=1, text="alpha beta"),
            ExtractedPage(page=2, text="gamma delta"),
        ]
    )
    assert [c.page for c in multi] == [1, 2]
    assert all(c.start_char >= 0 for c in multi)

    empty = chunk_pages([ExtractedPage(page=1, text="   ")])
    assert empty == []


def test_verify_policy_ref_verbatim_and_ttl() -> None:
    envelope = load_rule_envelopes(REPO_ROOT / "rules")["R01"]
    ref = envelope.policy_refs[0]
    raw = (REPO_ROOT / "sources" / "demo" / "pmegp.txt").read_bytes()
    page_text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    pages = [page_text]
    as_of = date(2026, 12, 23)
    citation = verify_policy_ref(
        ref,
        doc_id=ref.doc_id,
        doc_version=ref.doc_version,
        pages=pages,
        verified_at=as_of,
        as_of=as_of,
        rule_id=envelope.id,
        rule_version=envelope.version,
    )
    assert citation.rule_id == "R01"
    assert citation.paragraph == ref.paragraph
    assert citation.verified_at == as_of

    bad = ref.model_copy(update={"paragraph": "different text"})
    with pytest.raises(CitationMismatchError):
        verify_policy_ref(
            bad,
            doc_id=ref.doc_id,
            doc_version=ref.doc_version,
            pages=pages,
            verified_at=as_of,
            as_of=as_of,
        )
    with pytest.raises(CitationMismatchError):
        verify_policy_ref(
            ref,
            doc_id=ref.doc_id,
            doc_version=ref.doc_version,
            pages=pages,
            verified_at=date(2026, 9, 23),
            as_of=as_of,
            ttl_days=90,
        )
    with pytest.raises(CitationMismatchError):
        verify_policy_ref(
            ref,
            doc_id="other-doc",
            doc_version=ref.doc_version,
            pages=pages,
            verified_at=as_of,
            as_of=as_of,
        )


def test_pipeline_fts_search_and_stored_bytes_not_served(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "data" / "polydae.sqlite3"
    init_db(db_path)
    conn = connect(db_path)
    try:
        repo = Repository(conn)
        stored = tmp_path / "stored.txt"
        raw = b"alpha beta gamma project cost employment\npolicy paragraph"
        stored.write_bytes(raw)
        meta = DocumentUploadMeta(
            title="Test policy",
            source_url="https://example.invalid/policy",
            license="synthetic",
            as_of=date(2026, 12, 23),
        )
        with transaction(conn):
            doc = ingest_extracted(
                repo,
                conn,
                doc_id="doc_aaaaaaaaaaaa",
                meta=meta,
                pages=[ExtractedPage(page=1, text=raw.decode())],
                stored_path=str(stored),
                now=BASE_TIME,
                verified_at=date(2026, 12, 23),
            )
        assert doc.current.sha256 == sha256_hex(raw)
        assert doc.current.doc_version == "sha256:" + sha256_hex(raw)
        assert repo.get_pages("doc_aaaaaaaaaaaa", doc.current.doc_version) == [
            raw.decode()
        ]

        hits = search_chunks(conn, "project employment", k=5)
        assert len(hits) == 1
        assert hits[0].rank == 1
        assert hits[0].chunk_id.startswith("chk_")
        assert search_chunks(conn, "zzzznomatch") == []
        assert search_chunks(conn, "   ") == []
        with pytest.raises(ValueError):
            search_chunks(conn, "project", k=0)
        with pytest.raises(ValueError):
            search_chunks(conn, "project", k=6)
    finally:
        conn.close()

    # start_document_ingest never fetches source_url and stores bytes with 0600.
    from app.services.policy import PolicyService

    settings = Settings(
        data_dir=tmp_path / "data",
        db_path=db_path,
        rules_dir=REPO_ROOT / "rules",
        schemes_dir=REPO_ROOT / "schemes",
        templates_dir=REPO_ROOT / "web" / "templates",
        static_dir=REPO_ROOT / "web" / "static",
        allowed_hosts=["127.0.0.1:8000"],
    )

    def _no_network(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", _no_network)
    conn = connect(db_path)
    try:
        service = PolicyService(conn, settings=settings)
        meta = DocumentUploadMeta(
            title="Uploaded policy",
            source_url="https://example.invalid/never-fetched.pdf",
            license="synthetic",
            as_of=date(2026, 12, 23),
        )
        ref = service.start_document_ingest(
            filename="upload.txt",
            content_type="text/plain",
            data=b"alpha beta gamma",
            meta=meta,
        )
        job = service.get_job(ref.job_id)
        assert job.status == "succeeded"
        doc = service.get_document(job.result_ref)
        stored_file = Path(doc.current.stored_path)
        assert stored_file.is_file()
        assert (stored_file.stat().st_mode & 0o777) == 0o600
        assert stored_file.parent == (tmp_path / "data" / "documents").resolve() or stored_file.parent == tmp_path / "data" / "documents"
        assert stored_file.read_bytes() == b"alpha beta gamma"
    finally:
        conn.close()
