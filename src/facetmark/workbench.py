"""Library browsing and the explicitly confirmed setup workflow."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import re
import sqlite3
import time
import uuid
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

from . import admin, service
from .collection import HAS_SUMMARY, CollectionScope, predicate
from .db import SchemaMismatch, vec_tables_exist
from .importers.discovery import discover_bookmark_files
from .modelspace import space_id, validate_space
from .search.lexical import WEIGHTS_SEG, WEIGHTS_TRI
from .search.pipeline import DEFAULT_FACET_WEIGHTS
from .search.querylang import parse_query
from .search.rrf import DEFAULT_K
from .search_context import add_match_context
from .text import build_fts_query

_BROWSE_ORDERS = {
    "newest": "COALESCE(b.date_added,b.created_at) DESC,b.id DESC",
    "oldest": "COALESCE(b.date_added,b.created_at),b.id",
    "title": "COALESCE(NULLIF(CASE WHEN e.basis!='title' THEN e.ai_title END,''),b.title) COLLATE NOCASE,b.id",
    "domain": "b.domain,b.title COLLATE NOCASE,b.id",
    "-title": "COALESCE(NULLIF(CASE WHEN e.basis!='title' THEN e.ai_title END,''),b.title) COLLATE NOCASE DESC,b.id DESC",
    "-domain": "b.domain DESC,b.title COLLATE NOCASE DESC,b.id DESC",
    "url": "b.url COLLATE NOCASE,b.id",
    "-url": "b.url COLLATE NOCASE DESC,b.id DESC",
    "opened": "b.open_count DESC,b.id ASC",
    "-opened": "b.open_count ASC,b.id",
}
_QUERY_SORTS = {
    "date": "newest", "-date": "oldest",
    "title": "title", "-title": "-title",
    "domain": "domain", "-domain": "-domain",
    "url": "url", "-url": "-url",
    "opened": "opened", "-opened": "-opened",
    "relevance": "relevance",
}


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _url_like_terms(parsed) -> list[str]:
    out: list[str] = []
    for term in parsed.terms:
        if term.negated:
            continue
        t = (term.plain or "").strip()
        low = t.lower()
        if (
            len(t) >= 4
            and (low.startswith(("http://", "https://")) or ("/" in t and "." in t.split("/", 1)[0]))
            and t not in out
        ):
            out.append(t)
        if len(out) >= 4:
            break
    return out


def browse(conn, *, limit=40, offset=0, folder=None, tag=None, domain=None, session=None,
           q="", status="all", sort="newest"):
    """Browse a collection scope with optional relevance, exact URL and snippet evidence.

    API default ``sort="newest"`` is unchanged. ``predicate`` stays strict for
    batch scopes; browsing alone echoes ``ignored`` query tokens and the effective
    sort instead of failing 422 or ignoring ``sort:`` directives.
    """
    scope = CollectionScope(folder=folder, tag=tag, domain=domain, session=session, q=q, status=status)
    parsed = parse_query(q)
    requested_sort = _QUERY_SORTS.get(parsed.sort, sort) if parsed.sort else sort
    if requested_sort != "relevance" and requested_sort not in _BROWSE_ORDERS:
        raise ValueError(f"Unsupported collection sort: {sort}")

    seg_match = build_fts_query(parsed.text, segmented=True) if parsed.text else None
    tri_match = build_fts_query(parsed.text, segmented=False) if parsed.text else None
    relevance_available = bool(seg_match or tri_match)
    effective_sort = "newest" if (requested_sort == "relevance" and not relevance_available) else requested_sort

    url_terms = _url_like_terms(parsed)
    url_patterns = [f"%{_like_escape(t)}%" for t in url_terms]
    url_or_sql = " OR ".join(r"b0.url LIKE ? ESCAPE '\'" for _ in url_patterns)

    cte_items: list[tuple[str, list]] = []
    base_from = " FROM bookmark b"
    order_sql = _BROWSE_ORDERS.get(effective_sort, _BROWSE_ORDERS["newest"])
    join_url = ""
    join_title = ""
    url_first = ""
    no_text_match = False

    if effective_sort == "relevance":
        seg_w = ", ".join(str(w) for w in WEIGHTS_SEG)
        tri_w = ", ".join(str(w) for w in WEIGHTS_TRI)
        unions: list[str] = []
        title_selects: list[str] = []
        title_params: list = []
        if seg_match:
            cte_items.append((
                f"seg_rank AS (SELECT rowid AS id, ROW_NUMBER() OVER ("
                f"ORDER BY bm25(fts_seg, {seg_w}), rowid) AS rnk FROM fts_seg WHERE fts_seg MATCH ?)",
                [seg_match],
            ))
            unions.append(f"SELECT id, rnk, {DEFAULT_FACET_WEIGHTS['lex_seg']} AS weight FROM seg_rank")
            title_selects.append("SELECT rowid AS id FROM fts_seg WHERE fts_seg MATCH ?")
            title_params.append(f"title:({seg_match})")
        if tri_match:
            cte_items.append((
                f"tri_rank AS (SELECT rowid AS id, ROW_NUMBER() OVER ("
                f"ORDER BY bm25(fts_tri, {tri_w}), rowid) AS rnk FROM fts_tri WHERE fts_tri MATCH ?)",
                [tri_match],
            ))
            unions.append(f"SELECT id, rnk, {DEFAULT_FACET_WEIGHTS['lex_tri']} AS weight FROM tri_rank")
            title_selects.append("SELECT rowid AS id FROM fts_tri WHERE fts_tri MATCH ?")
            title_params.append(f"title:({tri_match})")
        cte_items.append((
            "rrf AS (SELECT id, sum(weight / ("
            + f"{float(DEFAULT_K)} + rnk)) AS score FROM ("
            + " UNION ALL ".join(unions)
            + ") GROUP BY id)",
            [],
        ))
        tiers_sql = ""
        if title_selects:
            cte_items.append(("title_hits AS (" + " UNION ".join(title_selects) + ")", title_params))
            # FTS5 bm25 normalizes by total row token count, so empty-body title stubs
            # otherwise outrank equally strong title matches that have saved text.
            tiers_sql = (
                "CASE WHEN th.id IS NOT NULL THEN 0 ELSE 1 END,"
                "CASE WHEN COALESCE(c.char_count,0) > 0 OR COALESCE(e.summary,'') != '' THEN 0 ELSE 1 END,"
            )
            join_title = " LEFT JOIN title_hits th ON th.id=b.id"
        if url_patterns:
            cte_items.append((f"url_hits AS (SELECT b0.id AS id FROM bookmark b0 WHERE {url_or_sql})", list(url_patterns)))
            cte_items.append((
                "pool AS (SELECT id, score FROM rrf UNION ALL "
                "SELECT u.id, 0.0 AS score FROM url_hits u WHERE u.id NOT IN (SELECT id FROM rrf))",
                [],
            ))
            base_from = " FROM pool p JOIN bookmark b ON b.id=p.id"
            order_sql = tiers_sql + "p.score DESC,COALESCE(b.date_added,b.created_at) DESC,b.id DESC"
            join_url = " LEFT JOIN url_hits uh ON uh.id=b.id"
            url_first = "CASE WHEN uh.id IS NOT NULL THEN 0 ELSE 1 END,"
        else:
            base_from = " FROM rrf r JOIN bookmark b ON b.id=r.id"
            order_sql = tiers_sql + "r.score DESC,COALESCE(b.date_added,b.created_at) DESC,b.id DESC"
    elif parsed.text and (relevance_available or url_patterns):
        selects: list[str] = []
        select_params: list = []
        if seg_match:
            selects.append("SELECT rowid AS id FROM fts_seg WHERE fts_seg MATCH ?")
            select_params.append(seg_match)
        if tri_match:
            selects.append("SELECT rowid AS id FROM fts_tri WHERE fts_tri MATCH ?")
            select_params.append(tri_match)
        if url_patterns:
            selects.append(f"SELECT b0.id AS id FROM bookmark b0 WHERE {url_or_sql}")
            select_params.extend(url_patterns)
            join_url = " LEFT JOIN url_hits uh ON uh.id=b.id"
            url_first = "CASE WHEN uh.id IS NOT NULL THEN 0 ELSE 1 END,"
        cte_items.append(("matched AS (" + " UNION ".join(selects) + ")", select_params))
        if url_patterns:
            cte_items.append((f"url_hits AS (SELECT b0.id AS id FROM bookmark b0 WHERE {url_or_sql})", list(url_patterns)))
        base_from = " FROM matched m JOIN bookmark b ON b.id=m.id"
        order_sql = _BROWSE_ORDERS[effective_sort]
    else:
        if parsed.text:
            # Free text that builds no FTS or URL expression matches nothing, not everything.
            no_text_match = True
        order_sql = _BROWSE_ORDERS[effective_sort]

    tail_joins = (
        " LEFT JOIN enrichment e ON e.bookmark_id=b.id "
        "LEFT JOIN content c ON c.bookmark_id=b.id "
        "LEFT JOIN enrichment_failure ef ON ef.bookmark_id=b.id"
        + join_url + join_title
    )
    from_sql = base_from + tail_joins
    count_from = (
        base_from
        + " LEFT JOIN enrichment e ON e.bookmark_id=b.id "
        "LEFT JOIN enrichment_failure ef ON ef.bookmark_id=b.id"
    )
    cte_sql = ("WITH " + ", ".join(sql for sql, _ in cte_items) + " ") if cte_items else ""
    src_params = [param for _, params in cte_items for param in params]

    base_where, base_params = predicate(scope, include_status=False, include_text=False, allow_ignored=True)
    row_where, row_params = predicate(scope, include_status=True, include_text=False, allow_ignored=True)
    if no_text_match:
        base_where += " AND 0"
        row_where += " AND 0"

    bucket_case = f"CASE WHEN ef.bookmark_id IS NOT NULL THEN 'failed' WHEN {HAS_SUMMARY} THEN 'done' ELSE 'pending' END"
    failed_cond = "ef.bookmark_id IS NOT NULL"
    done_cond = f"{HAS_SUMMARY} AND ef.bookmark_id IS NULL"
    count_row = conn.execute(
        cte_sql + f"SELECT COUNT(*) AS all_n, SUM(CASE WHEN {done_cond} THEN 1 ELSE 0 END) AS done_n, "
        f"SUM(CASE WHEN {failed_cond} THEN 1 ELSE 0 END) AS failed_n" + count_from
        + " WHERE " + base_where,
        [*src_params, *base_params],
    ).fetchone()
    all_n = int(count_row["all_n"] or 0)
    done_n = int(count_row["done_n"] or 0)
    failed_n = int(count_row["failed_n"] or 0)
    counts = {
        "total": all_n,
        "done": done_n,
        "failed": failed_n,
        "pending": all_n - done_n - failed_n,
    }
    total = all_n if status == "all" else counts[status]

    rows = conn.execute(
        cte_sql
        + "SELECT b.id AS bookmark_id, b.url, b.title, b.folder, b.tags, b.domain, b.date_added, "
        "COALESCE(CASE WHEN e.basis!='title' THEN e.ai_title END,'') AS ai_title, e.language AS summary_language, "
        "COALESCE(e.summary,'') AS summary, substr(COALESCE(c.body_text,''),1,400) AS snippet, "
        "b.privacy_skipped, e.basis AS summary_basis, ef.error AS summary_error, "
        f"{bucket_case} AS summary_status "
        + from_sql
        + " WHERE " + row_where
        + f" ORDER BY {url_first}{order_sql} LIMIT ? OFFSET ?",
        [*src_params, *row_params, limit, offset],
    ).fetchall()
    items = [dict(r) for r in rows]
    for item in items:
        item["tags"] = json.loads(item["tags"])
        facets: list[str] = []
        if seg_match and conn.execute(
            "SELECT 1 FROM fts_seg WHERE rowid=? AND fts_seg MATCH ? LIMIT 1",
            (item["bookmark_id"], seg_match),
        ).fetchone():
            facets.append("lex_seg")
        if tri_match and conn.execute(
            "SELECT 1 FROM fts_tri WHERE rowid=? AND fts_tri MATCH ? LIMIT 1",
            (item["bookmark_id"], tri_match),
        ).fetchone():
            facets.append("lex_tri")
        url_l = item["url"].lower()
        if any(t.lower() in url_l for t in url_terms):
            facets.append("url")
        item["facets"] = facets
    add_match_context(conn, items, parsed)
    # Only mark an exact clue in a saved note on the visible page. Neither
    # the note nor a snippet belongs in the collection response.
    clue = parsed.plain_text.strip().casefold()
    if clue and items:
        visible = {item["bookmark_id"]: item for item in items}
        for bid, note in conn.execute(
            "SELECT bookmark_id,note FROM bookmark_note WHERE bookmark_id IN "
            "(SELECT value FROM json_each(?))", (json.dumps(list(visible)),),
        ):
            if clue in note.casefold():
                visible[bid]["note_match"] = True
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "summary_counts": counts,
        "sort": effective_sort,
        "ignored": list(parsed.ignored),
        "relevance_available": relevance_available,
    }


def browse_facets(conn, group, *, q="", limit=50, offset=0):
    """Browse the complete taxonomy; the overview's top 200 is not a directory."""
    if group == "tags":
        grouped = (
            "SELECT j.value AS value,count(DISTINCT b.id) AS count "
            "FROM bookmark b,json_each(b.tags) j WHERE j.value!='' GROUP BY j.value"
        )
    else:
        column = {"folders": "folder", "domains": "domain"}[group]
        grouped = (
            f"SELECT {column} AS value,count(*) AS count FROM bookmark "
            f"WHERE {column}!='' GROUP BY {column}"
        )
    # instr treats %, _ and quotes as literal input, not LIKE wildcards.
    source = f" FROM ({grouped}) WHERE instr(lower(value),lower(?))>0"
    total = conn.execute("SELECT count(*)" + source, (q,)).fetchone()[0]
    # A full name must remain reachable on the first page even when hundreds
    # of parent paths contain the same text. Ties retain stable name ordering.
    items = [dict(row) for row in conn.execute(
        "SELECT value,count" + source + " ORDER BY CASE "
        "WHEN lower(value)=lower(?) THEN 0 "
        "WHEN instr(lower(value),lower(?))=1 THEN 1 ELSE 2 END,"
        "value COLLATE NOCASE,value LIMIT ? OFFSET ?",
        (q, q, q, limit, offset),
    )]
    return {"items": items, "total": total, "offset": offset, "limit": limit,
            "has_more": offset + len(items) < total}


def stored_folder_parts(folder, minimum_depth, maximum_depth):
    """Recover only the hierarchy established by the existing import metadata.

    Imports render ancestors with '/', while API-created folders remain literal
    names even when they contain slashes. Depth disagreements or slash-containing
    ancestor names cannot be reconstructed from the legacy display string alone.
    Preserve those exact identities as one readable entry rather than guessing.
    """
    if not folder:
        return []
    parts = folder.split("/")
    if minimum_depth == maximum_depth == len(parts) and all(parts):
        return parts
    return [folder]


def folder_path(conn, *, folder):
    depths = conn.execute(
        "SELECT min(folder_depth),max(folder_depth) FROM bookmark WHERE folder=?", (folder,),
    ).fetchone()
    return {"value": folder, "parts": stored_folder_parts(folder, *depths)}


def browse_folder_children(conn, *, parent="", limit=50, offset=0):
    """Page one recoverable directory level without widening exact selection."""
    prefix = f"{parent}/" if parent else ""
    rows = conn.execute(
        "SELECT folder,min(folder_depth),max(folder_depth),count(*) FROM bookmark "
        "WHERE folder != '' AND substr(folder,1,?)=? GROUP BY folder",
        (len(prefix), prefix),
    ).fetchall()
    counts = {row[0]: row[3] for row in rows}
    directory = {}
    for folder, minimum, maximum, _count in rows:
        parts = stored_folder_parts(folder, minimum, maximum)
        values = ["/".join(parts[:index + 1]) for index in range(len(parts))]
        if parent:
            if parent not in values[:-1]:
                continue
            index = values.index(parent) + 1
        else:
            index = 0
        value = values[index]
        child = directory.setdefault(value, {
            "value": value, "label": parts[index], "count": counts.get(value, 0),
            "has_children": False,
        })
        child["has_children"] |= index < len(parts) - 1
    ordered = sorted(directory.values(), key=lambda item: (
        not item["count"], item["label"].casefold(), item["label"],
    ))
    items = ordered[offset:offset + limit]
    return {"items": items, "total": len(ordered), "offset": offset, "limit": limit,
            "has_more": offset + len(items) < len(ordered)}


class SourceRequest(BaseModel):
    source_id: str
    request_id: str | None = None


class ApplyRequest(BaseModel):
    confirm_rebuild: bool = False


def register(app: FastAPI, auth: list) -> None:
    deps = [*auth, Depends(admin.admin_gate)]

    @app.post('/admin/updates/check', dependencies=deps)
    async def check_updates():
        import httpx

        from . import __version__

        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                response = await client.get('https://api.github.com/repos/88lin/facetmark/releases/latest',
                    headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'Facetmark'})
            if response.status_code == 404:
                return {'current': __version__, 'latest': None, 'available': False,
                        'url': 'https://github.com/88lin/facetmark/actions/workflows/ci.yml'}
            response.raise_for_status()
            release = response.json()
            tag = release.get('tag_name') if isinstance(release, dict) else None
            if not isinstance(tag, str) or not re.fullmatch(r'v?\d+(?:\.\d+)*(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?', tag):
                raise ValueError('GitHub release did not include a valid version tag')
            version = tag.removeprefix('v')
            def parts(value):
                # Pad to three components so "2.0" and "2.0.0" compare equal;
                # a pre-release tag compares as its numeric hull, which is the
                # conservative answer for an update prompt.
                numbers = [int(n) for n in value.split('-')[0].split('+')[0].split('.')]
                return tuple((numbers + [0, 0, 0])[:max(3, len(numbers))])
            return {'current': __version__, 'latest': version, 'available': parts(version) > parts(__version__),
                    'url': 'https://github.com/88lin/facetmark/releases/latest'}
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, 'Cannot check GitHub releases right now; retry or open the downloads page') from None

    @app.get('/admin/extension-status', dependencies=deps)
    async def extension_status(request: Request):
        last_seen = request.app.state.fm.extension_seen_at
        return {'last_seen_at': last_seen,
                'recently_connected': bool(last_seen and time.time() - last_seen < 180)}

    @app.get("/bookmarks", dependencies=auth)
    async def bookmarks(
        request: Request,
        limit: int = Query(40, ge=1, le=200),
        offset: int = Query(0, ge=0),
        folder: str | None = None,
        tag: str | None = None,
        domain: str | None = None,
        session: int | None = None,
        q: str = Query("", max_length=4096),
        status: Literal["all", "pending", "done", "failed"] = "all",
        sort: Literal[
            "newest", "oldest", "title", "domain", "-title", "-domain",
            "url", "-url", "opened", "-opened", "relevance",
        ] = "newest",
    ):
        return browse(
            request.app.state.fm.conn,
            limit=limit,
            offset=offset,
            folder=folder,
            tag=tag,
            domain=domain,
            session=session,
            q=q, status=status, sort=sort,
        )

    @app.get("/bookmarks/facets", dependencies=auth)
    async def facets(request: Request):
        state = request.app.state.fm
        conn = state.conn
        # The workbench polls this every 4 s. The counts only move when the
        # library revision moves, so a revision-keyed memo removes three full
        # aggregate scans per poll on large collections.
        cached = getattr(facets, "cache", None)
        revision = admin.library_revision(conn)
        if cached and cached[0] == revision:
            return cached[1]
        result = {
            name: [
                dict(r)
                for r in conn.execute(
                    f"SELECT {col} AS value,count(*) AS count FROM bookmark WHERE {col}!='' "
                    f"GROUP BY {col} ORDER BY count DESC,{col} LIMIT 200"
                )
            ]
            for name, col in [("folders", "folder"), ("domains", "domain")]
        }
        result["tags"] = [
            dict(r)
            for r in conn.execute(
                "SELECT j.value,count(DISTINCT b.id) AS count FROM bookmark b,json_each(b.tags) j "
                "GROUP BY j.value ORDER BY count DESC,j.value LIMIT 200"
            )
        ]
        facets.cache = (revision, result)
        return result

    @app.get("/bookmarks/facets/{group}", dependencies=auth)
    async def facet_directory(
        request: Request,
        group: Literal["folders", "tags", "domains"],
        q: str = Query("", max_length=2048),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ):
        return browse_facets(request.app.state.fm.conn, group, q=q, limit=limit, offset=offset)

    @app.get("/bookmarks/folders/tree", dependencies=auth)
    async def folder_children(
        request: Request,
        parent: str = Query("", max_length=2048),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ):
        return browse_folder_children(request.app.state.fm.conn, parent=parent, limit=limit, offset=offset)

    @app.get("/bookmarks/folders/path", dependencies=auth)
    async def selected_folder_path(request: Request, folder: str = Query("", max_length=2048)):
        return folder_path(request.app.state.fm.conn, folder=folder)

    def sources(state):
        return [
            (
                hmac.new(
                    state.token.encode(), str(path.resolve()).encode(), hashlib.sha256
                ).hexdigest(),
                path,
                browser,
                profile,
            )
            for path, browser, profile in discover_bookmark_files()
        ]

    @app.get("/admin/import/sources", dependencies=deps)
    async def import_sources(request: Request):
        # Discovery lists names only. No bookmark content is read here.
        return {
            "sources": [
                {"id": sid, "browser": browser, "profile": profile}
                for sid, _, browser, profile in sources(request.app.state.fm)
            ]
        }

    @app.post("/admin/import/source", dependencies=deps)
    async def import_source(body: SourceRequest, request: Request):
        state = request.app.state.fm
        selected_source = next(
            (
                (path, browser, profile)
                for sid, path, browser, profile in sources(state)
                if hmac.compare_digest(sid, body.source_id)
            ),
            None,
        )
        if selected_source is None:
            raise HTTPException(404, "Source is no longer available; discover sources again")
        selected, browser, profile = selected_source
        try:
            with selected.open("rb") as stream:
                raw = stream.read(admin.MAX_UPLOAD_BYTES + 1)
        except OSError:
            raise HTTPException(
                409, "Cannot read the selected source; export HTML from the browser instead"
            ) from None
        if len(raw) > admin.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Source exceeds 64 MB; export a smaller library")
        async with state.lock:
            from .import_workflow import ensure_idle, import_bytes

            ensure_idle(state)
            return import_bytes(state.conn, raw, settings=state.settings, source="browser",
                                label=browser + " · " + profile, request_id=body.request_id)

    @app.get("/admin/setup-status", dependencies=deps)
    async def setup_status(request: Request):
        state = request.app.state.fm
        candidate = admin.draft_settings(state.settings, state.pending_settings)
        compatible = True
        try:
            validate_space(state.conn, candidate)
        except SchemaMismatch:
            compatible = False
        stats = service.library_stats(state.conn)
        return {
            "bookmarks": stats["bookmarks"],
            # total_changes sees this connection; data_version also sees jobs
            # and CLI writes committed through a different connection.
            "library_revision": f"{state.conn.total_changes}:"
                                f"{state.conn.execute('PRAGMA data_version').fetchone()[0]}",
            "stats": stats,
            "demo": candidate.use_mock_provider,
            "summary_language": candidate.summary_language,
            "pending_apply": bool(state.pending_settings),
            "vector_compatible": compatible,
            "has_vectors": bool(stats["vectors"] and sum(stats["vectors"]) > 0),
            "channels": {
                c: admin.connection_status(candidate, c, state.probe_results)
                for c in ("chat", "embed")
            },
        }

    @app.post("/admin/sessions/rebuild", dependencies=deps)
    async def rebuild_saving_sessions(request: Request):
        from .db import open_db
        from .edges import build_session_edges
        from .sessions import FALLBACK_EPS, build_sessions

        state = request.app.state.fm
        async with state.lock:
            if state.jobs.running or state.crawls.running or state.model_users or state.health_running:
                raise HTTPException(409, "Wait for active processing before organizing saving sessions")
            if any(not task.done() for task in state.chat_runs.values()):
                raise HTTPException(409, "Wait for active replies before organizing saving sessions")

            def organize():
                with contextlib.closing(open_db(state.settings.db_path)) as conn:
                    with conn:
                        conn.execute("BEGIN IMMEDIATE")
                        result = build_sessions(conn, eps=FALLBACK_EPS, commit=False)
                        conn.execute("DELETE FROM edge WHERE kind='session'")
                        build_session_edges(conn)
                    return result

            # Use a separate connection off the event loop. This is metadata
            # processing; it neither fetches pages nor calls a model.
            state.model_users += 1
            task = asyncio.create_task(asyncio.to_thread(organize))
            try:
                result = await asyncio.shield(task)
            except asyncio.CancelledError:
                await task  # Keep the write guard until SQLite has finished.
                raise
            finally:
                state.model_users -= 1
        return {"sessions": result.n_sessions, "assigned": result.n_assigned,
                "import_artifacts": result.n_import_artifact, "gap_minutes": result.eps // 60}

    @app.post("/admin/settings/apply", dependencies=deps)
    async def apply_settings(body: ApplyRequest, request: Request):
        state = request.app.state.fm
        async with state.lock:
            if state.jobs.running or state.crawls.running:
                raise HTTPException(409, "Stop the index job before applying settings")
            if state.model_users or state.health_running or any(not task.done() for task in state.chat_runs.values()):
                raise HTTPException(409, "Wait for active model requests, replies or link checks before applying settings")
            candidate = admin.draft_settings(state.settings, state.pending_settings)
            changed = space_id(candidate) != space_id(state.settings)
            try:
                validate_space(state.conn, candidate)
            except SchemaMismatch:
                changed = True
            rebuild = changed and vec_tables_exist(state.conn)
            if rebuild and not body.confirm_rebuild:
                raise HTTPException(
                    409,
                    "Confirm vector rebuild. A backup is made; bookmarks and page text are kept.",
                )
            if not candidate.use_mock_provider and not admin.matching_probe(candidate, "embed", state.probe_results):
                raise HTTPException(409, "Test the saved embedding settings before applying")
            backup = None
            if rebuild:
                backup = f"vectors-{int(time.time())}-{uuid.uuid4().hex[:6]}.db"
                directory = state.settings.data_dir / "backups"
                directory.mkdir(parents=True, exist_ok=True)
                with contextlib.closing(sqlite3.connect(directory / backup)) as dest:
                    state.conn.backup(dest)
                state.conn.execute("BEGIN IMMEDIATE")
                try:
                    for table in ("vec_content", "vec_intent"):
                        state.conn.execute(f"DROP TABLE IF EXISTS {table}")
                    state.conn.execute("DELETE FROM vec_content_meta")
                    state.conn.execute(
                        "DELETE FROM meta WHERE key IN ('embed_model','embed_dim','embedding_space')"
                    )
                    state.conn.execute(
                        "UPDATE intent_query SET kept=0,probe_rank=NULL,scored_at=NULL"
                    )
                    state.conn.execute("DELETE FROM edge WHERE kind='semantic'")
                    state.conn.commit()
                except Exception:
                    state.conn.rollback()
                    raise
            state.settings = candidate
            state.pending_settings.clear()
            if state._provider is not None:
                await state._provider.aclose()
                state._provider = None
            return {"applied": True, "rebuild_required": rebuild, "backup": backup}
