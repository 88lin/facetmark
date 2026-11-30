"""The read model, shared by all three entry points.

There are three ways into facetmark -- the HTTP API the extension talks to, the
MCP server an agent talks to, and the CLI a person talks to -- and they must
agree on what a bookmark *is*. Putting the shaping here rather than in each
entry point is the only way to guarantee that; the alternative is three slowly
diverging dictionaries.

Two contracts are enforced in this module and nowhere else:

* ``summary`` is truncated to 200 characters and ``snippet`` to 300. An agent
  pulling 20 results should not receive 20 full page bodies, and a popup
  rendering them should not have to decide where to cut.
* A bookmark is never hidden or deleted because of its health verdict. The
  record carries ``health`` and ``badge`` and lets the caller decide. See the
  UI contract in the design document: even a confirmed-``gone`` link stays in
  the library and stays searchable, it just gains a graveyard flag and an
  archive link.
"""

from __future__ import annotations

import contextlib
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from . import db as dbmod
from . import edges as edgemod
from . import health as healthmod
from . import sessions as sessmod
from .config import Settings, get_settings
from .enrich import (
    embed_content,
    embed_intents,
    enrich_all,
    filter_intents,
    stale_content_count,
)
from .fetch import store as fetchstore
from .importers import import_bookmarks
from .normalize import host_excluded, normalize_url, registrable_domain
from .providers import Provider, get_chat_provider, get_provider
from .search import graph as graphmod
from .search.decay import cold_census
from .search.pipeline import (
    FULL,
    Config,
    SearchResponse,
    default_config,
    quick_search,
    search,
)
from .text import sync_fts

SUMMARY_CHARS = 200
SNIPPET_CHARS = 300

TOKEN_BYTES = 24


# ---------------------------------------------------------------------------
# pairing token
# ---------------------------------------------------------------------------


def pairing_token(settings: Settings | None = None, *, create: bool = True) -> str:
    """Read the extension pairing token, minting one on first use.

    The service binds to 127.0.0.1, but "localhost only" is not an
    authorisation model: any other process on the machine, including a web page
    via a local network request, can reach the same port. The token is written
    to a file the user can read and paste into the extension once.
    """
    st = settings or get_settings()
    path = st.token_path
    if path.exists():
        tok = path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    if not create:
        return ""
    st.ensure_dirs()
    tok = secrets.token_urlsafe(TOKEN_BYTES)
    path.write_text(tok, encoding="utf-8")
    # best effort; Windows ignores POSIX modes
    with contextlib.suppress(OSError):  # pragma: no cover - platform dependent
        path.chmod(0o600)
    return tok


def rotate_token(settings: Settings | None = None) -> str:
    st = settings or get_settings()
    if st.token_path.exists():
        st.token_path.unlink()
    return pairing_token(st)


# ---------------------------------------------------------------------------
# record shaping
# ---------------------------------------------------------------------------


def _jlist(raw: Any) -> list:
    if not raw:
        return []
    try:
        out = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return out if isinstance(out, list) else []


def _clip(text: str | None, n: int) -> str:
    t = (text or "").strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "\u2026"


_BOOKMARK_SQL = """
SELECT b.id, b.url, b.title, b.folder, b.folder_depth, b.domain, b.host,
       b.date_added, b.date_modified, b.source, b.indexable, b.privacy_skipped,
       b.import_artifact, b.open_count, b.last_opened_at, b.tags,
       e.summary, e.topics, e.entities, e.key_points, e.utility, e.content_type,
       e.basis AS enrich_basis,
       e.model AS enrich_model,
       e.basis IN ('body','description') AND e.source_hash IS NOT c.body_hash AS summary_stale,
       e.ai_title, e.language AS summary_language, ef.error AS summary_error,
       c.char_count, c.lang, c.extractor, c.fetch_channel, c.http_status,
       c.fetched_at, c.final_url, c.error AS fetch_error,
       EXISTS(SELECT 1 FROM fetch_queue q WHERE q.bookmark_id=b.id AND q.state IN ('pending','leased')) AS browser_pending,
       substr(COALESCE(c.body_text, ''), 1, 400) AS body_head
FROM bookmark b
LEFT JOIN enrichment e ON e.bookmark_id = b.id
LEFT JOIN content    c ON c.bookmark_id = b.id
LEFT JOIN enrichment_failure ef ON ef.bookmark_id = b.id
WHERE b.id = ?
"""


def bookmark_record(
    conn: sqlite3.Connection,
    bookmark_id: int,
    *,
    settings: Settings | None = None,
    include_body: bool = False,
) -> dict | None:
    """One bookmark, fully joined. ``None`` when the id does not exist."""
    row = conn.execute(_BOOKMARK_SQL, (bookmark_id,)).fetchone()
    if row is None:
        return None
    st = settings or get_settings()

    state = healthmod.state_of(conn, bookmark_id, settings=st)
    managed_externally = row["source"] == "karakeep"
    if not managed_externally and conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='karakeep_doc'"
    ).fetchone():
        managed_externally = conn.execute(
            "SELECT 1 FROM karakeep_doc WHERE bookmark_id=? LIMIT 1", (bookmark_id,)
        ).fetchone() is not None
    sessions = [
        {"session_id": r["session_id"], "started_at": r["started_at"],
         "size": r["size"], "label": r["label"] or ""}
        for r in conn.execute(
            "SELECT bs.session_id, s.started_at, s.size, s.label "
            "FROM bookmark_session bs JOIN session s ON s.id = bs.session_id "
            "WHERE bs.bookmark_id = ? ORDER BY s.started_at",
            (bookmark_id,),
        ).fetchall()
    ]
    intents = [
        r["text"]
        for r in conn.execute(
            "SELECT text FROM intent_query WHERE bookmark_id=? AND kept=1 ORDER BY probe_rank",
            (bookmark_id,),
        ).fetchall()
    ]

    rec: dict[str, Any] = {
        "bookmark_id": row["id"],
        "source": row["source"] or "",
        "managed_externally": managed_externally,
        "url": row["url"],
        "title": row["title"],
        "ai_title": row["ai_title"] or "",
        "folder": row["folder"],
        "folder_depth": row["folder_depth"],
        "domain": row["domain"],
        "date_added": row["date_added"],
        "open_count": row["open_count"],
        "last_opened_at": row["last_opened_at"],
        "tags": _jlist(row["tags"]),
        "summary": _clip(row["summary"], SUMMARY_CHARS),
        "summary_language": row["summary_language"] or "",
        "summary_error": row["summary_error"] or "",
        "summary_stale": bool(row["summary_stale"]),
        "topics": _jlist(row["topics"]),
        "entities": _jlist(row["entities"]),
        "key_points": _jlist(row["key_points"]),
        "utility": row["utility"] or "",
        "content_type": row["content_type"] or "",
        "intent_queries": intents,
        "sessions": sessions,
        "indexed": {
            "chars": row["char_count"] or 0,
            "lang": row["lang"] or "",
            "extractor": row["extractor"] or "",
            "channel": row["fetch_channel"] or "",
            "http_status": row["http_status"],
            "fetched_at": row["fetched_at"],
            "error": row["fetch_error"] or "",
            "browser_pending": bool(row["browser_pending"]),
            "enriched_by": row["enrich_model"] or "",
            # What the summary was written from: 'body', 'title' (inferred --
            # the page itself was never fetched), 'karakeep' (bridge metadata).
            # '' when there is no summary to attribute.
            "summary_basis": row["enrich_basis"] or "",
        },
        "privacy_skipped": bool(row["privacy_skipped"]),
        "indexable": bool(row["indexable"]),
        "health": state.as_dict(),
        "badge": state.badge,
        "in_graveyard": state.show_in_graveyard,
    }
    if not rec["summary"] and not include_body:
        rec["summary"] = _clip(row["body_head"], SUMMARY_CHARS)
    if include_body:
        from .reading_notes import read_note
        note = read_note(conn, bookmark_id)
        rec.update(note=note["note"], note_revision=note["revision"], note_updated_at=note["updated_at"],
                   legacy_note_text=note["legacy_text"])
        if row["summary"]:
            rec["summary"] = row["summary"].strip()
        body = conn.execute(
            "SELECT body_text FROM content WHERE bookmark_id=?", (bookmark_id,)
        ).fetchone()
        from .fetch.extract import DESCRIPTION_EXTRACTOR

        text = (body["body_text"] if body else "") or ""
        if row["extractor"] == DESCRIPTION_EXTRACTOR:
            rec.update(body_text="", source_description=text)
        else:
            rec["body_text"] = text
    return rec


def session_list(
    conn: sqlite3.Connection, *, limit: int = 50, offset: int = 0, min_size: int = 2
) -> list[dict]:
    rows = conn.execute(
        "SELECT id, started_at, ended_at, size, label, method, eps_seconds "
        "FROM session WHERE size >= ? ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
        (min_size, limit, offset),
    ).fetchall()
    return [
        {
            "session_id": r["id"],
            "started_at": r["started_at"],
            "ended_at": r["ended_at"],
            "span_seconds": max(0, r["ended_at"] - r["started_at"]),
            "size": r["size"],
            "label": r["label"] or "",
            "method": r["method"] or "",
            "eps_seconds": r["eps_seconds"],
        }
        for r in rows
    ]


def session_record(conn: sqlite3.Connection, session_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, started_at, ended_at, size, label, method, eps_seconds "
        "FROM session WHERE id = ?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    members = conn.execute(
        "SELECT b.id, b.url, b.title, e.ai_title, b.folder, b.domain, b.date_added, "
        f"       substr(COALESCE(e.summary,''),1,{SUMMARY_CHARS}) AS summary "
        "FROM bookmark_session bs JOIN bookmark b ON b.id = bs.bookmark_id "
        "LEFT JOIN enrichment e ON e.bookmark_id = b.id "
        "WHERE bs.session_id = ? ORDER BY b.date_added",
        (session_id,),
    ).fetchall()
    return {
        "session_id": row["id"],
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
        "span_seconds": max(0, row["ended_at"] - row["started_at"]),
        "size": row["size"],
        "label": row["label"] or "",
        "method": row["method"] or "",
        "eps_seconds": row["eps_seconds"],
        "bookmarks": [
            {"bookmark_id": m["id"], "url": m["url"], "title": m["title"], "ai_title": m["ai_title"] or "",
             "folder": m["folder"], "domain": m["domain"],
             "date_added": m["date_added"], "summary": m["summary"] or ""}
            for m in members
        ],
    }


def related_records(
    conn: sqlite3.Connection, bookmark_id: int, *, kind: str | None = None, limit: int = 20
) -> list[dict]:
    """Typed neighbours of one bookmark.

    ``supersession`` is directional on purpose: an outgoing edge means *this was
    replaced by that*, which is a different statement from *that was replaced by
    this*, and collapsing it would make the newest-version answer unreliable.
    """
    if kind is not None and kind not in edgemod.WEIGHTS:
        raise ValueError(f"unknown edge kind {kind!r}; expected one of {sorted(edgemod.WEIGHTS)}")
    exps = graphmod.related(conn, bookmark_id, kind=kind, limit=limit)
    if not exps:
        return []
    ids = [e.doc_id for e in exps]
    rows = {
        r["id"]: r
        for r in conn.execute(
            "SELECT b.id, b.url, b.title, e.ai_title, b.folder, b.domain, b.date_added, "
            f"       substr(COALESCE(e.summary,''),1,{SUMMARY_CHARS}) AS summary "
            "FROM bookmark b LEFT JOIN enrichment e ON e.bookmark_id = b.id "
            f"WHERE b.id IN ({','.join('?' * len(ids))})",
            ids,
        ).fetchall()
    }
    out = []
    for e in exps:
        r = rows.get(e.doc_id)
        if r is None:
            continue
        out.append({
            "bookmark_id": r["id"], "url": r["url"], "title": r["title"], "ai_title": r["ai_title"] or "",
            "folder": r["folder"], "domain": r["domain"], "date_added": r["date_added"],
            "summary": r["summary"] or "", "kind": e.kind, "score": round(e.score, 6),
        })
    return out


# ---------------------------------------------------------------------------
# suggest from context
# ---------------------------------------------------------------------------

_SENT_SPLIT = re.compile(r"[\n\r]+|(?<=[.!?\u3002\uff01\uff1f])\s+")
MAX_CONTEXT_CHARS = 4000


def suggest_from_context(
    conn: sqlite3.Connection, text: str, *, limit: int = 8
) -> dict:
    """What in the library is relevant to a block of text the user is writing.

    Deliberately lexical-only and synchronous. This is called from an editor or
    an agent's working context, possibly on every pause, so it must not cost a
    model call. The text is truncated rather than embedded: sending a user's
    draft to an embedding endpoint on every keystroke is a privacy cost they did
    not agree to when they installed a bookmark manager.
    """
    body = (text or "").strip()[:MAX_CONTEXT_CHARS]
    if not body:
        return {"query": "", "hits": [], "probes": []}

    probes = [s.strip() for s in _SENT_SPLIT.split(body) if len(s.strip()) >= 4][:5]
    if not probes:
        probes = [body]

    pooled: dict[int, dict] = {}
    for p in probes:
        resp = quick_search(conn, p, limit=limit)
        for rank, hit in enumerate(resp.hits, start=1):
            slot = pooled.setdefault(
                hit.bookmark_id,
                {"bookmark_id": hit.bookmark_id, "url": hit.url, "title": hit.title,
                 "folder": hit.folder, "domain": hit.domain,
                 "snippet": _clip(hit.snippet, SNIPPET_CHARS),
                 "score": 0.0, "matched": []},
            )
            slot["score"] += 1.0 / (60 + rank)
            slot["matched"].append(_clip(p, 80))
    ranked = sorted(pooled.values(), key=lambda d: (-d["score"], d["bookmark_id"]))[:limit]
    for d in ranked:
        d["score"] = round(d["score"], 6)
    return {"query": _clip(body, 200), "probes": probes, "hits": ranked}


# ---------------------------------------------------------------------------
# query-syntax suggestions
# ---------------------------------------------------------------------------

#: What ``/suggest/query`` offers for a bare fragment: the fields, in the
#: order a reader is most likely to want them, with the one-line use for each.
#: Kept here rather than in the frontend so the CLI and the API docs can say
#: the same thing the dropdown does.
FIELD_HINTS: tuple[tuple[str, str], ...] = (
    ("domain", "a site, e.g. domain:github.com (alias: site:)"),
    ("host", "the full hostname, e.g. host:news.ycombinator.com"),
    ("added", "when it was saved, e.g. added:>7d or added:>=2026-04-01"),
    ("title", "words in the title only"),
    ("url", "part of the address, * wildcards allowed"),
    ("text", "words in the page body only"),
    ("folder", "the browser folder it was saved in"),
    ("tag", "one of your own tags, e.g. tag:work"),
    ("topic", "an enrichment topic, e.g. topic:postgres"),
    ("lang", "the detected language, e.g. lang:zh"),
    ("opened", "times opened, e.g. opened:10.."),
    ("sort", "result order: date, domain, title, url, opened"),
)

_SORT_HINTS: tuple[tuple[str, str], ...] = (
    ("date", "newest first"),
    ("-date", "oldest first"),
    ("domain", "group by site"),
    ("title", "alphabetical"),
    ("url", "by address"),
    ("opened", "most opened first"),
)

_DATE_HINTS: tuple[str, ...] = (
    "added:<7d", "added:>30d", "added:>=2026-01-01", "before:2026-01-01",
)


def suggest_query_syntax(
    conn: sqlite3.Connection, text: str, *, limit: int = 8
) -> dict:
    """Complete the query language for the token under the cursor.

    A fragment without ``:`` completes field names; ``domain:git`` completes
    domains that exist in this library. Values are *library values* -- the
    suggestion list is the discovery mechanism for what a reader actually
    saved, which plain syntax documentation can never be.
    """
    tok = (text or "").strip()
    neg = ""
    if tok.startswith("-"):
        neg, tok = "-", tok[1:]
    field, _, value = tok.partition(":")

    from .search.querylang import FIELDS

    out: list[dict] = []
    if not field:
        for name, hint in FIELD_HINTS:
            out.append({"kind": "field", "label": f"{name}:",
                        "detail": hint, "insert": f"{neg}{name}:"})
    elif field.lower() == "sort":
        for name, hint in _SORT_HINTS:
            if value and not name.startswith(value):
                continue
            out.append({"kind": "sort", "label": f"sort:{name}",
                        "detail": hint, "insert": f"sort:{name}"})
    elif field.lower() in FIELDS:
        low = field.lower()
        # Dispatch on the canonical field, insert the alias the user typed:
        # `site:` is a documented alias of `domain:` and used to complete
        # nothing at all, because the branches below compared the typed name.
        canon = FIELDS[low]
        frag = value.strip().strip('"')
        if canon == "domain":
            like = f"{frag.replace('%', '')}%"
            rows = conn.execute(
                "SELECT domain, COUNT(*) n FROM bookmark "
                "WHERE domain LIKE ? AND domain <> '' GROUP BY domain "
                "ORDER BY n DESC LIMIT ?",
                (like, limit),
            ).fetchall()
            for r in rows:
                out.append({"kind": "value", "label": r["domain"],
                            "detail": f"{int(r['n'])} saved",
                            "insert": f"{neg}{low}:{r['domain']}"})
        elif canon == "host":
            like = f"%{frag.replace('%', '')}%"
            rows = conn.execute(
                "SELECT host, COUNT(*) n FROM bookmark "
                "WHERE host LIKE ? AND host <> '' GROUP BY host "
                "ORDER BY n DESC LIMIT ?",
                (like, limit),
            ).fetchall()
            for r in rows:
                out.append({"kind": "value", "label": r["host"],
                            "detail": f"{int(r['n'])} saved",
                            "insert": f"{neg}{low}:{r['host']}"})
        elif canon == "folder":
            like = f"%{frag.replace('%', '')}%"
            rows = conn.execute(
                "SELECT folder, COUNT(*) n FROM bookmark "
                "WHERE folder LIKE ? AND folder <> '' GROUP BY folder "
                "ORDER BY n DESC LIMIT ?",
                (like, limit),
            ).fetchall()
            for r in rows:
                out.append({"kind": "value", "label": r["folder"],
                            "detail": f"{int(r['n'])} saved",
                            "insert": f"{neg}{low}:{r['folder']}"})
        elif canon == "tag":
            # The user's own vocabulary, so completion matters more here than
            # anywhere else: a tag that was typed once and misremembered is
            # invisible otherwise. Counted over json_each rather than the raw
            # column so `tag:` suggests tags and not the JSON around them.
            #
            # With a fragment to go on, the raw column is pruned first: a tag
            # containing the fragment necessarily contains it in the JSON text,
            # so the LIKE is a superset and the `json_each.value LIKE` behind
            # it still decides which tags are offered. 44 ms -> 17 ms on 20k
            # bookmarks. A bare `tag:` gets no prune -- every tagged row has to
            # be visited anyway, and adding the comparison measured *slower*.
            like = f"%{frag.replace('%', '')}%"
            if frag:
                rows = conn.execute(
                    "SELECT json_each.value AS tag, COUNT(*) n FROM bookmark b, "
                    "json_each(b.tags) WHERE b.tags LIKE ? AND json_each.value LIKE ? "
                    "GROUP BY json_each.value ORDER BY n DESC LIMIT ?",
                    (like, like, limit),
                ).fetchall()
            else:
                # `IS NOT NULL` rather than no clause at all: the fragment
                # branch's LIKE already drops a JSON `null` element, and the two
                # branches should not disagree about what counts as a tag.
                rows = conn.execute(
                    "SELECT json_each.value AS tag, COUNT(*) n FROM bookmark b, "
                    "json_each(b.tags) WHERE json_each.value IS NOT NULL "
                    "GROUP BY json_each.value ORDER BY n DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            for r in rows:
                out.append({"kind": "value", "label": r["tag"],
                            "detail": f"{int(r['n'])} saved",
                            "insert": f"{neg}{low}:{r['tag']}"})
        elif canon == "lang":
            rows = conn.execute(
                "SELECT lang, COUNT(*) n FROM content WHERE lang IS NOT NULL "
                "GROUP BY lang ORDER BY n DESC LIMIT ?",
                (limit,),
            ).fetchall()
            for r in rows:
                out.append({"kind": "value", "label": r["lang"],
                            "detail": f"{int(r['n'])} pages",
                            "insert": f"{neg}{low}:{r['lang']}"})
        elif canon == "topic":
            like = f'%"{frag.replace("%", "").replace(chr(34), "")}"%'
            seen: dict[str, int] = {}
            for (raw,) in conn.execute(
                "SELECT topics FROM enrichment WHERE topics LIKE ?", (like,)
            ).fetchall():
                for topic in _jlist(raw):
                    if frag.lower() in str(topic).lower():
                        seen[str(topic)] = seen.get(str(topic), 0) + 1
            for topic, n in sorted(seen.items(), key=lambda kv: -kv[1])[:limit]:
                out.append({"kind": "value", "label": topic,
                            "detail": f"{n} pages", "insert": f"{neg}topic:{topic}"})
        if canon == "added" and not out:
            for v in _DATE_HINTS:
                out.append({"kind": "hint", "label": v, "detail": "", "insert": v})
    if not out:
        for name, hint in FIELD_HINTS:
            if field and not name.startswith(field.lower()):
                continue
            out.append({"kind": "field", "label": f"{name}:",
                        "detail": hint, "insert": f"{neg}{name}:"})
    return {"token": text or "", "suggestions": out[:limit]}


# ---------------------------------------------------------------------------
# synthesis
# ---------------------------------------------------------------------------

_SYNTH_SYSTEM = (
    "You answer strictly from the numbered bookmark excerpts given to you. "
    "Return JSON only, shaped as "
    '{"claims":[{"text":"...","sources":[1,2]}],"gaps":["..."]}. '
    "Every claim must cite at least one source number. If the excerpts do not "
    "support an answer, return an empty claims list and say why in gaps. "
    "Never use knowledge that is not in the excerpts."
)


@dataclass(slots=True)
class Synthesis:
    query: str
    claims: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    #: True when the model did not return a usable shape and the claims below
    #: are extractive fallbacks rather than a synthesis.
    degraded: bool = False
    model: str = ""

    def as_dict(self) -> dict:
        return {
            "query": self.query, "claims": self.claims, "sources": self.sources,
            "gaps": self.gaps, "degraded": self.degraded, "model": self.model,
        }


def _source_block(sources: list[dict]) -> str:
    parts = []
    for s in sources:
        note = ""
        if s.get("basis") == "title":
            note = "\n    note: this excerpt was inferred from the page's title; the page itself was never fetched"
        parts.append(
            f"[{s['n']}] {s['title']}\n"
            f"    url: {s['url']}\n"
            f"    excerpt: {s['excerpt']}{note}"
        )
    return "\n".join(parts)


async def synthesize(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 8,
    provider: Provider | None = None,
    settings: Settings | None = None,
    response: SearchResponse | None = None,
    bookmark_ids: list[int] | None = None,
) -> Synthesis:
    """Answer a question over the library, with per-claim provenance.

    The sources and the gap list are computed from the retrieval result and do
    not depend on the model. Only the claims do. When the model returns
    something unusable the result degrades to one extractive claim per source
    and says so, rather than inventing a synthesis or raising.
    """
    st = settings or get_settings()
    if bookmark_ids is None:
        resp = response or await search(conn, query, limit=limit, settings=st, provider=provider)
        candidates = [(hit.bookmark_id, hit.snippet) for hit in resp.hits]
    else:
        resp = SearchResponse(query=query)
        candidates = [(bid, "") for bid in dict.fromkeys(bookmark_ids)]

    sources: list[dict] = []
    for bid, snippet in candidates[:limit]:
        rec = bookmark_record(conn, bid, settings=st)
        if rec is None or rec["privacy_skipped"] or not rec["indexable"]:
            continue
        n = len(sources) + 1
        sources.append({
            "n": n, "bookmark_id": bid, "url": rec["url"],
            "title": rec["title"], "excerpt": rec["summary"] or _clip(snippet, SNIPPET_CHARS),
            "health": rec["health"].get("status", "unknown"),
            "badge": rec["badge"],
            # 'title' means the excerpt is a model's inference from the page's
            # title, not text read off the page -- a weaker basis the reader
            # and the synthesising model are both entitled to know about.
            "basis": rec["indexed"]["summary_basis"],
        })

    gaps = _deterministic_gaps(resp, sources)
    if not sources:
        return Synthesis(query=query, gaps=gaps or ["nothing in the library matched"],
                         model="none")

    # Nothing to quote means nothing to synthesise from. Calling the model
    # anyway burns a paid request for a reply that is predetermined -- the
    # prompt's own rule makes it decline -- and the failure used to surface as
    # the most confusing shape this endpoint can return: sources, an empty
    # claims list, and a gap blaming the model for "no usable claims" when the
    # model never had a claim to make. This happens exactly on the pages a
    # fresh install searches first: imported but not yet indexed, so title and
    # URL are all that exists of them.
    if not any(s["excerpt"] for s in sources):
        return Synthesis(
            query=query, claims=[], sources=sources,
            gaps=[*gaps, "none of the sources have any indexed text; "
                 "run `facetmark index` so there is something to quote"],
            model="none",
        )

    prov = provider or get_chat_provider(st)
    user = f"Question: {query}\n\nExcerpts:\n{_source_block(sources)}"
    try:
        raw = await prov.chat_json(_SYNTH_SYSTEM, user)
    except Exception as exc:  # provider down, no key, rate limited
        return Synthesis(query=query, claims=_extractive(sources), sources=sources,
                         gaps=[*gaps, f"model unavailable: {exc}"], degraded=True,
                         model=prov.name)
    finally:
        if provider is None:
            await prov.aclose()

    claims = _coerce_claims(raw, len(sources))
    if not claims:
        fallback = _extractive(sources)
        why = ("model returned no usable claims; showing indexed excerpts"
               if fallback else
               "model returned no usable claims and the sources have no indexed text")
        return Synthesis(query=query, claims=fallback, sources=sources,
                         gaps=[*gaps, why], degraded=True, model=prov.name)
    model_gaps = [str(g) for g in (raw.get("gaps") or []) if str(g).strip()][:5]
    return Synthesis(query=query, claims=claims, sources=sources,
                     gaps=[*gaps, *model_gaps], model=prov.name)


def _coerce_claims(raw: dict, n_sources: int) -> list[dict]:
    items = raw.get("claims")
    if not isinstance(items, list):
        return []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()
        if not text:
            continue
        cites = it.get("sources") or []
        nums = []
        for c in cites if isinstance(cites, list) else []:
            try:
                v = int(c)
            except (TypeError, ValueError):
                continue
            if 1 <= v <= n_sources:
                nums.append(v)
        if not nums:
            continue  # an uncited claim is exactly what this tool exists to prevent
        out.append({"text": text[:600], "sources": sorted(set(nums))})
    return out[:12]


def _extractive(sources: list[dict]) -> list[dict]:
    return [
        {"text": s["excerpt"], "sources": [s["n"]]}
        for s in sources if s["excerpt"]
    ]


def _deterministic_gaps(resp: SearchResponse, sources: list[dict]) -> list[str]:
    """Gaps that are true regardless of what the model says."""
    gaps: list[str] = []
    empty = [f for f, size in (resp.facet_sizes or {}).items() if size == 0]
    if empty:
        gaps.append("no candidates from facet(s): " + ", ".join(sorted(empty)))
    dead = [s["bookmark_id"] for s in sources if s["health"] in {"gone", "soft_gone"}]
    if dead:
        gaps.append(f"{len(dead)} cited bookmark(s) look dead; excerpts are from the index")
    thin = [s["n"] for s in sources if len(s["excerpt"]) < 40]
    if thin:
        gaps.append(f"{len(thin)} source(s) have little or no indexed text")
    inferred = [s["n"] for s in sources if s.get("basis") == "title"]
    if inferred:
        gaps.append(
            f"{len(inferred)} source(s) are summarised from their titles only; "
            "those pages were never fetched"
        )
    return gaps


# ---------------------------------------------------------------------------
# writes
# ---------------------------------------------------------------------------


def sync_fts_tag_refresh(conn: sqlite3.Connection, bookmark_id: int) -> None:
    """Rewrite one bookmark's FTS rows from stored state, after a tags-only edit.

    Tags live in ``bookmark.tags`` but are also indexed as free text in the
    ``extra`` column (same weight as topics and entities), so a tag edit is an
    index edit. Rebuilding from the stored body/enrichment rather than from
    nothing keeps the rest of the lexical row exactly as the last pipeline
    stage wrote it.
    """
    from .text import sync_stored_fts

    sync_stored_fts(conn, bookmark_id)


def save_bookmark(
    conn: sqlite3.Connection,
    url: str,
    *,
    title: str = "",
    folder: str = "",
    tags: Sequence[str] = (),
    date_added: int | None = None,
    settings: Settings | None = None,
    commit: bool = True,
) -> dict:
    """Insert one bookmark, or return the existing row for the same URL.

    This writes to facetmark's index only. The browser's own bookmark store is
    never touched -- that is a deliberate boundary, not an omission: a tool that
    rewrites your bookmarks is a tool you cannot safely uninstall.

    ``tags`` are stored verbatim (deduplicated, order kept) and indexed as
    both free text (so a tag word is searchable like any other) and the exact
    ``tag:`` filter vocabulary. Saving an existing URL unions the tags rather
    than replacing them, matching the importer's merge semantics.
    """
    st = settings or get_settings()
    nu = normalize_url(url)
    row = conn.execute("SELECT id FROM bookmark WHERE url_hash = ?", (nu.hash,)).fetchone()
    if row is not None:
        clean = [t for t in dict.fromkeys(tags) if t]
        if clean:
            from .db import jload

            existing_tags = jload(
                conn.execute("SELECT tags FROM bookmark WHERE id=?", (row["id"],)).fetchone()["tags"],
                [],
            )
            union = list(dict.fromkeys([*existing_tags, *clean]))
            conn.execute(
                "UPDATE bookmark SET tags=?, updated_at=? WHERE id=?",
                (json.dumps(union, ensure_ascii=False), int(time.time()), row["id"]),
            )
            sync_fts_tag_refresh(conn, row["id"])
            if commit:
                conn.commit()
        rec = bookmark_record(conn, row["id"], settings=st)
        assert rec is not None
        rec["created"] = False
        return rec

    host = nu.host
    domain = registrable_domain(host)
    privacy = 1 if host_excluded(host, st.privacy_excluded_domains) else 0
    ts = int(time.time())
    clean_tags = [t for t in dict.fromkeys(tags) if t]
    # folder_depth counts real nesting, and a folder created through the API is
    # a single level. It is emphatically not folder.count("/"): folder names
    # legitimately contain slashes, which is why the display path is never split.
    cur = conn.execute(
        "INSERT INTO bookmark(id, url, url_norm, url_hash, title, folder, folder_depth, "
        "  host, domain, date_added, source, indexable, privacy_skipped, tags, "
        "  created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'api',?,?,?,?,?)",
        (dbmod.next_bookmark_id(conn), nu.original, nu.normalized, nu.hash, title, folder,
         1 if folder else 0, host, domain,
         date_added if date_added is not None else ts,
         1 if nu.indexable else 0, privacy,
         json.dumps(clean_tags, ensure_ascii=False), ts, ts),
    )
    bid = int(cur.lastrowid)
    sync_fts(
        conn, bid, title=title, body="", summary="",
        topics=([folder] if folder else ()), tags=clean_tags,
    )
    if commit:
        conn.commit()
    rec = bookmark_record(conn, bid, settings=st)
    assert rec is not None
    rec["created"] = True
    return rec


def record_open(conn: sqlite3.Connection, bookmark_id: int, *, query: str = "") -> bool:
    """Log that the user actually opened a result. Feeds nothing yet by design.

    The metabolism layer needs an honest usage signal, and the only honest
    signal is one collected before anyone decides how to score it.

    Returns whether there was a bookmark to record against. A client can hold a
    stale id -- the extension paints a list, the row is deleted, the user clicks
    -- and the ``interaction`` insert then trips a foreign key. That is a
    request about something that no longer exists, not a server fault, so the
    caller is told rather than handed a 500 with a SQL string in it.
    """
    cur = conn.execute(
        "UPDATE bookmark SET open_count = open_count + 1, last_opened_at = ? WHERE id = ?",
        (int(time.time()), bookmark_id),
    )
    if cur.rowcount == 0:
        return False
    conn.execute(
        "INSERT INTO interaction(bookmark_id, kind, query, at) VALUES(?,?,?,?)",
        (bookmark_id, "open", query or None, int(time.time())),
    )
    conn.commit()
    return True


# ---------------------------------------------------------------------------
# timeline
# ---------------------------------------------------------------------------

#: How many recent days get their own bucket before the months take over.
#: hister uses the same seven; past a week, day-level granularity is noise on
#: a bookmark library whose median save rate is a handful per day.
TIMELINE_RECENT_DAYS = 7


class ExportRefused(ValueError):
    """An export query that names something an enumeration cannot answer."""


def export_reading_data(conn: sqlite3.Connection, ids: Sequence[int]) -> dict[int, dict]:
    """Portable reading copies, shared by CLI and UI full JSON exports.

    This is an explicit local export, so privacy-excluded pages stay included
    when selected. Those rules prevent network/model calls, not the owner's
    access to saved text. No keys, browser state or vectors are read.
    Version 2 full imports fill missing saved reading copies.
    """
    out: dict[int, dict] = {}
    for batch in dbmod.in_chunks(ids):
        marks = ",".join("?" * len(batch))
        for row in conn.execute(
            "SELECT b.id, b.source, b.url_hash, e.ai_title, e.summary, e.topics, e.entities, e.key_points, e.utility,"
            " e.content_type, e.basis, e.model, e.source_hash, e.created_at, e.language, e.prompt_hash,"
            " c.bookmark_id AS content_id, c.body_text, c.body_hash, c.char_count, c.lang, c.source_title,"
            " c.extractor, c.fetch_channel, c.http_status, c.final_url, c.fetched_at,n.note,n.revision,n.legacy_extra,"
            " (SELECT json_group_array(i.text) FROM intent_query i WHERE i.bookmark_id=b.id"
            " AND e.source_hash=COALESCE(c.body_hash,fm_title_hash(b.title,b.url))) AS intent_queries"
            " FROM bookmark b LEFT JOIN enrichment e ON e.bookmark_id=b.id"
            " LEFT JOIN content c ON c.bookmark_id=b.id"
            " LEFT JOIN bookmark_note n ON n.bookmark_id=b.id"
            f" WHERE b.id IN ({marks})", batch,
        ):
            reading: dict = {"note": row["note"] or "", "note_saved": bool(row["revision"]), "derived": {
                "source": row["source"] or "",
                "ai_title": row["ai_title"] or "",
                "summary": row["summary"] or "",
                "summary_language": row["language"] or "",
                "prompt_hash": row["prompt_hash"] or "",
                "topics": _jlist(row["topics"]),
                "entities": _jlist(row["entities"]),
                "key_points": _jlist(row["key_points"]),
                "intent_queries": _jlist(row["intent_queries"]),
                "utility": row["utility"] or "",
                "content_type": row["content_type"] or "",
                "basis": row["basis"] or "",
                "model": row["model"] or "",
                "source_hash": row["source_hash"] or "",
                "created_at": row["created_at"],
                "chars": int(row["char_count"] or 0),
                "lang": row["lang"] or "",
            }}
            if row["content_id"] is not None:
                reading["content"] = {key: row[key] for key in (
                    "body_text", "body_hash", "char_count", "lang", "extractor", "source_title",
                    "fetch_channel", "http_status", "final_url", "fetched_at",
                )}
                if row["basis"] in {"body", "description"} and row["body_hash"] and row["source_hash"] != row["body_hash"]:
                    reading["derived"]["retained_for_url"] = row["url_hash"]
            if row["legacy_extra"]:
                reading["legacy_note_text"] = row["legacy_extra"]
            out[row["id"]] = reading
    return out


def export_bookmarks(
    conn: sqlite3.Connection,
    query: str = "",
    *,
    full: bool = False,
) -> dict:
    """The library, or a filtered part of it, in facetmark's own JSON format.

    Ported from hister's ``export``, including the two decisions that make it a
    backup rather than a dump: the file is written in a format
    :func:`facetmark.importers.detect_and_parse` recognises, so it can be read
    back, and it takes a query so a part of the library can be exported.

    **Filters only.** ``tag:work added:>90d`` enumerates; ``postgres`` ranks, and
    the top of a ranking is not a thing to put in a backup file -- there is no
    honest answer to "how many of them". Free text is refused with the fields
    that do work.

    What is written is the source of truth: the URL, the title, the folder, the
    save date and the tags. Everything else -- summary, topics, vectors,
    sessions -- is derived and fingerprinted, and ``facetmark index`` rebuilds
    it. ``full=True`` adds restorable saved page text, derived fields and
    conversations wholly contained in this scope. Vectors are rebuilt locally.

    Ordered by id, which is import order: deterministic, and two exports of an
    unchanged library diff to nothing.
    """
    from . import __version__
    from .importers.facetmark_json import FORMAT_VERSION, MARKER
    from .search.querylang import filter_sets, parse_query

    parsed = parse_query(query)
    if parsed.text:
        raise ExportRefused(
            f"export takes filters, not free text: {parsed.text!r} would have to "
            "be ranked, and the top of a ranking is not a backup. Use "
            "domain:/host:/url:/title:/text:/folder:/tag:/topic:/lang:/added:/"
            "opened: instead."
        )

    include, exclude, _ = filter_sets(conn, parsed)
    if include is None:
        ids = [int(r[0]) for r in conn.execute("SELECT id FROM bookmark ORDER BY id")]
    else:
        ids = sorted(include)
    ids = [i for i in ids if i not in exclude]

    cols = ("id", "url", "title", "folder", "folder_depth", "date_added", "tags",
            "source", "date_modified")
    rows: dict[int, dict] = {}
    for batch in dbmod.in_chunks(ids):
        marks = ",".join("?" * len(batch))
        for r in conn.execute(
            f"SELECT {', '.join(cols)} FROM bookmark WHERE id IN ({marks})", batch
        ):
            rows[int(r["id"])] = dict(r)

    extra = export_reading_data(conn, ids) if full else {}

    out: list[dict] = []
    for i in ids:
        row = rows.get(i)
        if row is None:
            continue
        rec: dict = {
            "url": row["url"],
            "title": row["title"] or "",
            "folder": row["folder"] or "",
            "folder_depth": int(row["folder_depth"] or 0),
            "date_added": row["date_added"],
            "tags": _jlist(row["tags"]),
        }
        if row["date_modified"]:
            rec["date_modified"] = row["date_modified"]
        if full:
            rec.update(extra[i])
        out.append(rec)

    result = {
        MARKER: {
            "version": FORMAT_VERSION,
            "app_version": __version__,
            "exported_at": int(time.time()),
            "count": len(out),
            "query": query,
            "full": bool(full),
            "restorable": bool(full),
        },
        "bookmarks": out,
    }
    if full:
        from .backup import export_conversations
        result["conversations"] = export_conversations(conn, ids, all_scope=not query.strip())
    return result


def timeline(
    conn: sqlite3.Connection, *, now: int | None = None, months: int = 12
) -> dict:
    """Save-activity buckets: the last week by day, the past year by month.

    Ported from hister's ``server/timeline`` (the web UI's history view) onto
    facetmark's one table that matters here, ``bookmark.date_added``. UTC, like
    every other timestamp this project stores -- a save happened at an instant,
    and "which day it was" is a rendering choice the client can make.

    The month list stops at ``months`` entries even when the library is older:
    a timeline strip is for browsing, not for exhaustively enumerating a decade.
    """
    import datetime as _dt

    ts = now if now is not None else int(time.time())
    today = _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    day0 = int(today.timestamp())
    older_than = day0 - (TIMELINE_RECENT_DAYS - 1) * 86400

    # Bucketed in SQL. `strftime(..., 'unixepoch')` is UTC, which is the same
    # answer the Python version computed and the same basis the `added:` filter
    # a bucket links to resolves against. Doing it here rather than pulling
    # every `date_added` into Python is the difference between one grouped scan
    # and one scan plus seven linear passes over the whole column.
    span = conn.execute(
        "SELECT COUNT(*) n, MIN(date_added) oldest FROM bookmark"
        " WHERE date_added IS NOT NULL AND date_added > 0"
    ).fetchone()
    if not span["n"]:
        return {"days": [], "months": [], "older": 0, "oldest": None}

    day_counts = {
        r["k"]: int(r["n"])
        for r in conn.execute(
            "SELECT strftime('%Y-%m-%d', date_added, 'unixepoch') k, COUNT(*) n"
            " FROM bookmark WHERE date_added >= ? AND date_added < ? GROUP BY k",
            (older_than, day0 + 86400),
        )
    }
    days: list[dict] = []
    for back in range(TIMELINE_RECENT_DAYS):
        lo = day0 - back * 86400
        key = _dt.datetime.fromtimestamp(lo, tz=_dt.timezone.utc).strftime("%Y-%m-%d")
        # Generated in Python, not read off the GROUP BY: a day nobody saved
        # anything on has no row to return, and the strip needs seven columns.
        days.append({"key": f"day:{key}", "from": lo, "to": lo + 86400,
                     "count": day_counts.get(key, 0)})

    month_list = [
        {"key": f"month:{r['k']}", "count": int(r["n"])}
        for r in conn.execute(
            "SELECT strftime('%Y-%m', date_added, 'unixepoch') k, COUNT(*) n"
            " FROM bookmark WHERE date_added IS NOT NULL AND date_added > 0"
            " AND date_added < ? GROUP BY k ORDER BY k DESC LIMIT ?",
            (older_than, months),
        )
    ]
    # What the strip says is "N older than the months shown", so this has to be
    # the tail the month list did not reach -- not everything outside the week,
    # which is what the month buckets are drawn from. Counted the old way it
    # double-counted every bucket above it: a 40-bookmark demo showed three
    # months summing to 40 and then claimed 40 more below them, and a real
    # 1,857-bookmark library claimed 1,832.
    #
    # Compared on the same `strftime` expression that did the bucketing rather
    # than on a reconstructed month boundary, so the two cannot disagree about
    # where a month starts. Lexical order on `YYYY-MM` is chronological.
    if len(month_list) < months:
        older = 0
    else:
        oldest_shown = month_list[-1]["key"].split(":", 1)[1]
        older = conn.execute(
            "SELECT COUNT(*) n FROM bookmark WHERE date_added IS NOT NULL"
            " AND date_added > 0 AND date_added < ?"
            " AND strftime('%Y-%m', date_added, 'unixepoch') < ?",
            (older_than, oldest_shown),
        ).fetchone()["n"]
    return {
        "days": days,
        "months": month_list,
        "older": int(older),
        "oldest": int(span["oldest"]),
    }


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------


def library_stats(conn: sqlite3.Connection, settings: Settings | None = None) -> dict:
    st = settings or get_settings()

    def one(sql: str, *p) -> int:
        r = conn.execute(sql, p).fetchone()
        return int(r[0]) if r and r[0] is not None else 0

    stats = {
        "bookmarks": one("SELECT COUNT(*) FROM bookmark"),
        "indexable": one("SELECT COUNT(*) FROM bookmark WHERE indexable=1"),
        "privacy_skipped": one("SELECT COUNT(*) FROM bookmark WHERE privacy_skipped=1"),
        "with_body": one("SELECT COUNT(*) FROM content WHERE COALESCE(char_count,0) > 0"),
        "enriched": one("SELECT COUNT(*) FROM enrichment"),
        "intent_kept": one("SELECT COUNT(*) FROM intent_query WHERE kept=1"),
        "sessions": one("SELECT COUNT(*) FROM session"),
        "edges": one("SELECT COUNT(*) FROM edge"),
        "domains": one("SELECT COUNT(DISTINCT domain) FROM bookmark WHERE domain <> ''"),
        "queue": fetchstore.queue_stats(conn),
        "queue_waiting": fetchstore.queue_waiting(conn),
        "health": healthmod.summary(conn),
        # The metabolism layer's selectivity, decomposed. Reported next to the
        # health summary on purpose: condition 3 reads health verdicts, so a
        # library with `health.unchecked == bookmarks` has a cold layer running
        # on supersession edges alone, and no other number here says so.
        "cold_layer": cold_census(
            conn, age_days=st.decay_age_days, min_body_chars=st.min_body_chars
        ),
    }
    stats["vectors"] = dbmod.count_vectors(conn) if dbmod.vec_tables_exist(conn) else {}
    stats["content_vectors_stale"] = stale_content_count(conn)
    stats["edges_by_kind"] = {
        r["kind"]: r["n"]
        for r in conn.execute("SELECT kind, COUNT(*) n FROM edge GROUP BY kind").fetchall()
    }
    return stats


# ---------------------------------------------------------------------------
# indexing orchestration
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class IndexReport:
    steps: dict[str, Any] = field(default_factory=dict)
    seconds: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"steps": self.steps, "seconds": {k: round(v, 2) for k, v in self.seconds.items()}}


async def index_all(
    conn: sqlite3.Connection,
    *,
    provider: Provider | None = None,
    settings: Settings | None = None,
    fetch: bool = True,
    limit: int | None = None,
    force: bool = False,
    progress=None,
) -> IndexReport:
    """Everything after import, in the one order that works.

    The order is not cosmetic. Content vectors must exist before intent
    filtering runs, because the filter probes the live index with each candidate
    query and asks whether the page it came from comes back. Filtering before
    the vectors exist means probing an index with one facet missing, which
    rejects good queries for the wrong reason.
    """
    st = settings or get_settings()
    prov = provider or get_provider(st)
    rep = IndexReport()
    from .db import set_meta
    from .modelspace import space_id, validate_space
    validate_space(conn, st)
    set_meta(conn, 'embedding_space', space_id(st))

    def note(name: str, value: Any, t0: float) -> None:
        rep.steps[name] = value
        rep.seconds[name] = time.perf_counter() - t0
        if progress:
            progress(name, value)

    if fetch:
        t = time.perf_counter()
        cr = await fetchstore.crawl(conn, limit=limit, refetch=force, settings=st)
        note("fetch", cr.as_dict(), t)

    t = time.perf_counter()
    er = await enrich_all(conn, provider=prov, settings=st, limit=limit, force=force)
    note("enrich", {"enriched": er.enriched, "skipped": er.skipped_unchanged,
                    "failed": er.failed, "queries": er.queries_generated}, t)

    t = time.perf_counter()
    vc = await embed_content(conn, provider=prov, settings=st, force=force)
    note("embed_content", {"embedded": vc.content_written, "skipped": vc.content_skipped,
                           "current": vc.content_current,
                           "dim": vc.dim, "model": vc.model}, t)

    t = time.perf_counter()
    ir = await filter_intents(conn, provider=prov, settings=st, force=force)
    note("filter_intents", {"candidates": ir.candidates, "kept": ir.kept,
                            "dropped": ir.dropped, "keep_rate": round(ir.keep_rate, 4),
                            "already_scored": ir.already_scored,
                            "rank_histogram": ir.rank_histogram}, t)

    t = time.perf_counter()
    vi = await embed_intents(conn, provider=prov, settings=st, force=force)
    note("embed_intents", {"embedded": vi.intent_written}, t)

    t = time.perf_counter()
    sr = sessmod.build_sessions(conn)
    note("sessions", {"eps": sr.eps, "reason": sr.reason, "sessions": sr.n_sessions,
                      "assigned": sr.n_assigned, "coverage": round(sr.coverage, 4)}, t)

    t = time.perf_counter()
    es = edgemod.build_edges(conn)
    note("edges", {"counts": es.counts, "total": es.total, "skipped": es.skipped}, t)

    conn.commit()
    return rep


def import_file(
    conn: sqlite3.Connection, path: str, *, settings: Settings | None = None
) -> dict:
    stats = import_bookmarks(conn, path, settings=settings)
    conn.commit()
    return _import_stats(stats)


def import_content(
    conn: sqlite3.Connection, content: str, *, settings: Settings | None = None
) -> dict:
    """Same import, from text already in memory.

    The web UI receives an upload as bytes and has nowhere to put a file. The
    importer already sniffs Netscape HTML from Chrome JSON out of the content
    itself, so writing a temporary file just to read it back would add a
    failure mode (a full or unwritable temp directory) and buy nothing.
    """
    stats = import_bookmarks(conn, content=content, settings=settings)
    conn.commit()
    return _import_stats(stats)


def _import_stats(stats) -> dict:
    return {
        "parsed": stats.total_parsed, "inserted": stats.inserted, "updated": stats.updated,
        "merged_duplicates": stats.merged_duplicates,
        "non_indexable": stats.non_indexable, "missing_dates": stats.missing_dates,
        "privacy_skipped": stats.privacy_skipped, "folders": stats.folders,
        "max_depth": stats.max_depth, "timestamp_unit": stats.timestamp_unit,
        "source": stats.source, "warnings": stats.warnings,
        "restored_bodies": stats.restored_bodies, "restored_summaries": stats.restored_summaries,
        "restored_conversations": stats.restored_conversations, "restored_messages": stats.restored_messages,
    }


__all__ = [
    "SNIPPET_CHARS",
    "SUMMARY_CHARS",
    "Config",
    "FULL",
    "default_config",
    "IndexReport",
    "Synthesis",
    "bookmark_record",
    "import_content",
    "import_file",
    "index_all",
    "library_stats",
    "pairing_token",
    "quick_search",
    "record_open",
    "related_records",
    "rotate_token",
    "save_bookmark",
    "search",
    "session_list",
    "session_record",
    "suggest_from_context",
    "suggest_query_syntax",
    "synthesize",
    "timeline",
]
