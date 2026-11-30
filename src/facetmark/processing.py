"""Durable, bounded bookmark-processing snapshots; never 200k task objects."""
from __future__ import annotations

import json

from .collection import CollectionScope, predicate


def source_received(state, bookmark_id):
    changed = state.conn.execute(
        "UPDATE summary_continuation SET ready=1 WHERE bookmark_id=? AND ready=0 "
        "AND url_hash=(SELECT url_hash FROM bookmark WHERE id=?)", (bookmark_id, bookmark_id),
    )
    if changed.rowcount:
        state.source_available.set()


def ready_summaries(conn, connection):
    rows = conn.execute("""
        SELECT sc.job_id, sc.bookmark_id FROM summary_continuation sc
        JOIN processing_item p ON p.job_id=sc.job_id AND p.bookmark_id=sc.bookmark_id
        JOIN bookmark b ON b.id=sc.bookmark_id AND b.url_hash=sc.url_hash
        JOIN content c ON c.bookmark_id=b.id
        JOIN processing_run r ON r.rowid=(SELECT max(rowid) FROM processing_run WHERE job_id=sc.job_id)
        WHERE sc.ready=1 AND sc.connection=? AND p.state='failed' AND c.body_hash IS NOT NULL
          AND b.indexable=1 AND b.privacy_skipped=0 AND json_extract(r.snapshot,'$.state')='partial'
        ORDER BY sc.job_id, sc.bookmark_id LIMIT 64
    """, (connection,)).fetchall()
    if rows:
        job_id = rows[0]["job_id"]
        return job_id, [row["bookmark_id"] for row in rows if row["job_id"] == job_id]
    return None


def target_query(*, scope: CollectionScope | None, ids, mode: str, force: bool, limit=None,
                 prompt_hash: str | None = None):
    where, params = predicate(scope or CollectionScope())
    parts = [where, "b.indexable=1", "b.privacy_skipped=0"]
    if ids is not None:
        parts.append("b.id IN(SELECT value FROM json_each(?))")
        params.append(json.dumps(list(ids)))
    if not force:
        if mode == "summarize":
            stale_prompt = " OR e.prompt_hash!=?" if prompt_hash is not None else ""
            parts.append("(COALESCE(e.summary,'')='' OR e.basis='title' OR e.source_hash IS NULL "
                         "OR COALESCE(c.body_hash,fm_title_hash(b.title,b.url))!=e.source_hash "
                         "OR EXISTS(SELECT 1 FROM enrichment_failure ef WHERE ef.bookmark_id=b.id)" + stale_prompt + ")")
            if prompt_hash is not None:
                params.append(prompt_hash)
        else:
            parts.append("c.body_hash IS NULL")
    sql = ("SELECT b.id FROM bookmark b LEFT JOIN content c ON c.bookmark_id=b.id "
           "LEFT JOIN enrichment e ON e.bookmark_id=b.id WHERE " + " AND ".join(f"({p})" for p in parts)
           + " ORDER BY b.id")
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return sql, params


def preview(conn, **kwargs):
    sql, params = target_query(**kwargs)
    return conn.execute("SELECT count(*) FROM (" + sql + ")", params).fetchone()[0]


def snapshot(conn, job, planned_ids=None, *, commit=True):
    existing = conn.execute("SELECT count(*) FROM processing_item WHERE job_id=?", (job.id,)).fetchone()[0]
    if not existing and not job.snapshot_ready:
        selected = planned_ids if planned_ids is not None else job.bookmark_ids
        # `planned_ids` is the resolved list from the job's first run. Without
        # it a resume of a job whose rows were cleaned up would re-expand the
        # scope and pick up bookmarks added after the original task started.
        if planned_ids is not None and job.bookmark_ids is None:
            conn.execute("INSERT INTO processing_item(job_id,bookmark_id) "
                         "SELECT ?, value FROM json_each(?) WHERE value IN (SELECT id FROM bookmark)",
                         (job.id, json.dumps(planned_ids)))
        else:
            scope = CollectionScope(**job.scope) if job.scope is not None else None
            sql, params = target_query(scope=scope, ids=selected, mode=job.mode,
                                       force=job.force, limit=job.limit, prompt_hash=job.summary_prompt_hash)
            conn.execute("INSERT INTO processing_item(job_id,bookmark_id) SELECT ?,id FROM (" + sql + ")",
                         [job.id, *params])
        if commit:
            conn.commit()
    job.snapshot_ready = True
    update_counts(conn, job)


def update_counts(conn, job):
    row = conn.execute("SELECT count(*),sum(state!='pending'),sum(state='failed') "
                       "FROM processing_item WHERE job_id=?", (job.id,)).fetchone()
    job.items_total, job.items_done, job.items_failed = (int(value or 0) for value in row)


def pending_batch(conn, job, size=64):
    return [row[0] for row in conn.execute(
        "SELECT bookmark_id FROM processing_item WHERE job_id=? AND state='pending' "
        "ORDER BY bookmark_id LIMIT ?", (job.id, size))]


def finished(conn, job, bookmark_id, error=None):
    conn.execute("UPDATE processing_item SET state=?,error=? WHERE job_id=? AND bookmark_id=?",
                 ("failed" if error else "done", error, job.id, bookmark_id))
    if not conn.in_transaction:
        conn.commit()
    job.items_done += 1
    job.items_failed += int(bool(error))
