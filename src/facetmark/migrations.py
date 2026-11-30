"""Ordered schema migrations, and the version check that makes them mandatory.

``db.SCHEMA_SQL`` is written entirely in ``CREATE TABLE IF NOT EXISTS``. That is
the right shape for creating a database and the wrong shape for upgrading one:
a file written by an older release opens cleanly, reports no error, and then
fails at the first query that touches a column added later. The failure lands
far from its cause, usually on a user's machine, and the only evidence is a
stack trace about a column nobody remembers removing.

So every schema change after v1 ships as an entry here, and the version the file
was written with is checked on every open.

The rules that keep this honest:

* **One entry per version, in order.** Entry *n* takes a database from ``n-1``
  to ``n``. There is no way to skip one and no way to reorder them.
* **Each entry is its own transaction**, and writing ``meta.schema_version`` is
  its last statement. An interrupted upgrade leaves the file at the last
  version that fully applied, never halfway through one.
* **A file newer than the code is an error.** Downgrading data is not something
  this project can promise to do without losing rows, so it refuses instead of
  guessing.
* **The file is copied before the first entry runs.** A migration bug is the
  one class of bug with no recovery path, and a snapshot costs seconds.
* **Entries are written to be re-runnable.** They should not be re-run -- the
  version guard prevents it -- but a migration that checks before it acts is a
  migration that can be repaired by hand without corrupting the file.

Adding a migration means: append a ``Migration`` here, *and* make the same
change in ``SCHEMA_SQL`` so a fresh database is born at the new version.
``tests/test_db.py`` compares a fresh database against a migrated one column by
column, which is what stops those two from drifting apart.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "MIGRATIONS",
    "SCHEMA_VERSION",
    "Migration",
    "SchemaStatus",
    "SchemaTooNew",
    "apply_pending",
    "backup_database",
    "database_path",
    "schema_status",
]


class SchemaTooNew(RuntimeError):
    """The database was written by a newer facetmark than the one running."""


@dataclass(frozen=True)
class Migration:
    """One step. ``version`` is what the database is at once ``fn`` returns."""

    version: int
    note: str
    fn: Callable[[sqlite3.Connection], None]


# ---------------------------------------------------------------------------
# the migrations
# ---------------------------------------------------------------------------


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    # Positional indexing: PRAGMA results do not depend on the caller's
    # row_factory, and a migration may run on a connection that has none.
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _v2_browser_queue_backoff(conn: sqlite3.Connection) -> None:
    """Give the browser queue somewhere to record *when* a retry is allowed.

    Without this the queue only knows how many attempts an item has had, so a
    page that fails because the site is rate-limiting gets handed straight back
    to the extension on the next poll -- three attempts burned in as many
    seconds against a host that needed a minute.
    """
    if "next_attempt_at" not in _columns(conn, "fetch_queue"):
        conn.execute("ALTER TABLE fetch_queue ADD COLUMN next_attempt_at INTEGER")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_fetch_queue_ready "
        "ON fetch_queue(state, next_attempt_at, queued_at)"
    )


def _v3_content_vector_provenance(conn: sqlite3.Connection) -> None:
    """Record *what text* each content vector was built from.

    ``embed_content`` used to decide what needed embedding by asking whether a
    bookmark had a vector at all. A library indexed before its pages were
    fetched therefore kept its title-only vectors forever: the body arrived, the
    summary arrived, and the vector -- the thing search actually ranks on --
    never moved. Only ``facetmark reindex`` rebuilt it, and nothing told the
    user it was out of date.

    Vectors already in the file have unknown provenance, so this deliberately
    backfills nothing. They land as stale and get rebuilt by the next
    ``facetmark index``, which is the honest answer: this build cannot know what
    text produced them.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS vec_content_meta ("
        "  bookmark_id INTEGER PRIMARY KEY REFERENCES bookmark(id) ON DELETE CASCADE,"
        "  text_hash   TEXT NOT NULL,"
        "  updated_at  INTEGER NOT NULL"
        ")"
    )


def _v4_intent_scored_marker(conn: sqlite3.Connection) -> None:
    """Record *whether* a candidate query has been through the probe.

    ``filter_intents`` had no way to ask that question. ``kept`` defaults to 0
    and ``probe_rank`` is NULL when the source page did not come back at all, so
    a query that was scored and correctly rejected is byte-identical to one that
    has never been scored. With no marker the only safe default was to score
    everything, which is why adding twenty bookmarks to a 2,376-page library
    re-embedded and re-probed all ~19,000 candidates instead of the ~160 that
    were new. The cost of an incremental index grew with the size of the library
    rather than the size of the change.

    Existing rows are only backfilled where the evidence is unambiguous: a row
    that was kept, or that recorded a rank, was definitely scored. The rest are
    left NULL and get scored once more, because this build cannot tell a
    rejection from an omission and re-scoring a rejection is the harmless
    direction to be wrong in.
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(intent_query)")}
    if "scored_at" not in cols:
        conn.execute("ALTER TABLE intent_query ADD COLUMN scored_at INTEGER")
    conn.execute(
        "UPDATE intent_query SET scored_at = COALESCE(created_at, 0) "
        "WHERE scored_at IS NULL AND (kept = 1 OR probe_rank IS NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_intent_unscored ON intent_query(scored_at)"
    )


def _v5_enrichment_basis(conn: sqlite3.Connection) -> None:
    """Record what each summary was written from: the page, or just its title.

    A bookmark whose body was never fetched is still enriched -- from title,
    URL and folder alone -- and that summary is an inference about the page
    rather than a report from it. Until now the two kinds were
    indistinguishable in the database, so every surface that shows a summary
    presented a guess with the same authority as an extraction. The smoke test
    on a real 100-bookmark library found 36 such rows and no way to tell the
    reader.

    Existing rows are backfilled from evidence that is already exact: the
    title-only fingerprint is the ``t:``-prefixed hash
    (:func:`facetmark.enrich.pipeline.title_only_hash`), so a row whose
    ``source_hash`` starts with ``t:`` was written without a body. The bridge
    keeps its reserved ``'karakeep'`` hash, which backfills to ``body`` here
    and is corrected to its own value the next time the bridge syncs; the
    distinction it marks is "not a model call", which nothing downstream
    currently branches on.
    """
    if "basis" not in _columns(conn, "enrichment"):
        conn.execute(
            "ALTER TABLE enrichment ADD COLUMN basis TEXT NOT NULL DEFAULT 'body'"
        )
    conn.execute("UPDATE enrichment SET basis='title' WHERE source_hash LIKE 't:%'")


def _v6_bookmark_tags(conn: sqlite3.Connection) -> None:
    """Give bookmarks somewhere to keep their tags.

    The importers have parsed tags since the first release -- Netscape exports
    carry a ``TAGS="a,b"`` attribute and :class:`RawBookmark` has carried the
    list end to end -- and staging dropped them, because the table had no
    column. The user's own filing vocabulary is the one piece of metadata no
    other facet can reconstruct, which makes this the cheapest recall win in
    the system.

    New column, JSON array of strings, empty for every existing row: tags
    back-fill on the next re-import of the same file (import is idempotent by
    ``url_hash`` and unions tags on update), and bookmarks saved through the
    API can carry tags from now on.
    """
    if "tags" not in _columns(conn, "bookmark"):
        conn.execute(
            "ALTER TABLE bookmark ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'"
        )


def _v7_collection_processing(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE INDEX IF NOT EXISTS ix_bookmark_browse ON bookmark(COALESCE(date_added,created_at) DESC,id DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_bookmark_folder_browse ON bookmark(folder,COALESCE(date_added,created_at) DESC,id DESC)")
    conn.execute("CREATE TABLE IF NOT EXISTS enrichment_failure ("
                 "bookmark_id INTEGER PRIMARY KEY REFERENCES bookmark(id) ON DELETE CASCADE,"
                 "error TEXT NOT NULL,updated_at INTEGER NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS processing_item ("
                 "job_id TEXT NOT NULL,bookmark_id INTEGER NOT NULL REFERENCES bookmark(id) ON DELETE CASCADE,"
                 "state TEXT NOT NULL DEFAULT 'pending',error TEXT,PRIMARY KEY(job_id,bookmark_id))")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_processing_pending ON processing_item(job_id,state,bookmark_id)")


def _v8_summary_preferences(conn: sqlite3.Connection) -> None:
    """Keep AI titles separate and make language/prompt changes invalidate caches."""
    for name in ("ai_title", "language", "prompt_hash"):
        if name not in _columns(conn, "enrichment"):
            conn.execute(f"ALTER TABLE enrichment ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")


def _v9_chat_history(conn: sqlite3.Connection) -> None:
    """Keep conversations and their verified source references in the local library."""
    conn.execute("CREATE TABLE IF NOT EXISTS chat_conversation ("
                 "id TEXT PRIMARY KEY,title TEXT NOT NULL,bookmark_ids TEXT NOT NULL DEFAULT '[]',"
                 "created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_chat_conversation_updated ON chat_conversation(updated_at DESC,id)")
    conn.execute("CREATE TABLE IF NOT EXISTS chat_message ("
                 "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 "conversation_id TEXT NOT NULL REFERENCES chat_conversation(id) ON DELETE CASCADE,"
                 "role TEXT NOT NULL CHECK(role IN ('user','assistant')),"
                 "content TEXT NOT NULL DEFAULT '',"
                 "status TEXT NOT NULL DEFAULT 'complete' CHECK(status IN ('complete','pending','error','cancelled')),"
                 "sources TEXT NOT NULL DEFAULT '[]',model TEXT NOT NULL DEFAULT '',"
                 "request_id TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_chat_messages ON chat_message(conversation_id,id)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_request ON chat_message(conversation_id,request_id) "
                 "WHERE role='user' AND request_id!=''")


def _v10_import_history(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS import_run ("
                 "id TEXT PRIMARY KEY,source TEXT NOT NULL,label TEXT NOT NULL,created_at INTEGER NOT NULL,"
                 "state TEXT NOT NULL,request_hash TEXT NOT NULL DEFAULT '',"
                 "result TEXT NOT NULL DEFAULT '{}',error TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_import_run_created ON import_run(created_at DESC,id DESC)")


def _v11_chat_delivery(conn: sqlite3.Connection) -> None:
    if "profile_id" not in _columns(conn, "chat_conversation"):
        conn.execute("ALTER TABLE chat_conversation ADD COLUMN profile_id TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE TABLE IF NOT EXISTS chat_operation ("
                 "conversation_id TEXT NOT NULL REFERENCES chat_conversation(id) ON DELETE CASCADE,"
                 "request_id TEXT NOT NULL,fingerprint TEXT NOT NULL,PRIMARY KEY(conversation_id,request_id))")
    conn.execute("CREATE TABLE IF NOT EXISTS chat_creation (request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,"
                 "conversation_id TEXT REFERENCES chat_conversation(id) ON DELETE SET NULL)")


BOOKMARK_IDENTITY_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS bookmark_identity_before_delete BEFORE DELETE ON bookmark
BEGIN
    INSERT INTO meta(key,value) VALUES('bookmark_id_highwater',CAST(OLD.id AS TEXT))
    ON CONFLICT(key) DO UPDATE SET value=CAST(MAX(CAST(meta.value AS INTEGER),
        CAST(excluded.value AS INTEGER)) AS TEXT);
END;
"""


def _v12_library_delivery(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS library_operation ("
                 "request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,action TEXT NOT NULL,"
                 "result TEXT NOT NULL,created_at INTEGER NOT NULL)")
    # Deleted pages can still appear in saved conversations and citations.
    # Those numbers must stay unavailable even when upgrading an older file.
    historic = conn.execute("""
        WITH sources AS (
            SELECT CASE WHEN j.type='object' THEN j.value ELSE '{}' END AS value
            FROM chat_message m, json_each(CASE WHEN json_valid(m.sources) THEN m.sources ELSE '[]' END) j
        ), numbers AS (
            SELECT id AS number FROM bookmark
            UNION ALL
            SELECT j.value FROM chat_conversation c,
                json_each(CASE WHEN json_valid(c.bookmark_ids) THEN c.bookmark_ids ELSE '[]' END) j
            WHERE j.type='integer' AND j.value>0 AND j.value<=9223372036854775807
            UNION ALL
            SELECT json_extract(value,'$.bookmark_id') FROM sources
            WHERE json_type(value,'$.bookmark_id')='integer'
                AND json_extract(value,'$.bookmark_id')>0
                AND json_extract(value,'$.bookmark_id')<=9223372036854775807
        ) SELECT COALESCE(MAX(number),0) FROM numbers
    """).fetchone()[0]
    conn.execute("INSERT INTO meta(key,value) VALUES('bookmark_id_highwater',?) "
                 "ON CONFLICT(key) DO UPDATE SET value=CAST(MAX(CAST(meta.value AS INTEGER),"
                 "CAST(excluded.value AS INTEGER)) AS TEXT)", (str(historic),))
    conn.execute(BOOKMARK_IDENTITY_TRIGGER_SQL)


def _v13_task_delivery(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS processing_run (run_id TEXT PRIMARY KEY,job_id TEXT NOT NULL,"
                 "snapshot TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_processing_run_job ON processing_run(job_id)")
    conn.execute("CREATE TABLE IF NOT EXISTS processing_operation (request_id TEXT PRIMARY KEY,"
                 "fingerprint TEXT NOT NULL,action TEXT NOT NULL,job_id TEXT NOT NULL,"
                 "run_id TEXT NOT NULL REFERENCES processing_run(run_id),result TEXT NOT NULL,created_at INTEGER NOT NULL)")
    # Older paused tasks may refer to already removed bookmarks only in files.
    # Preserve those numbers before any new bookmark can be allocated.
    path = database_path(conn)
    highest = 0
    if path is not None:
        paths = [path.parent / "last-index-job.json", path.parent / "last-index-job.ids.json"]
        history = path.parent / "jobs"
        if history.is_dir():
            paths.extend(p for p in history.glob("*.json") if re.fullmatch(r"[0-9a-f]{12}", p.stem))
        for source in paths:
            try:
                if source.is_symlink() or source.stat().st_size > 16_000_000:
                    continue
                value = json.loads(source.read_text(encoding="utf-8"))
                params = value.get("params")
                ids = value.get("ids") if "ids" in value else params.get("bookmark_ids") if isinstance(params, dict) else None
                if isinstance(ids, list):
                    highest = max(highest, max((bid for bid in ids if type(bid) is int and 0 < bid <= 2**63 - 1), default=0))
            except (OSError, ValueError, TypeError, AttributeError, RecursionError):
                continue
    conn.execute("INSERT INTO meta(key,value) VALUES('bookmark_id_highwater',?) "
                 "ON CONFLICT(key) DO UPDATE SET value=CAST(MAX(CAST(meta.value AS INTEGER),"
                 "CAST(excluded.value AS INTEGER)) AS TEXT)", (str(highest),))


def _v14_sync_delivery(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS library_sync_operation (request_id TEXT PRIMARY KEY,"
                 "fingerprint TEXT NOT NULL,action TEXT NOT NULL,state TEXT NOT NULL,result TEXT NOT NULL,"
                 "delivery TEXT NOT NULL DEFAULT '{}',error TEXT NOT NULL DEFAULT '',created_at INTEGER NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_library_sync_operation_state ON library_sync_operation(state)")
    conn.execute("CREATE TABLE IF NOT EXISTS library_sync_preview (preview_id TEXT PRIMARY KEY,"
                 "expires_at REAL NOT NULL,plan TEXT NOT NULL)")


def _v15_reading_notes(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS bookmark_note ("
                 "bookmark_id INTEGER PRIMARY KEY REFERENCES bookmark(id) ON DELETE CASCADE,"
                 "note TEXT NOT NULL DEFAULT '',revision INTEGER NOT NULL DEFAULT 0,"
                 "updated_at INTEGER NOT NULL DEFAULT 0,legacy_extra TEXT NOT NULL DEFAULT '')")
    # Old importers put notes only in FTS.extra, mixed with classification text.
    # Preserve unmatched original text without claiming it is an authored note.
    # A rebuilt index cannot recover text an earlier version already erased.
    from .text import _extra_blob

    def words(value):
        try:
            parsed = json.loads(value or "[]")
            return [item for item in parsed if isinstance(item, str)] if isinstance(parsed, list) else []
        except (ValueError, TypeError):
            return []

    for row in conn.execute(
        "SELECT b.id,b.folder,b.tags,f.extra,e.topics,e.entities,e.key_points FROM bookmark b "
        "JOIN fts_tri f ON f.rowid=b.id LEFT JOIN enrichment e ON e.bookmark_id=b.id "
        "WHERE b.source IS NOT NULL AND b.source NOT IN ('api','karakeep') AND COALESCE(f.extra,'')<>''"
    ):
        topics, entities, points, tags = (words(row[key]) for key in ("topics", "entities", "key_points", "tags"))
        known = {_extra_blob(topics, entities, points, tags),
                 _extra_blob([*topics, *([row["folder"]] if row["folder"] else [])], entities, points, tags)}
        if row["extra"] not in known:
            conn.execute("INSERT OR IGNORE INTO bookmark_note(bookmark_id,legacy_extra) VALUES(?,?)",
                         (row["id"], row["extra"]))


def _v16_browser_delivery(conn: sqlite3.Connection) -> None:
    for column in ("lease_id", "lease_url"):
        if column not in _columns(conn, "fetch_queue"):
            conn.execute(f"ALTER TABLE fetch_queue ADD COLUMN {column} TEXT")
    conn.execute("UPDATE fetch_queue SET state='pending', leased_at=NULL, attempts=MAX(0,attempts-1) "
                 "WHERE state='leased' AND lease_id IS NULL")
    conn.execute("CREATE TABLE IF NOT EXISTS client_operation (request_id TEXT PRIMARY KEY, "
                 "action TEXT NOT NULL, fingerprint TEXT NOT NULL, result TEXT NOT NULL, created_at INTEGER NOT NULL)")


def _v17_health_runs(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS health_run (request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, "
                 "params TEXT NOT NULL, targets TEXT NOT NULL, state TEXT NOT NULL, started_at INTEGER NOT NULL, "
                 "finished_at INTEGER, report TEXT, error TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_health_run_started ON health_run(started_at DESC,request_id DESC)")


def _v18_remove_application_configuration(conn: sqlite3.Connection) -> None:
    from .fetch.extract import CONFIGURATION_ERROR, is_application_configuration
    from .library import retire_derived
    from .text import sync_stored_fts

    candidates = conn.execute(
        """SELECT bookmark_id, substr(body_text,1,2006) FROM content
           WHERE instr(substr(body_text,1,2006), '"featureFlags"') > 0"""
    )
    for bookmark_id, text in candidates:
        if is_application_configuration(text):
            retire_derived(conn, bookmark_id, keep_summary=True)
            conn.execute(
                "UPDATE content SET body_text=NULL,body_seg=NULL,body_hash=NULL,char_count=0,error=? WHERE bookmark_id=?",
                (CONFIGURATION_ERROR, bookmark_id),
            )
            sync_stored_fts(conn, bookmark_id)


def _v19_summary_continuation(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS summary_continuation (
        bookmark_id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, url_hash TEXT NOT NULL,
        connection TEXT NOT NULL, ready INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY(job_id,bookmark_id) REFERENCES processing_item(job_id,bookmark_id) ON DELETE CASCADE)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_summary_ready ON summary_continuation(job_id,bookmark_id) WHERE ready=1")


def _v20_source_title(conn: sqlite3.Connection) -> None:
    if "source_title" not in _columns(conn, "content"):
        conn.execute("ALTER TABLE content ADD COLUMN source_title TEXT NOT NULL DEFAULT ''")


MIGRATIONS: tuple[Migration, ...] = (
    Migration(2, "browser queue remembers when a retry is allowed", _v2_browser_queue_backoff),
    Migration(3, "content vectors remember what they were built from",
              _v3_content_vector_provenance),
    Migration(4, "intent candidates remember whether they have been probed",
              _v4_intent_scored_marker),
    Migration(5, "summaries remember whether they were written from the page "
                 "or only from its title", _v5_enrichment_basis),
    Migration(6, "bookmarks keep the tags the importer already parsed",
              _v6_bookmark_tags),
    Migration(7, "large collections retain processing snapshots and failures", _v7_collection_processing),
    Migration(8, "summaries retain AI titles, output language and prompt provenance", _v8_summary_preferences),
    Migration(9, "collection conversations retain messages and verified sources", _v9_chat_history),
    Migration(10, "imports retain local history and atomic retry receipts", _v10_import_history),
    Migration(11, "conversations retain delivery receipts and independent named connections", _v11_chat_delivery),
    Migration(12, "collection edits retain atomic receipts and durable bookmark identifiers", _v12_library_delivery),
    Migration(13, "task acceptance and controls retain their original run across restart", _v13_task_delivery),
    Migration(14, "sync previews and accepted metadata deliveries survive restart", _v14_sync_delivery),
    Migration(15, "personal reading notes survive fetches, indexing and portable backups", _v15_reading_notes),
    Migration(16, "browser deliveries retain original leases and accepted save receipts", _v16_browser_delivery),
    Migration(17, "link checks retain their accepted run and result across navigation and restart", _v17_health_runs),
    Migration(18, "remove web application startup configuration from reading copies", _v18_remove_application_configuration),
    Migration(19, "continue accepted summaries when their source arrives", _v19_summary_continuation),
    Migration(20, "keep the publisher's page title with the saved text", _v20_source_title),
)

#: What this build writes into a new database. Derived from the migration list
#: rather than declared next to it, because the two drifting apart is exactly
#: the bug this module exists to prevent.
SCHEMA_VERSION: int = MIGRATIONS[-1].version if MIGRATIONS else 1


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SchemaStatus:
    """What the file says, what the code wants, and what stands between them."""

    found: int | None  # None: the file has no tables yet
    expected: int
    pending: tuple[Migration, ...]

    @property
    def fresh(self) -> bool:
        return self.found is None

    @property
    def too_new(self) -> bool:
        return self.found is not None and self.found > self.expected

    @property
    def current(self) -> bool:
        return not self.pending and not self.too_new

    def as_dict(self) -> dict:
        return {
            "found": self.found,
            "expected": self.expected,
            "fresh": self.fresh,
            "current": self.current,
            "too_new": self.too_new,
            "pending": [{"version": m.version, "note": m.note} for m in self.pending],
        }


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _recorded_version(conn: sqlite3.Connection) -> int | None:
    if not _table_exists(conn, "meta"):
        return None
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is not None:
        try:
            return int(row[0])
        except (TypeError, ValueError):
            return 1
    # A meta table with no version marker is either a database this code just
    # created and has not stamped yet, or one from before versioning existed.
    # Rows decide which: an empty file is new, a populated one is old.
    if _table_exists(conn, "bookmark"):
        n = conn.execute("SELECT COUNT(*) FROM bookmark").fetchone()[0]
        if n:
            return 1
    return None


def schema_status(conn: sqlite3.Connection) -> SchemaStatus:
    found = _recorded_version(conn)
    pending: tuple[Migration, ...] = ()
    if found is not None and found < SCHEMA_VERSION:
        pending = tuple(m for m in MIGRATIONS if m.version > found)
    return SchemaStatus(found=found, expected=SCHEMA_VERSION, pending=pending)


# ---------------------------------------------------------------------------
# applying
# ---------------------------------------------------------------------------


def database_path(conn: sqlite3.Connection) -> Path | None:
    """The file behind ``main``, or None for an in-memory database."""
    for row in conn.execute("PRAGMA database_list"):
        if row[1] == "main":
            return Path(row[2]) if row[2] else None
    return None


def backup_database(conn: sqlite3.Connection, *, suffix: str) -> Path | None:
    """Snapshot the file next to itself. Returns None for in-memory databases.

    ``VACUUM INTO`` is used rather than a file copy because it takes a
    transactionally consistent snapshot -- a plain copy of a WAL database can
    catch it mid-checkpoint.
    Publish only the flushed snapshot, under a new name if a prior backup
    already exists. Failure retains all previous backups and the source file.
    """
    src = database_path(conn)
    if src is None:
        return None
    dest = src.with_name(f"{src.name}.{suffix}")
    descriptor, name = tempfile.mkstemp(dir=src.parent, prefix=f".{dest.name}.", suffix=".tmp")
    os.close(descriptor)
    pending = Path(name)
    try:
        conn.execute("VACUUM INTO ?", (str(pending),))
        with pending.open("r+b") as snapshot:
            os.fsync(snapshot.fileno())
        for _ in range(8):
            try:
                # Windows rename refuses an existing target. POSIX rename can
                # replace it, so publish with an exclusive hard link there.
                if os.name == "nt":
                    pending.rename(dest)
                else:
                    os.link(pending, dest)
                return dest
            except FileExistsError:
                dest = src.with_name(f"{src.name}.{suffix}.{uuid.uuid4().hex}")
        raise FileExistsError("Cannot reserve a unique database backup")
    finally:
        pending.unlink(missing_ok=True)


def apply_pending(
    conn: sqlite3.Connection, *, backup: bool = True
) -> tuple[list[Migration], Path | None]:
    """Run every migration the file has not seen. Returns what ran, and the backup."""
    status = schema_status(conn)
    if status.too_new:
        raise SchemaTooNew(
            f"database is at schema v{status.found} but this facetmark only knows "
            f"v{status.expected}. Upgrade facetmark, or point at a different database."
        )
    if not status.pending:
        return [], None

    saved = backup_database(conn, suffix=f"bak-v{status.found}") if backup else None

    done: list[Migration] = []
    for m in status.pending:
        conn.execute("BEGIN IMMEDIATE")
        try:
            m.fn(conn)
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(m.version),),
            )
        except Exception:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        done.append(m)
    return done, saved
