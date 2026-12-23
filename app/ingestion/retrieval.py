"""SQLite FTS5 chunk retrieval (contract §5)."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class ChunkHit:
    chunk_id: str
    doc_id: str
    doc_version: str
    page: int
    text: str
    token_count: int
    rank: int


def _fts_query(query: str) -> str:
    tokens = _TOKEN_RE.findall(query or "")
    return " OR ".join(f'"{token}"' for token in tokens[:32])


def search_chunks(
    conn: sqlite3.Connection, query: str, *, k: int = 5
) -> list[ChunkHit]:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1 or k > 5:
        raise ValueError("invalid_k")
    fts_query = _fts_query(query)
    if not fts_query:
        return []
    try:
        rows = conn.execute(
            "SELECT c.chunk_id, c.doc_id, c.doc_version, c.page, c.text, c.token_count "
            "FROM chunks_fts f JOIN chunks c ON c.chunk_id = f.chunk_id "
            "WHERE chunks_fts MATCH ? "
            "ORDER BY bm25(chunks_fts) ASC, c.chunk_id ASC LIMIT ?",
            (fts_query, k),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    hits: list[ChunkHit] = []
    for index, row in enumerate(rows, start=1):
        hits.append(
            ChunkHit(
                chunk_id=str(row["chunk_id"]),
                doc_id=str(row["doc_id"]),
                doc_version=str(row["doc_version"]),
                page=int(row["page"]),
                text=str(row["text"]),
                token_count=int(row["token_count"]),
                rank=index,
            )
        )
    return hits


__all__ = ["ChunkHit", "search_chunks"]
