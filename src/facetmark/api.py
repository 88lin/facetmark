"""Local HTTP service. The browser extension's only counterparty.

Three things about this file are load-bearing.

**Bind address.** 127.0.0.1 by default, and refusing to serve on 0.0.0.0 without
an explicit opt-in. The index contains the user's entire browsing interest
graph; it is not a thing to expose on a LAN by accident.

**Token, not origin.** Every route except ``/`` and ``/health`` requires a
bearer token minted on first run into a file in the data directory. Loopback is
not an authorisation boundary -- any local process, and via Chrome's Local
Network Access story any web page the user visits, can send requests to
127.0.0.1. Origin checks do not help because a non-browser client sets whatever
origin it likes.

**Page capture.** The service reads public pages over HTTP and can render
JavaScript in an isolated browser. The paired extension can additionally
deliver visible text through ``/queue/complete`` or ``/bookmark/source``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as ApiPath
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import __version__, admin, client_operations, processing, service
from . import health as healthmod
from .bridges import karakeep as kkbridge
from .collection import CollectionFilters
from .config import Settings, get_settings
from .db import SchemaMismatch, open_db
from .fetch import store as fetchstore
from .privacy import refresh_privacy
from .providers import get_provider
from .search.pipeline import ALL_CONFIGS, default_config
from .search.querylang import parse_query
from .search_context import add_match_context
from .web import BUNDLE_DIR, INDEX_HTML, STATIC_DIR

#: Chrome extension pages and service workers send this scheme.
_EXT_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://", "safari-web-extension://")

PUBLIC_PATHS = frozenset({
    "/", "/health", "/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc",
    # The web UI. `/app` is a static document and `/app/boot` hands the page
    # its token, gated on loopback rather than on the token it does not have
    # yet. See `_pairing_gate`.
    "/app", "/app/boot",
})

#: Host header values that mean "this browser is talking to its own machine".
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: Peer addresses that mean the same thing at the TCP layer.
_LOOPBACK_PEERS = frozenset({"127.0.0.1", "::1"})


# ---------------------------------------------------------------------------
# app state
# ---------------------------------------------------------------------------


class AppState:
    """One SQLite connection, one lock, one provider.

    SQLite connections are not safe to share across threads without care, and
    the write paths here (queue leases, interaction logging) are short. A single
    connection guarded by an asyncio lock is simpler and, at one user and a few
    thousand rows, indistinguishable in speed from a pool.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_dirs()
        self.conn: sqlite3.Connection = open_db(self.settings.db_path, same_thread=False)
        refresh_privacy(self.conn, self.settings)
        self.conn.commit()
        self.pending_settings: dict[str, Any] = {}
        self.lock = asyncio.Lock()
        self.source_available = asyncio.Event()
        #: At most one index run, on its own connection. See `facetmark.admin`.
        self.jobs = admin.JobRunner(self.settings.data_dir)
        from .crawl_jobs import CrawlRunner
        self.crawls = CrawlRunner(self.settings.data_dir)
        self.probe_results: dict[str, dict] = admin.load_probes(self.settings.data_dir)
        self.token = service.pairing_token(self.settings)
        self.started_at = int(time.time())
        self._provider = None
        self.model_users = 0
        self.health_running = False
        from .health_runs import HealthRuns
        self.health_runs = HealthRuns(self)
        self.extension_seen_at: int | None = None
        self.chat_runs: dict[str, asyncio.Task] = {}
        self.chat_requests: dict[str, str] = {}
        self.chat_cancellations: dict[tuple[str, str], float] = {}
        # An interrupted assistant reply must be retryable after service restart.
        self.conn.execute("UPDATE chat_message SET status='cancelled' WHERE status='pending'")
        self.conn.execute("UPDATE import_run SET state='interrupted',"
                          "error=CASE WHEN error='' THEN 'Previous site import interrupted; saved pages remain available.' "
                          "ELSE error END WHERE source='site' AND state='running'")
        self.conn.commit()

    @property
    def provider(self):
        if self._provider is None:
            self._provider = get_provider(self.settings)
        return self._provider

    @asynccontextmanager
    async def model_operation(self, *, writing: bool = False, needs_provider: bool = True):
        # Keep the client alive and its settings stable, without holding the
        # root metadata lock across a remote response or a rate-limit wait.
        async with self.lock:
            if writing and (self.jobs.running or self.crawls.running):
                raise HTTPException(409, "Wait for the processing task before updating the index")
            settings = self.settings.model_copy(deep=True)
            provider = self.provider if needs_provider else self._provider
            self.model_users += 1
        conn = None
        try:
            conn = open_db(settings.db_path, same_thread=False)
            if writing:
                conn.isolation_level = None
            yield conn, provider, settings
        finally:
            if conn is not None:
                conn.close()
            async with self.lock:
                self.model_users -= 1

    async def check_links(self, *, ids=None, limit=50):
        async with self.lock:
            if self.health_running or self.jobs.running or self.crawls.running:
                raise HTTPException(409, "Wait for the current check or processing task")
            self.health_running = True
            settings = self.settings.model_copy(deep=True)
        try:
            return await healthmod.check_bookmarks(self.conn, ids=ids, limit=limit,
                                                  settings=settings, persist_lock=self.lock)
        finally:
            async with self.lock:
                self.health_running = False

    def close(self) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover
            self.conn.close()


def get_state(request: Request) -> AppState:
    return request.app.state.fm


class _BundleStaticFiles(StaticFiles):
    """Serve the React build, or the legacy assets, without freezing the choice.

    ``StaticFiles`` resolves its directories once at construction. The bundle
    can appear later (a dev server writing into the package, a wheel upgrade in
    place), and when it does the old mount keeps serving the previous
    directory -- which is how a fresh build turns into a blank page with 404s
    for its hashed assets. Re-resolving on each lookup is cheap: two ``is_dir``
    calls. Path traversal is still rejected by the parent implementation.
    """

    def lookup_path(self, path: str) -> tuple[str, Any]:
        bundle = BUNDLE_DIR / "static"
        self.all_directories = [bundle if bundle.is_dir() else STATIC_DIR]
        return super().lookup_path(path)


def require_token(request: Request) -> None:
    state: AppState = request.app.state.fm
    if not state.token:  # pragma: no cover - token is always minted
        return
    header = request.headers.get("authorization", "")
    supplied = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not supplied:
        supplied = request.headers.get("x-facetmark-token", "").strip()
    if not hmac.compare_digest(supplied, state.token):
        raise HTTPException(status_code=401, detail="bad or missing pairing token")
    if request.headers.get('x-facetmark-client') == 'extension':
        state.extension_seen_at = int(time.time())


def _pairing_gate(request: Request) -> str:
    """``""`` when this caller may be handed the pairing token, else a reason.

    Two conditions, and the second one is the interesting one.

    The TCP peer must be loopback. That is necessary and nowhere near
    sufficient: under DNS rebinding the peer *is* loopback, because the request
    comes from the victim's own browser. An attacker publishes
    ``evil.example`` with a short TTL, gets the user to load a page, re-answers
    the next lookup with ``127.0.0.1``, and now their JavaScript is issuing
    same-origin requests to this server from a real local socket.

    What the attacker cannot forge is the ``Host`` header: the browser sends
    the name the user's page was loaded from, so a rebound request arrives
    carrying ``evil.example``. Requiring that header to be a loopback literal
    is therefore the check that actually holds, and refusing to hand out the
    token leaves the attacker facing the same 401 as any other unauthenticated
    caller.

    Deliberately scoped to ``/app/boot`` rather than applied globally. Every
    other route already requires the token, so a global ``Host`` allowlist
    would buy no security while breaking anyone who binds a LAN address on
    purpose -- which the CLI already warns about and permits.
    """
    peer = (request.client.host if request.client else "") or ""
    if peer not in _LOOPBACK_PEERS:
        return "peer_not_loopback"
    # `url.hostname` is the Host header with the port stripped and IPv6
    # brackets removed, falling back to the ASGI `server` tuple when the header
    # is absent -- so a missing Host fails closed rather than open.
    if (request.url.hostname or "").lower() not in _LOOPBACK_HOSTS:
        return "host_not_loopback"
    # Chrome strips Origin on host-permissioned extension fetches and marks them
    # Sec-Fetch-Site: none, while the response remains readable to the extension.
    # Fetch Metadata headers themselves are set by the browser network stack and
    # cannot be removed by script; only a same-origin workbench fetch carries
    # Sec-Fetch-Site: same-origin. Non-browser local clients send neither header
    # (and can read the token file on disk directly under the threat model).
    fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    fetch_mode = request.headers.get("sec-fetch-mode", "").strip().lower()
    if (fetch_site or fetch_mode) and fetch_site != "same-origin":
        return "cross_origin"
    origin = request.headers.get("origin", "").strip().rstrip("/")
    if origin:
        expected = f"{request.url.scheme}://{request.headers.get('host', '')}".rstrip("/").lower()
        if origin.lower() != expected:
            return "cross_origin"
    return ""


# ---------------------------------------------------------------------------
# request models
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    """``limit``/``offset``/``depth`` carry no static upper bound on purpose.

    They are clamped in one place -- ``resolve_page``, against
    ``max_page_size`` and ``max_candidate_depth`` -- and the response reports
    the values actually served. A second ceiling here would be a limit hidden
    in a file the operator does not edit: raising ``max_page_size`` in ``.env``
    would appear to do nothing. Oversized values cost nothing, since clamping
    happens before any query runs.
    """

    q: str
    limit: int = Field(default=20, ge=1)
    offset: int = Field(default=0, ge=0)
    #: Pin the per-facet candidate depth. Echo back ``depth`` from the previous
    #: page to guarantee that this page continues it; omit it and the depth is
    #: derived from the window.
    depth: int | None = Field(default=None, ge=1)
    config: str = "full"
    filters: CollectionFilters | None = None
    assist: bool = False
    expand: int = Field(default=8, ge=0, le=50)
    with_match: bool = True


class CompleteRequest(BaseModel):
    bookmark_id: int
    body: str = Field(default="", max_length=250_000)
    title: str = ""
    final_url: str = ""
    error: str = ""
    lease_id: str | None = Field(default=None, strict=True, min_length=1, max_length=128)
    source_url: str = ""
    request_id: str | None = Field(default=None, strict=True, min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")


class ReleaseLease(BaseModel):
    bookmark_id: int = Field(gt=0)
    lease_id: str = Field(strict=True, min_length=1, max_length=128)


class ReleaseRequest(BaseModel):
    items: list[ReleaseLease] = Field(max_length=10)


class SaveRequest(BaseModel):
    reason: str = Field(default="", strict=True, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value):
        from .reading_notes import clean_reason
        return clean_reason(value)

    url: str
    title: str = ""
    folder: str = ""
    #: Optional user tags. Stored on the bookmark (JSON array), indexed as
    #: free text, and queryable exactly via ``tag:`` in the search box.
    tags: list[str] = Field(default_factory=list)
    date_added: int | None = None
    request_id: str | None = Field(default=None, strict=True, min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")
    source_text: str | None = Field(default=None, strict=True, max_length=200_000)

    @field_validator("source_text")
    @classmethod
    def readable_source(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("Source text must be nonempty and cannot contain NUL")
        return value


class OpenRequest(BaseModel):
    bookmark_id: int
    query: str = ""


class SuggestRequest(BaseModel):
    text: str
    limit: int = Field(default=8, ge=1, le=50)


class SuggestQueryRequest(BaseModel):
    """The token being typed, not the whole query box.

    The frontend keeps the surrounding words to itself and sends only the token
    the cursor is in; the reply's ``insert`` replaces that token.
    """

    text: str = ""
    limit: int = Field(default=8, ge=1, le=25)


class SynthesizeRequest(BaseModel):
    q: str
    limit: int = Field(default=8, ge=1, le=20)
    bookmark_ids: list[Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]] | None = Field(default=None, max_length=20)


class KarakeepAddRequest(BaseModel):
    """``addDocuments``. ``embed`` is escapable so a bulk backfill can defer it."""

    documents: list[dict]
    embed: bool = True


class KarakeepDeleteRequest(BaseModel):
    ids: list[str]
    userId: str | None = Field(default=None, pattern=r"\S")


class KarakeepDeleteUserRequest(BaseModel):
    userId: str = Field(pattern=r"\S")


class KarakeepSearchRequest(BaseModel):
    """The plugin translates the Karakeep user scope to an equality filter."""

    query: str = ""
    filter: list[dict] = Field(default_factory=list)
    limit: int = Field(default=20, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    sort: list[dict] = Field(default_factory=list)
    config: str = "full"


class HealthCheckRequest(BaseModel):
    ids: list[int] | None = None
    limit: int = Field(default=50, ge=1, le=1000)
    request_id: str | None = Field(default=None, strict=True, min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")
    expected_library: str | None = Field(default=None, strict=True, pattern=r"^[a-f0-9]{64}$")

    @field_validator("request_id")
    @classmethod
    def original_id(cls, value):
        if value == "current":
            raise ValueError("Choose a distinct original link check ID; current is a status route")
        return value


# ---------------------------------------------------------------------------
# app factory
# ---------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.fm = AppState(settings)
        from . import chat, library_sync

        sync_task = asyncio.create_task(library_sync.poll(app.state.fm))
        summary_task = asyncio.create_task(admin.continue_captured_summaries(app.state.fm))
        try:
            async with app.state.mcp_bridge.lifespan():
                yield
        finally:
            sync_task.cancel()
            summary_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sync_task
            with contextlib.suppress(asyncio.CancelledError):
                await summary_task
            await chat.shutdown(app.state.fm)
            await app.state.fm.health_runs.shutdown()
            await app.state.fm.crawls.shutdown()
            await app.state.fm.jobs.shutdown()
            if app.state.fm._provider is not None:
                await app.state.fm._provider.aclose()
            app.state.fm.close()

    app = FastAPI(
        title="facetmark",
        version=__version__,
        summary="Local bookmark retrieval service.",
        lifespan=lifespan,
    )

    # The extension's service worker is exempt from most CORS restrictions, but
    # the options page is a normal document and is not. Allowing extension
    # origins only keeps ordinary web pages out even before the token check.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(chrome|moz|safari-web)-extension://.*$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["authorization", "content-type", "x-facetmark-token", "x-facetmark-client"],
    )

    _register(app)
    return app


def _register(app: FastAPI) -> None:  # noqa: C901 - a route table, not a branchy function
    auth = [Depends(require_token)]

    @app.get("/")
    async def root(state: AppState = Depends(get_state)) -> dict:
        """Unauthenticated liveness probe. Deliberately reveals nothing."""
        return {"service": "facetmark", "version": __version__, "ok": True}

    @app.get("/health")
    async def service_health(state: AppState = Depends(get_state)) -> dict:
        n = state.conn.execute("SELECT COUNT(*) FROM bookmark").fetchone()[0]
        return {
            "ok": True,
            "version": __version__,
            "uptime_s": int(time.time()) - state.started_at,
            "bookmarks": int(n),
            "provider": "mock" if state.settings.use_mock_provider else "openai-compatible",
        }

    @app.get("/stats", dependencies=auth)
    async def stats(state: AppState = Depends(get_state)) -> dict:
        return service.library_stats(state.conn)

    # ---------------- write routes for the web UI ----------------
    # Import, index and settings. Token-gated like everything else, plus a hard
    # loopback check and an off switch. See `facetmark.admin`.
    admin.register(app, auth)
    from . import chat, import_workflow, library, library_sync, mcp_http, workbench

    library.register(app, auth)
    import_workflow.register(app, auth)
    library_sync.register(app, auth)
    workbench.register(app, auth)
    chat.register(app, auth)
    mcp_http.register(app, auth)
    from . import crawl_jobs
    crawl_jobs.register(app, auth)

    # ---------------- web UI ----------------
    # Three unauthenticated routes. Two serve bytes off disk; the third is the
    # only place in the service that will ever disclose the pairing token.

    @app.get("/app", include_in_schema=False)
    async def web_app() -> FileResponse:
        """The UI shell, served verbatim.

        Nothing is substituted into this document. Templating the token in
        would mean escaping a secret into an HTML context correctly forever --
        one ``</script>`` in the wrong place and the page is an injection
        primitive. Fetching it from ``/app/boot`` instead keeps the secret in a
        JSON body, where the escaping rules are the parser's problem, and it
        keeps this file cacheable.
        """
        if not INDEX_HTML.is_file():  # pragma: no cover - a broken install
            raise HTTPException(503, "web assets missing from this installation")
        return FileResponse(BUNDLE_DIR / 'index.html' if (BUNDLE_DIR / 'index.html').is_file() else INDEX_HTML,
                            media_type="text/html; charset=utf-8")

    @app.get("/app/boot", include_in_schema=False)
    async def web_boot(request: Request, state: AppState = Depends(get_state)) -> JSONResponse:
        """Hand a same-machine browser its pairing token, or explain why not."""
        reason = _pairing_gate(request)
        body = {
            "version": __version__,
            "paired": not reason,
            "token": "" if reason else state.token,
            "reason": reason,
        }
        # Caches and history restores are not places for a bearer token.
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    # `check_dir=False`: a broken install should 404 one asset, not refuse to
    # start the service the extension depends on. The React build can also land
    # after the service is already running (Vite writes into the package while
    # `facetmark serve` holds it open), so resolve the directory per request
    # rather than freezing whichever one existed at import time.
    app.mount(
        "/app/static",
        _BundleStaticFiles(check_dir=False),
        name="facetmark-web",
    )

    # ---------------- search ----------------

    @app.get("/quick", dependencies=auth)
    async def quick(
        q: str,
        limit: int = Query(default=20, ge=1),
        offset: int = Query(default=0, ge=0),
        depth: int | None = Query(default=None, ge=1),
        filters: CollectionFilters = Depends(),
        with_match: bool = False,
        state: AppState = Depends(get_state),
    ) -> dict:
        """First paint. Lexical only, no model call, no await on anything."""
        result = service.quick_search(
            state.conn, q, limit=limit, offset=offset, depth=depth,
            settings=state.settings, exact_filters=filters.search_filters(),
        ).as_dict()
        if with_match:
            add_match_context(state.conn, result["hits"], parse_query(q))
        return result

    @app.post("/search", dependencies=auth)
    async def full_search(req: SearchRequest, state: AppState = Depends(get_state)) -> dict:
        async with state.model_operation(needs_provider=False) as (conn, provider, settings):
            cfg = (default_config(settings, provider) if req.config in ("", "full") else ALL_CONFIGS.get(req.config))
            if cfg is None:
                raise HTTPException(400, f"unknown config {req.config!r}")
            resp = await service.search(
                conn, req.q, limit=req.limit, offset=req.offset,
                depth=req.depth, config=cfg,
                provider=provider, settings=settings,
                assist=req.assist, expand_limit=req.expand,
                exact_filters=req.filters.search_filters() if req.filters else (),
            )
            result = resp.as_dict()
            if req.with_match:
                add_match_context(conn, result["hits"], parse_query(req.q))
            return result

    @app.post("/suggest", dependencies=auth)
    async def suggest(req: SuggestRequest, state: AppState = Depends(get_state)) -> dict:
        return service.suggest_from_context(state.conn, req.text, limit=req.limit)

    @app.post("/synthesize", dependencies=auth)
    async def synthesize(req: SynthesizeRequest, state: AppState = Depends(get_state)) -> dict:
        async with state.model_operation(needs_provider=False) as (conn, provider, settings):
            out = await service.synthesize(
                conn, req.q, limit=req.limit,
                provider=provider, settings=settings, bookmark_ids=req.bookmark_ids,
            )
        return out.as_dict()

    # ---------------- records ----------------

    @app.get("/bookmark/{bookmark_id}", dependencies=auth)
    async def get_bookmark(
        bookmark_id: int, body: bool = False, state: AppState = Depends(get_state)
    ) -> dict:
        rec = service.bookmark_record(
            state.conn, bookmark_id, settings=state.settings, include_body=body
        )
        if rec is None:
            raise HTTPException(404, "no such bookmark")
        return rec

    @app.get("/bookmark/{bookmark_id}/related", dependencies=auth)
    async def get_related(
        bookmark_id: int,
        kind: str | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        state: AppState = Depends(get_state),
    ) -> list[dict]:
        try:
            return service.related_records(state.conn, bookmark_id, kind=kind, limit=limit)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/sessions", dependencies=auth)
    async def list_sessions(
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        min_size: int = Query(default=2, ge=1),
        state: AppState = Depends(get_state),
    ) -> list[dict]:
        return service.session_list(state.conn, limit=limit, offset=offset, min_size=min_size)

    @app.get("/timeline", dependencies=auth)
    async def get_timeline(
        months: int = Query(default=12, ge=1, le=60),
        state: AppState = Depends(get_state),
    ) -> dict:
        """Save-activity buckets: the last week by day, older months by month.

        Ported from hister's history timeline. Read-only, one scan of the
        ``date_added`` column -- cheap enough that the UI can ask on every
        visit to the library view.
        """
        return service.timeline(state.conn, months=months)

    @app.post("/suggest/query", dependencies=auth)
    async def suggest_query(
        req: SuggestQueryRequest, state: AppState = Depends(get_state)
    ) -> dict:
        """Complete the query language: field names, values, sort directives.

        Distinct from ``/suggest``, which completes *documents* from text the
        reader is typing. This one completes *syntax*: ``dom`` offers
        ``domain:``, ``domain:git`` offers the domains in this library that
        start with ``git``. The values come from this database -- the point of
        a value suggestion is that it is a value that exists here.
        """
        return service.suggest_query_syntax(state.conn, req.text, limit=req.limit)

    @app.get("/session/{session_id}", dependencies=auth)
    async def get_session(session_id: int, state: AppState = Depends(get_state)) -> dict:
        rec = service.session_record(state.conn, session_id)
        if rec is None:
            raise HTTPException(404, "no such session")
        return rec

    # ---------------- writes ----------------

    @app.post("/bookmark/annotated", dependencies=auth)
    @app.post("/bookmark/source", dependencies=auth)
    @app.post("/bookmark", dependencies=auth)
    async def save(req: SaveRequest, state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            try:
                excluded = {"request_id"}
                if not req.reason:
                    excluded.add("reason")
                if req.source_text is None:
                    excluded.add("source_text")
                digest = client_operations.fingerprint("save", req.model_dump(exclude=excluded))
                with client_operations.transaction(state.conn):
                    if saved := client_operations.receipt(state.conn, req.request_id, digest=digest):
                        return saved["result"]
                    if state.jobs.running or state.crawls.running:
                        raise HTTPException(409, "Wait for the running task before changing bookmarks")
                    result = service.save_bookmark(
                        state.conn, req.url, title=req.title, folder=req.folder,
                        tags=req.tags, date_added=req.date_added, settings=state.settings, commit=False,
                    )
                    if req.source_text is not None:
                        bid = result["bookmark_id"]
                        library.store_provided_source(state.conn, bid, req.source_text, url=result["url"],
                                                      extractor="extension", channel="b")
                        processing.source_received(state, bid)
                        record = service.bookmark_record(state.conn, bid, settings=state.settings)
                        assert record is not None
                        result = {**record, "created": result["created"], "source_saved": True}
                    if req.reason:
                        from .reading_notes import append_reason
                        append_reason(state.conn, result["bookmark_id"], req.reason)
                        result["reason_saved"] = True
                    client_operations.accept(state.conn, req.request_id, action="save", digest=digest, result=result)
                    return result
            except client_operations.ClientOperationConflict as error:
                raise HTTPException(409, str(error)) from error

    @app.get("/client/operations/{request_id}", dependencies=auth)
    async def client_receipt(request_id: str = ApiPath(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$"),
                             state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            saved = client_operations.receipt(state.conn, request_id)
            if saved is None:
                raise HTTPException(404, "No accepted browser operation has this request ID")
            return saved

    @app.post("/open", dependencies=auth)
    async def opened(req: OpenRequest, state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            if not service.record_open(state.conn, req.bookmark_id, query=req.query):
                raise HTTPException(404, "no such bookmark")
        return {"ok": True}

    # ---------------- channel B ----------------

    @app.get("/queue/next", dependencies=auth)
    async def queue_next(
        n: int = Query(default=3, ge=1, le=10), state: AppState = Depends(get_state)
    ) -> dict:
        """Lease up to ``n`` URLs for the extension to open in a background tab.

        Capped at 10 on purpose. The extension opens real tabs; handing it a
        hundred at once would make the browser unusable, and the user has to be
        able to watch this happen and stop it.
        """
        async with state.lock:
            running = state.jobs.job if state.jobs.running else None
            if state.crawls.running or (running and running.mode != "summarize"):
                return {"items": [], "queue": fetchstore.queue_stats(state.conn),
                        "waiting": fetchstore.queue_waiting(state.conn), "busy": True}
            items = fetchstore.lease_browser_batch(state.conn, n, summary_job=running.id if running else None)
            state.conn.commit()
        return {"items": items, "queue": fetchstore.queue_stats(state.conn),
                "waiting": fetchstore.queue_waiting(state.conn)}

    @app.post("/queue/complete", dependencies=auth)
    async def queue_complete(
        req: CompleteRequest, state: AppState = Depends(get_state)
    ) -> dict:
        async with state.lock:
            try:
                digest = client_operations.fingerprint("complete", req.model_dump(exclude={"request_id"}))
                with client_operations.transaction(state.conn):
                    saved = client_operations.receipt(state.conn, req.request_id, digest=digest)
                    if saved is not None:
                        result = saved["result"]
                    else:
                        running = state.jobs.job if state.jobs.running else None
                        if state.crawls.running or (running and (running.mode != "summarize" or not state.conn.execute(
                            "SELECT 1 FROM summary_continuation WHERE bookmark_id=? AND job_id=? AND ready=0",
                            (req.bookmark_id, running.id),
                        ).fetchone())):
                            raise HTTPException(409, "Wait for the running task before updating page text")
                        source = fetchstore.validate_browser_delivery(state.conn, req.bookmark_id, lease_id=req.lease_id,
                                                                     source_url=req.source_url)
                        out = fetchstore.complete_browser_item(
                            state.conn, req.bookmark_id, body=req.body, title=req.title,
                            final_url=req.final_url, error=req.error, source_url=source,
                            excluded_domains=state.settings.privacy_excluded_domains,
                        )
                        result = {"bookmark_id": out.bookmark_id, "stored": out.stored, "changed": out.changed}
                        if out.stored:
                            processing.source_received(state, out.bookmark_id)
                        client_operations.accept(state.conn, req.request_id, action="complete", digest=digest, result=result)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            return {**result, "queue": fetchstore.queue_stats(state.conn)}

    @app.post("/queue/release", dependencies=auth)
    async def queue_release(req: ReleaseRequest, state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            with client_operations.transaction(state.conn):
                released = sum(fetchstore.release_browser_lease(state.conn, item.bookmark_id, item.lease_id)
                               for item in req.items)
            return {"released": released, "queue": fetchstore.queue_stats(state.conn)}

    @app.get("/queue/stats", dependencies=auth)
    async def queue_status(state: AppState = Depends(get_state)) -> dict:
        return {**fetchstore.queue_stats(state.conn),
                "waiting": fetchstore.queue_waiting(state.conn)}

    # ---------------- link health ----------------

    @app.get("/link-health/summary", dependencies=auth)
    async def health_summary(state: AppState = Depends(get_state)) -> dict:
        return healthmod.summary(state.conn)

    @app.get("/link-health/{bookmark_id}", dependencies=auth)
    async def health_state(bookmark_id: int, state: AppState = Depends(get_state)) -> dict:
        return healthmod.state_of(
            state.conn, bookmark_id, settings=state.settings
        ).as_dict()

    @app.post("/link-health/check", dependencies=auth)
    async def health_check(
        req: HealthCheckRequest, state: AppState = Depends(get_state)
    ) -> dict:
        if req.request_id is not None:
            value = await state.health_runs.start(request_id=req.request_id, ids=req.ids, limit=req.limit, expected_library=req.expected_library)
            return JSONResponse(value, headers={"Cache-Control": "no-store"})
        rep = await state.check_links(ids=req.ids, limit=req.limit)
        return rep.as_dict()

    @app.get("/link-health/runs/current", dependencies=auth)
    async def current_health_run(state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            return JSONResponse(state.health_runs.current(), headers={"Cache-Control": "no-store"})

    @app.get("/link-health/runs/{request_id}", dependencies=auth)
    async def original_health_run(request_id: str, state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            found = state.health_runs.read(request_id)
            if found is None:
                raise HTTPException(404, "Original link check has not been accepted")
            return JSONResponse(found, headers={"Cache-Control": "no-store"})

    @app.post("/link-health/runs/{request_id}/stop", dependencies=auth)
    async def stop_health_run(request_id: str, state: AppState = Depends(get_state)) -> dict:
        return JSONResponse(await state.health_runs.stop(request_id), headers={"Cache-Control": "no-store"})

    @app.post("/link-health/runs/{request_id}/close", dependencies=auth)
    async def close_health_run(request_id: str, req: HealthCheckRequest, state: AppState = Depends(get_state)) -> dict:
        if req.request_id != request_id:
            raise HTTPException(409, "Closing needs the original link check and request ID")
        value = await state.health_runs.close(request_id=request_id, ids=req.ids, limit=req.limit, expected_library=req.expected_library)
        return JSONResponse(value, headers={"Cache-Control": "no-store"})

    @app.get("/graveyard", dependencies=auth)
    async def graveyard(
        limit: int = Query(default=100, ge=1, le=1000), state: AppState = Depends(get_state)
    ) -> list[dict]:
        """Confirmed-dead links. Still in the library, still searchable.

        This endpoint exists so the UI can *offer* a cleanup view, not so
        anything can be removed automatically. Nothing here is deleted by
        facetmark, ever.
        """
        rows = state.conn.execute(
            "SELECT DISTINCT bookmark_id FROM health WHERE verdict IN ('gone','soft_gone') "
            "ORDER BY bookmark_id LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            st = healthmod.state_of(state.conn, r["bookmark_id"], settings=state.settings)
            if not st.show_in_graveyard:
                continue
            rec = service.bookmark_record(
                state.conn, r["bookmark_id"], settings=state.settings
            )
            if rec:
                out.append(rec)
        return out

    # -- karakeep search provider ------------------------------------------
    # Five routes mirroring packages/shared/search.ts. They live behind the same
    # pairing token as everything else, and they are the only endpoints that
    # write bookmarks from an external system.

    @app.post("/karakeep/documents", dependencies=auth)
    async def karakeep_add(
        req: KarakeepAddRequest, state: AppState = Depends(get_state)
    ) -> dict:
        async with state.model_operation(writing=True) as (conn, provider, settings):
            return await kkbridge.add_documents(
                conn, req.documents, provider=provider,
                settings=settings, embed=req.embed,
            )

    @app.post("/karakeep/documents/delete", dependencies=auth)
    async def karakeep_delete(
        req: KarakeepDeleteRequest, state: AppState = Depends(get_state)
    ) -> dict:
        async with state.lock:
            return kkbridge.delete_documents(state.conn, req.ids, user_id=req.userId)

    @app.post("/karakeep/documents/delete-user", dependencies=auth)
    async def karakeep_delete_user(
        req: KarakeepDeleteUserRequest, state: AppState = Depends(get_state)
    ) -> dict:
        async with state.lock:
            return kkbridge.delete_user_documents(state.conn, req.userId)

    @app.post("/karakeep/search", dependencies=auth)
    async def karakeep_search(
        req: KarakeepSearchRequest, state: AppState = Depends(get_state)
    ) -> dict:
        if req.config not in ALL_CONFIGS:
            raise HTTPException(status_code=400, detail=f"unknown config {req.config!r}")
        async with state.model_operation() as (conn, provider, settings):
            return await kkbridge.search_documents(
                conn, req.model_dump(), provider=provider,
                settings=settings, config=req.config,
            )

    @app.post("/karakeep/clear", dependencies=auth)
    async def karakeep_clear(state: AppState = Depends(get_state)) -> dict:
        async with state.lock:
            return kkbridge.clear_index(state.conn)

    @app.get("/karakeep/stats", dependencies=auth)
    async def karakeep_stats(state: AppState = Depends(get_state)) -> dict:
        return kkbridge.mapping_stats(state.conn)

    @app.exception_handler(SchemaMismatch)
    async def _vector_schema_error(request: Request, exc: SchemaMismatch) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(sqlite3.Error)
    async def _sqlite_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": f"database error: {exc}"})


def serve(settings: Settings | None = None, **kw: Any) -> None:  # pragma: no cover - runtime
    import uvicorn

    st = settings or get_settings()
    st.ensure_dirs()
    token = service.pairing_token(st)
    print(f"facetmark {__version__}  http://{st.host}:{st.port}")
    # The line a first-time user needs. Everything else in this banner is for
    # somebody wiring up the extension, which is not where anyone starts.
    print(f"open the search page:     http://{st.host}:{st.port}/app")
    print(f"pairing token written to: {st.token_path}")
    print(f"token: {token}")
    uvicorn.run(create_app(st), host=st.host, port=st.port, log_level=kw.get("log_level", "info"))


__all__ = ["AppState", "create_app", "require_token", "serve"]
