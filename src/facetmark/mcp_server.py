"""MCP server: thirteen tools and three resource shapes over the local index.

Why an agent-facing surface at all. A bookmark library is the one corpus an
assistant cannot get from the web: it is the set of pages *this person* decided
were worth keeping, in the order and grouping they kept them. Exposing it over
MCP means "what did I save about X" becomes answerable inside whatever the user
is already working in, without a round trip through a web UI.

Two rules the tool shapes enforce.

*Bounded payloads.* ``summary`` is 200 characters and ``snippet`` is 300,
clipped in :mod:`facetmark.service`. Twenty results must stay small enough to
paste into a context window without evicting the user's actual work.

*No silent deletion.* ``check_link_health`` reports; it never removes. Even a
twice-confirmed ``gone`` link stays in the library and stays searchable, with an
archive URL attached when one exists.

Every tool is ``async``. FastMCP may dispatch synchronous tools on a worker
thread, and this module holds a single SQLite connection, which is bound to the
thread that created it.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import wraps
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from pydantic import Field, ValidationError

from . import __version__, library, service, workbench
from . import health as healthmod
from .config import Settings, get_settings
from .db import open_db
from .edges import WEIGHTS as EDGE_WEIGHTS
from .providers import get_provider
from .search.pipeline import default_config

try:  # pragma: no cover - import shape differs across fastmcp majors
    from fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "fastmcp is required for the MCP server: pip install 'facetmark[all]'"
    ) from exc


INSTRUCTIONS = """\
facetmark indexes a personal bookmark library along four retrieval facets:
page content, the queries the page would answer, lexical text, and the saving
episode it belongs to.

Guidance:
* Start with `search_bookmarks`. Vague, memory-shaped queries work: "that thing
  I saved while setting up Docker" is a supported query form, not a fallback.
* Structured query syntax is supported in the same string: field filters
  (`domain:github.com`, `host:`, `url:`, `title:`, `text:`, `folder:`, `tag:`,
  `topic:`, `lang:`, `opened:10..`), negation (`-term`,
  `-domain:pinterest.com`), quoted phrases (`"exact words"`), alternation
  (`domain:(github.com|gitlab.com)`), wildcards (`domain:*.github.io`), date
  windows (`after:30d`, `before:2024-06-01`, `added:2024`,
  `added:2024-06..2024-09`, `added:>90d`) and ordering (`sort:date`,
  `sort:-date`, `sort:title`, `sort:domain`, `sort:opened`). A filter value
  that does not parse comes back in the response's `filters.ignored` rather
  than being applied or dropped silently.
* `synthesize` answers a question over the library and cites bookmark numbers
  per claim. Prefer it over stitching search results together yourself.
* `find_related` follows typed edges. `session` = saved in the same sitting,
  `supersession` = a newer version of the same thing (directional),
  `same_domain`, `anchor_sibling`, `semantic`.
* Link health is advisory. A `gone` verdict does not mean the bookmark was
  removed; nothing is ever removed.
* Organization tools (`list_taxonomy`, `update_bookmark`, `organize_bookmarks`,
  `manage_taxonomy`) let you curate large libraries safely. Call `list_taxonomy`
  first to inspect existing folders and tags before moving or tagging bookmarks.
  Organization tools never delete bookmarks.
"""


# ---------------------------------------------------------------------------
# context
# ---------------------------------------------------------------------------


@dataclass
class Ctx:
    settings: Settings | None
    conn: sqlite3.Connection | None
    _provider: Any = None
    state_getter: Callable[[], Any] | None = None
    owns_conn: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def provider(self):
        if self.state_getter is not None:
            return self.state_getter().provider
        if self._provider is None:
            self._provider = get_provider(self.settings)
        return self._provider

    @asynccontextmanager
    async def guard(self, *, writing: bool = False):
        state = self.state_getter() if self.state_getter is not None else None
        async with state.lock if state is not None else self.lock:
            if state is not None:
                # The root service owns this connection and provider. Refresh
                # the view only while holding its lock, so a settings change
                # cannot leave MCP using a stale client or privacy snapshot.
                self.settings, self.conn = state.settings, state.conn
                if writing and (state.jobs.running or (getattr(state, "crawls", None) and state.crawls.running)):
                    raise ValueError("Wait for the running index task before changing bookmarks or link health")
            yield

    async def aclose(self):
        if self.state_getter is not None:
            return
        if self._provider is not None:
            await self._provider.aclose()
            self._provider = None
        if self.owns_conn and self.conn is not None:
            self.conn.close()
            self.owns_conn = False


def build_context(settings: Settings | None = None,
                  conn: sqlite3.Connection | None = None) -> Ctx:
    st = settings or get_settings()
    st.ensure_dirs()
    return Ctx(settings=st, conn=conn if conn is not None else open_db(st.db_path), owns_conn=conn is None)


# ---------------------------------------------------------------------------
# server
# ---------------------------------------------------------------------------


def create_server(  # noqa: C901 - a tool table, not a branchy function
    settings: Settings | None = None, conn: sqlite3.Connection | None = None,
    *, context: Ctx | None = None,
) -> FastMCP:
    ctx = context or build_context(settings, conn)

    @asynccontextmanager
    async def lifespan(_server):
        try:
            yield
        finally:
            await ctx.aclose()

    mcp = FastMCP(name="facetmark", instructions=INSTRUCTIONS, version=__version__, lifespan=lifespan)

    def guarded(function):
        @wraps(function)
        async def run(*args, **kwargs):
            writing = function.__name__ in {
                "save_bookmark", "update_bookmark", "organize_bookmarks", "manage_taxonomy",
            } or (
                function.__name__ == "check_link_health" and kwargs.get("probe", False)
            )
            state = ctx.state_getter() if ctx.state_getter is not None else None
            network = function.__name__ == "synthesize" or (
                function.__name__ == "search_bookmarks" and not kwargs.get("quick", False)
            ) or (function.__name__ == "check_link_health" and kwargs.get("probe", False))
            if state is not None and hasattr(state, "model_operation") and network:
                return await function(*args, **kwargs)
            async with ctx.guard(writing=writing):
                return await function(*args, **kwargs)
        return run

    # ---- 1 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def search_bookmarks(
        query: Annotated[str, Field(description="Natural language, keywords, a "
                                    "memory fragment such as 'the CSS thing from "
                                    "around when I was learning Svelte', or "
                                    "structured syntax: domain:github.com, "
                                    "-pinterest, \"exact phrase\", tag:work, "
                                    "after:30d, sort:date.")],
        limit: Annotated[int, Field(ge=1, description="Hits per page. Clamped to "
                                    "the server's `max_page_size`; the response "
                                    "reports what was actually served.")] = 10,
        offset: Annotated[int, Field(ge=0, description="Skip this many hits. Use "
                                     "with `depth` from the previous response "
                                     "to page through results.")] = 0,
        depth: Annotated[int | None, Field(ge=1, description="Pin the candidate "
                                           "depth. Pass back the `depth` of the "
                                           "previous page so this one continues "
                                           "it rather than re-ranking.")] = None,
        quick: Annotated[bool, Field(description="Lexical-only. Milliseconds, no "
                                     "model call. Use when latency matters more "
                                     "than recall.")] = False,
        include_related: Annotated[bool, Field(description="Also return one-hop "
                                               "graph neighbours as a separate "
                                               "group.")] = True,
    ) -> dict:
        """Search the bookmark library across all four retrieval facets.

        Returns ranked hits with the facets that found each one, so you can tell
        a lexical match from an episodic one. `expanded` holds graph neighbours
        and is never interleaved with `hits`.

        The default of 10 is a context-window budget, not a recall ceiling: the
        payload carries snippets and per-facet provenance, so a large page is
        expensive to *read*. When `has_more` is true, ask for the next page with
        `offset` and the `depth` this response reported, rather than re-running
        the query at a bigger `limit`.

        An oversized `limit` is clamped rather than rejected, because an agent
        that spends a turn on a validation error has paid more for the mistake
        than the mistake was worth. The served window comes back as `limit` and
        `offset`, so a caller can always tell what it got.
        """
        if quick:
            resp = service.quick_search(
                ctx.conn, query, limit=limit, offset=offset, depth=depth,
                settings=ctx.settings,
            )
        elif ctx.state_getter is not None and hasattr(ctx.state_getter(), "model_operation"):
            async with ctx.state_getter().model_operation(needs_provider=False) as (conn, provider, configured):
                resp = await service.search(conn, query, limit=limit, offset=offset, depth=depth,
                    config=default_config(configured, provider), provider=provider, settings=configured,
                    expand_limit=8 if include_related else 0)
        else:
            resp = await service.search(
                ctx.conn, query, limit=limit, offset=offset, depth=depth,
                config=default_config(ctx.settings, ctx._provider),
                provider=ctx._provider, settings=ctx.settings,
                expand_limit=8 if include_related else 0,
            )
        out = resp.as_dict()
        if not include_related:
            out["expanded"] = []
        return out

    # ---- 2 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def get_bookmark(
        bookmark_id: int,
        include_body: Annotated[bool, Field(description="Include the full indexed "
                                            "page text. Can be long.")] = False,
    ) -> dict:
        """Full record for one bookmark: enrichment, saving session, link health.

        `health.status` is advisory and `in_graveyard` only means two confirmed
        failures a week apart; the bookmark is still in the library.
        """
        rec = service.bookmark_record(
            ctx.conn, bookmark_id, settings=ctx.settings, include_body=include_body
        )
        if rec is None:
            raise ValueError(f"no bookmark with id {bookmark_id}")
        return rec

    # ---- 3 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def list_sessions(
        limit: Annotated[int, Field(ge=1, le=200)] = 30,
        offset: Annotated[int, Field(ge=0)] = 0,
        min_size: Annotated[int, Field(ge=1, description="Skip sessions smaller "
                                       "than this.")] = 2,
    ) -> list[dict]:
        """Saving episodes, newest first.

        A session is a burst of bookmarks saved close together in time, found by
        clustering `date_added` with a gap threshold fitted to this library
        rather than a fixed constant.
        """
        return service.session_list(ctx.conn, limit=limit, offset=offset, min_size=min_size)

    # ---- 4 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def get_session(session_id: int) -> dict:
        """Everything saved in one episode, in the order it was saved.

        Useful for "what else was I looking at when I found this" -- the
        neighbours in a session are often the context that makes a bookmark
        make sense again.
        """
        rec = service.session_record(ctx.conn, session_id)
        if rec is None:
            raise ValueError(f"no session with id {session_id}")
        return rec

    # ---- 5 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def find_related(
        bookmark_id: int,
        kind: Annotated[str | None, Field(description="One of: session, semantic, "
                                          "supersession, same_domain, "
                                          "anchor_sibling. Omit for all kinds.")] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> list[dict]:
        """Typed neighbours of a bookmark.

        `supersession` is directional: an outgoing edge means this bookmark was
        superseded by the other one, i.e. the other one is the newer version.
        """
        try:
            return service.related_records(ctx.conn, bookmark_id, kind=kind, limit=limit)
        except ValueError as exc:
            raise ValueError(
                f"{exc}. Valid kinds: {', '.join(sorted(EDGE_WEIGHTS))}"
            ) from exc

    # ---- 6 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def synthesize(
        query: Annotated[str, Field(description="A question to answer using only "
                                    "what is in the library.")],
        limit: Annotated[int, Field(ge=1, le=20,
                                    description="How many bookmarks to read.")] = 8,
    ) -> dict:
        """Answer a question from the library, with a source per claim.

        Returns `{claims, sources, gaps}`. Each claim cites the numbered sources
        it came from; a claim that cites nothing is dropped rather than shown.
        `gaps` names what the library does not cover, including facets that
        returned nothing and sources with no indexed text. `degraded: true`
        means the model was unavailable and the claims are raw excerpts.
        """
        if ctx.state_getter is not None and hasattr(ctx.state_getter(), "model_operation"):
            async with ctx.state_getter().model_operation(needs_provider=False) as (conn, provider, configured):
                out = await service.synthesize(conn, query, limit=limit, provider=provider, settings=configured)
        else:
            out = await service.synthesize(
                ctx.conn, query, limit=limit, provider=ctx._provider, settings=ctx.settings
            )
        return out.as_dict()

    # ---- 7 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def suggest_from_context(
        text: Annotated[str, Field(description="A paragraph the user is writing, "
                                   "or the current working context.")],
        limit: Annotated[int, Field(ge=1, le=30)] = 8,
    ) -> dict:
        """Surface bookmarks relevant to a block of text, with no model call.

        Lexical only and synchronous, because this is meant to be safe to call
        repeatedly while someone types. The text is never embedded or sent
        anywhere.
        """
        return service.suggest_from_context(ctx.conn, text, limit=limit)

    # ---- 8 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def check_link_health(
        bookmark_ids: Annotated[list[int] | None,
                                Field(description="Specific bookmarks. Omit to "
                                      "check whatever is due.")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 25,
        probe: Annotated[bool, Field(description="Make network requests. False "
                                     "returns only what is already recorded.")] = False,
    ) -> dict:
        """Report which links still work. Never deletes or hides anything.

        With `probe=false` this is a pure read of stored verdicts. With
        `probe=true` it fetches: a ranged GET locally, then, only for failures,
        DNS-over-HTTPS, the Wayback Machine and a reader proxy to distinguish
        "dead" from "blocked from here". A `gone` verdict needs two
        high-confidence failures at least seven days apart.
        """
        if not probe:
            if bookmark_ids:
                states = [
                    healthmod.state_of(ctx.conn, i, settings=ctx.settings).as_dict()
                    for i in bookmark_ids
                ]
            else:
                due = healthmod.due_for_check(ctx.conn, limit=limit)
                states = [
                    healthmod.state_of(ctx.conn, r["id"], settings=ctx.settings).as_dict()
                    for r in due
                ]
            return {"probed": False, "summary": healthmod.summary(ctx.conn),
                    "states": states}
        state = ctx.state_getter() if ctx.state_getter is not None else None
        if state is not None and hasattr(state, "check_links"):
            rep = await state.check_links(ids=bookmark_ids, limit=limit)
            return {"probed": True, **rep.as_dict(), "summary": healthmod.summary(state.conn)}
        rep = await healthmod.check_bookmarks(ctx.conn, ids=bookmark_ids, limit=limit, settings=ctx.settings)
        ctx.conn.commit()
        return {"probed": True, **rep.as_dict(), "summary": healthmod.summary(ctx.conn)}

    # ---- 9 ----------------------------------------------------------------
    @mcp.tool
    @guarded
    async def save_bookmark(
        url: str,
        title: str = "",
        folder: Annotated[str, Field(description="Display path. Stored verbatim; "
                                     "never split on '/'.")] = "",
        tags: Annotated[list[str] | None, Field(description="User tags, stored verbatim. "
                                         "Searchable as free text and exactly "
                                         "via `tag:...` in queries.")] = None,
    ) -> dict:
        """Add a URL to the facetmark index.

        This does not touch the browser's own bookmarks. facetmark reads the
        browser's export and never writes back to it, so uninstalling it cannot
        damage anything you had before.

        The new row is searchable immediately by title. Content fetching,
        enrichment and vectors happen on the next index run.
        """
        return service.save_bookmark(
            ctx.conn, url, title=title, folder=folder, tags=tags or (),
            settings=ctx.settings,
        )

    # ---- 10 ---------------------------------------------------------------
    @mcp.tool
    @guarded
    async def list_taxonomy(
        group: Annotated[Literal["folders", "tags", "domains"],
                         Field(description="Which taxonomy facet to inspect: "
                               "folders, tags, or domains.")] = "folders",
        q: Annotated[str, Field(description="Optional substring filter over "
                                "folder, tag, or domain names.")] = "",
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict:
        """List existing folders, tags, or domains with bookmark counts.

        Call this before organizing bookmarks so you can reuse existing folder
        paths and tag conventions instead of inventing duplicate categories.
        """
        return workbench.browse_facets(ctx.conn, group, q=q, limit=limit, offset=offset)

    # ---- 11 ---------------------------------------------------------------
    @mcp.tool
    @guarded
    async def update_bookmark(
        bookmark_id: Annotated[int, Field(ge=1)],
        title: Annotated[str | None, Field(description="New bookmark title. "
                                           "Omit to keep unchanged.")] = None,
        folder: Annotated[str | None, Field(description="Target folder path "
                                            "(use '' to unfile). Omit to keep unchanged.")] = None,
        tags: Annotated[list[str] | None, Field(description="Complete replacement tag list "
                                                "(use [] to clear). Omit to keep unchanged.")] = None,
    ) -> dict:
        """Update a single bookmark's title, folder, or tags without deleting it.

        Omitted fields stay untouched. Changing folder or tags preserves existing
        summaries and fetched content; changing title retires stale derived text.
        """
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if folder is not None:
            payload["folder"] = folder
        if tags is not None:
            payload["tags"] = tags
        try:
            body = library.EditBookmark(**payload)
            result = library.update_bookmark(ctx.conn, bookmark_id, body, settings=ctx.settings)
            ctx.conn.commit()
            return result
        except HTTPException as exc:
            raise ValueError(str(exc.detail)) from exc
        except ValidationError as exc:
            raise ValueError(exc.errors()[0]["msg"]) from exc

    # ---- 12 ---------------------------------------------------------------
    @mcp.tool
    @guarded
    async def organize_bookmarks(
        bookmark_ids: Annotated[list[int], Field(min_length=1, max_length=library.MAX_IDS,
                                                 description="Bookmark IDs to organize (up to 1000).")],
        action: Annotated[Literal["move", "tag-add", "tag-remove"],
                          Field(description="Batch organization action: move to a folder, "
                                "add tags, or remove tags. Never deletes bookmarks.")],
        folder: Annotated[str | None, Field(description="Destination folder when action='move' "
                                            "(use '' to unfile).")] = None,
        tags: Annotated[list[str] | None, Field(description="Tags to add or remove when "
                                                "action is 'tag-add' or 'tag-remove'.")] = None,
    ) -> dict:
        """Batch-organize bookmarks by moving them to a folder or adding/removing tags.

        Designed for curating large libraries safely. Preserves summaries and
        reading notes, updates the lexical index, and never deletes bookmarks.
        """
        try:
            body = library.BulkRequest(ids=bookmark_ids, action=action, folder=folder, tags=tags)
            result = library.bulk_edit(ctx.conn, body, settings=ctx.settings)
            ctx.conn.commit()
            return result
        except HTTPException as exc:
            raise ValueError(str(exc.detail)) from exc
        except ValidationError as exc:
            raise ValueError(exc.errors()[0]["msg"]) from exc

    # ---- 13 ---------------------------------------------------------------
    @mcp.tool
    @guarded
    async def manage_taxonomy(
        kind: Annotated[Literal["folder", "tag"],
                        Field(description="Whether to edit a folder or a tag.")],
        action: Annotated[Literal["rename", "delete"],
                          Field(description="Rename/merge into `new_name`, or remove the "
                                "folder/tag from bookmarks (bookmarks themselves are kept).")],
        name: Annotated[str, Field(min_length=1, description="Existing folder or tag name.")],
        new_name: Annotated[str | None, Field(description="Target name when action='rename'. "
                                              "Renaming to an existing name merges them.")] = None,
    ) -> dict:
        """Rename, merge, or clear a folder or tag across the entire bookmark library.

        Removing a folder moves its bookmarks to unfiled; removing a tag strips
        that tag from matching bookmarks. Bookmarks are never deleted.
        """
        try:
            body = library.TaxonomyRequest(kind=kind, action=action, name=name, new_name=new_name)
            result = library.edit_taxonomy(ctx.conn, body, settings=ctx.settings)
            ctx.conn.commit()
            return result
        except HTTPException as exc:
            raise ValueError(str(exc.detail)) from exc
        except ValidationError as exc:
            raise ValueError(exc.errors()[0]["msg"]) from exc

    # ---- resources --------------------------------------------------------

    @mcp.resource("bookmark://{bookmark_id}", mime_type="application/json")
    @guarded
    async def bookmark_resource(bookmark_id: str) -> dict:
        """A single bookmark record, addressable as a resource."""
        try:
            bid = int(bookmark_id)
        except ValueError as exc:
            raise ValueError(f"invalid bookmark id: {bookmark_id!r}") from exc
        rec = service.bookmark_record(ctx.conn, bid, settings=ctx.settings)
        if rec is None:
            raise ValueError(f"no bookmark with id {bookmark_id}")
        return rec

    @mcp.resource("session://{session_id}", mime_type="application/json")
    @guarded
    async def session_resource(session_id: str) -> dict:
        """One saving episode with its members."""
        try:
            sid = int(session_id)
        except ValueError as exc:
            raise ValueError(f"invalid session id: {session_id!r}") from exc
        rec = service.session_record(ctx.conn, sid)
        if rec is None:
            raise ValueError(f"no session with id {session_id}")
        return rec

    @mcp.resource("facetmark://stats", mime_type="application/json")
    @guarded
    async def stats_resource() -> dict:
        """Index size, coverage and link-health totals."""
        return service.library_stats(ctx.conn)

    mcp.facetmark_ctx = ctx  # type: ignore[attr-defined]
    return mcp


def main(settings: Settings | None = None) -> None:  # pragma: no cover - runtime
    create_server(settings).run()


if __name__ == "__main__":  # pragma: no cover
    main()
