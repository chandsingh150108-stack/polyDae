"""Deterministic per-page text chunking (contract §5)."""

from __future__ import annotations

import math
import re
from typing import Sequence

from app.domain.models import ExtractedPage, TextChunk, estimate_tokens, sha256_hex

_TOKEN_RE = re.compile(r"\S+")


def chunk_pages(
    pages: Sequence[ExtractedPage],
    *,
    min_tokens: int = 300,
    max_tokens: int = 700,
) -> list[TextChunk]:
    if min_tokens < 0 or max_tokens <= 0 or min_tokens > max_tokens:
        raise ValueError("invalid_token_bounds")
    chunks: list[TextChunk] = []
    for page in pages:
        text = page.text.replace("\r\n", "\n").replace("\r", "\n")
        spans = [(m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]
        total = len(spans)
        if total == 0:
            continue
        if total <= max_tokens:
            sizes = [total]
        else:
            count = math.ceil(total / max_tokens)
            base, remainder = divmod(total, count)
            sizes = [base + (1 if i < remainder else 0) for i in range(count)]
        cursor = 0
        for size in sizes:
            start_idx = cursor
            end_idx = cursor + size - 1
            start_char = spans[start_idx][0]
            end_char = spans[end_idx][1]
            chunk_text = text[start_char:end_char]
            chunks.append(
                TextChunk(
                    page=page.page,
                    section=None,
                    start_char=start_char,
                    end_char=end_char,
                    token_count=len(chunk_text.split()),
                    text=chunk_text,
                    text_hash=sha256_hex(chunk_text),
                )
            )
            cursor += size
    return chunks


__all__ = ["chunk_pages"]
