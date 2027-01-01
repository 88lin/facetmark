"""Match evidence for the visible page, anchored to exact source offsets.

Never return note text or index blobs. ``start``/``end`` are character offsets
inside the field named by ``source`` (``content.body_text`` when ``body``), so a
reader can jump to the exact occurrence shown on the card rather than its first
occurrence somewhere else.
"""
from __future__ import annotations

import json
import re
import sqlite3

from .search.querylang import ParsedQuery
from .text import has_cjk, segment_query

_BEFORE = 28
_AFTER = 110
_MAX_CLUES = 8


def _ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _field_values(parsed: ParsedQuery, field: str) -> list[str]:
    values: list[str] = []
    for f in parsed.filters:
        if f.field != field or f.negate:
            continue
        for piece in f.value.split("|"):
            clean = piece.replace("*", "").strip().strip('"').strip()
            if clean:
                values.append(clean)
    return values


def _clues(parsed: ParsedQuery) -> list[str]:
    words = [t.plain.strip() for t in parsed.terms if not t.negated and t.plain.strip()]
    phrases = [t.plain.strip() for t in parsed.terms if not t.negated and t.is_phrase and t.plain.strip()]
    text_filters = _field_values(parsed, "text")
    title_filters = _field_values(parsed, "title")
    fragments = [s for s in segment_query(" ".join(words)).split() if s]

    ordered: list[str] = []
    full = parsed.plain_text.strip()
    if full:
        ordered.append(full)
    ordered.extend(phrases)
    ordered.extend(text_filters)
    ordered.extend(sorted(words, key=len, reverse=True))
    ordered.extend(sorted(fragments, key=len, reverse=True))
    ordered.extend(title_filters)

    out: list[str] = []
    seen: set[str] = set()
    for term in ordered:
        key = term.lower()
        valid_len = len(term) >= 2 or (len(term) == 1 and has_cjk(term))
        if not valid_len or len(term) > 96 or not any(c.isalnum() for c in term):
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(term)
        if len(out) >= _MAX_CLUES:
            break
    return out


def _window(text: str, pos: int, end: int) -> tuple[int, int]:
    start = max(0, pos - _BEFORE)
    if start > 0 and _ascii_alnum(text[start]) and _ascii_alnum(text[start - 1]):
        probe = start
        while probe < pos and _ascii_alnum(text[probe]) and probe - start < 24:
            probe += 1
        start = probe
        while start < pos and text[start].isspace():
            start += 1
    stop = min(len(text), end + _AFTER)
    if stop < len(text) and _ascii_alnum(text[stop - 1]) and _ascii_alnum(text[stop]):
        probe = stop
        steps = 0
        while probe > end and _ascii_alnum(text[probe - 1]) and _ascii_alnum(text[probe]) and steps < 24:
            probe -= 1
            steps += 1
        if steps:
            stop = probe
    return start, stop


def add_match_context(conn: sqlite3.Connection, items: list[dict], parsed: ParsedQuery) -> None:
    if not items:
        return
    clues = _clues(parsed)
    if not clues:
        return
    patterns = [(clue, re.compile(re.escape(clue), re.IGNORECASE)) for clue in clues]
    by_id = {item["bookmark_id"]: item for item in items}
    bodies = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT b.id, c.body_text FROM bookmark b LEFT JOIN content c ON c.bookmark_id=b.id "
            "WHERE b.id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(by_id)),),
        )
    }
    for bid, item in by_id.items():
        fields = [
            ("body", bodies.get(bid)),
            ("summary", item.get("summary")),
            ("title", item.get("title")),
            ("ai_title", item.get("ai_title")),
        ]
        visible = [(name, text) for name, text in fields if text]
        found = False
        for _clue, pattern in patterns:
            for name, text in visible:
                m = pattern.search(text)
                if m is None:
                    continue
                pos, end = m.span()
                start, stop = _window(text, pos, end)
                slice_text = text[start:stop]
                terms: list[str] = []
                for cand, _ in sorted(patterns, key=lambda cp: len(cp[0]), reverse=True):
                    if any(cand.lower() in kept.lower() for kept in terms):
                        continue
                    if re.search(re.escape(cand), slice_text, re.IGNORECASE):
                        terms.append(cand)
                item["match"] = {
                    "source": name,
                    "text": text[pos:end],
                    "before": ("…" if start > 0 else "") + text[start:pos],
                    "after": text[end:stop] + ("…" if stop < len(text) else ""),
                    "terms": terms,
                    "start": pos,
                    "end": end,
                }
                found = True
                break
            if found:
                break
