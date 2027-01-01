"""Regression tests: summarize jobs must not leave permanent vector holes; upstream pins stay immutable."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from facetmark import admin, service
from facetmark.api import create_app
from facetmark.config import Settings
from facetmark.db import content_vector_hashes, ensure_vec_tables
from facetmark.enrich import stale_content_count
from facetmark.enrich.vectors import embed_content
from facetmark.fetch import store as fetchstore
from facetmark.providers import Provider


@pytest.fixture()
def mock_client(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "mock",
        use_mock_provider=True,
        embed_dim=32,
        chat_model="demo",
        embed_model="demo",
        health_enable_external=False,
        privacy_excluded_domains=(),
    )
    with TestClient(create_app(settings), client=("127.0.0.1", 40101)) as client:
        client.headers["Authorization"] = f"Bearer {client.app.state.fm.token}"
        yield client


def _save_with_body(client, name, body):
    state = client.app.state.fm
    bid = service.save_bookmark(
        state.conn, f"https://refresh.test/{name}", title=name,
        settings=state.settings,
    )["bookmark_id"]
    fetchstore.store_body(state.conn, bid, body=body)
    state.conn.commit()
    return bid


def _wait_job(client, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get("/admin/job").json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job did not settle: {job}")


def test_summarize_job_rebuilds_vectors_instead_of_leaving_search_holes(mock_client):
    state = mock_client.app.state.fm
    bid1 = _save_with_body(mock_client, "lighthouse", "A saved guide about coastal lighthouse navigation.")
    bid2 = _save_with_body(mock_client, "sqlite", "Notes about SQLite indexing and query plans.")
    ensure_vec_tables(state.conn, 32, state.settings.embed_model)
    asyncio.run(embed_content(state.conn, settings=state.settings, force=True))
    before_hashes = content_vector_hashes(state.conn)
    assert before_hashes.get(bid1) and before_hashes.get(bid2)
    assert stale_content_count(state.conn) == 0

    accepted = mock_client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid1, bid2],
        "confirmed": True, "force": True,
    })
    assert accepted.status_code == 200, accepted.text
    job = _wait_job(mock_client)
    assert job["state"] == "done", job

    after_hashes = content_vector_hashes(state.conn)
    assert set(after_hashes) == {bid1, bid2}, after_hashes
    assert after_hashes[bid1] != before_hashes[bid1], "vector still encodes pre-summary text"
    assert after_hashes[bid2] != before_hashes[bid2]
    assert stale_content_count(state.conn) == 0


def test_vector_refresh_never_rescans_other_hashes_and_is_bounded(mock_client, monkeypatch):
    from facetmark.enrich import vectors

    state = mock_client.app.state.fm
    ids = [_save_with_body(mock_client, f"article-{i}", f"Notes about lighthouse travel {i}.")
           for i in range(66)]
    asyncio.run(embed_content(state.conn, settings=state.settings, force=True))
    untouched = content_vector_hashes(state.conn)[ids[-1]]
    calls = []

    def reject_scan(*args):
        raise AssertionError("refresh already removed these vectors, no library-wide scan needed")

    async def record(conn, **kwargs):
        calls.append(list(kwargs["ids"]))
        return await embed_content(conn, **kwargs)

    monkeypatch.setattr(vectors, "content_vector_hashes", reject_scan)
    monkeypatch.setattr(admin, "embed_content", record)
    accepted = mock_client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": ids[:-1], "confirmed": True, "force": True,
    })
    assert accepted.status_code == 200, accepted.text
    job = _wait_job(mock_client)
    assert job["state"] == "done", job
    assert sorted(len(batch) for batch in calls) == [1, 64]
    assert sorted(bid for batch in calls for bid in batch) == sorted(ids[:-1])
    assert content_vector_hashes(state.conn)[ids[-1]] == untouched
    assert job["stages"][0]["value"]["vector_refresh"]["content_written"] == 65


def test_embedding_error_keeps_new_summary_and_reports_rebuild(mock_client, monkeypatch):
    state = mock_client.app.state.fm
    bid = _save_with_body(mock_client, "failed-refresh", "When to check the high tide tables.")
    asyncio.run(embed_content(state.conn, settings=state.settings, force=True))

    async def fail(*args, **kwargs):
        raise RuntimeError("synthetic embedding outage")

    monkeypatch.setattr(admin, "embed_content", fail)
    accepted = mock_client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid], "confirmed": True, "force": True,
    })
    assert accepted.status_code == 200, accepted.text
    job = _wait_job(mock_client)
    assert job["state"] == "done", job
    assert job["stages"][0]["value"]["vector_refresh"]["error"] == "RuntimeError"
    assert any("Rebuild the search index" in line for line in job["log"])
    assert state.conn.execute("SELECT summary FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()[0]
    assert bid not in content_vector_hashes(state.conn)


def test_chat_only_summarize_skips_embed_refresh_without_constructing_embed(monkeypatch, tmp_path):
    settings = Settings(
        data_dir=tmp_path / "chatonly",
        use_mock_provider=False,
        chat_base_url="https://chat.test/v1",
        chat_api_key="synthetic-chat-key",
        embed_backend="local",
        local_embed_path="",
        embed_api_key="",
        health_enable_external=False,
    )

    class ChatOnly(Provider):
        name = "chat-only"

        async def chat_json(self, system, user):
            return {"title": "Title", "summary": "Fresh summary from chat.", "intent_queries": ["q one"]}

        async def embed(self, texts):
            raise AssertionError("chat-only summarize must never call embed")

    monkeypatch.setattr(admin, "get_chat_provider", lambda _settings: ChatOnly(settings))

    def forbidden_embed(*args, **kwargs):
        raise AssertionError("embed provider must not be constructed when embed is unconfigured")

    monkeypatch.setattr(admin, "get_embed_provider", forbidden_embed)

    def fake_fetch_many(urls, *, on_result, **kwargs):
        from facetmark.fetch.client import BatchResult, FetchResult, Verdict
        results = []
        for url in urls:
            r = FetchResult(url=url, verdict=Verdict.OK, body="Fresh synthetic body.",
                            http_status=200, extractor="test")
            on_result(r)
            results.append(r)
        return BatchResult(results)

    monkeypatch.setattr(fetchstore, "fetch_many", fake_fetch_many)

    with TestClient(create_app(settings), client=("127.0.0.1", 40102)) as client:
        client.headers["Authorization"] = f"Bearer {client.app.state.fm.token}"
        state = client.app.state.fm
        admin.remember_probe(
            state.probe_results, "chat", admin.probe_fingerprint(state.settings, "chat"),
            {"ok": True, "model": state.settings.chat_model}, state.settings,
        )
        bid = _save_with_body(client, "chat-only-page", "Body text saved for chat-only summary.")
        accepted = client.post("/admin/jobs/start", json={
            "mode": "summarize", "bookmark_ids": [bid], "confirmed": True, "force": True,
        })
        assert accepted.status_code == 200, accepted.text
        job = _wait_job(client)
        assert job["state"] == "done", job
        tables = {
            row[0]
            for row in state.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "vec_content" not in tables


def test_karakeep_pins_ref_is_immutable_commit_and_pins_intact():
    path = Path(__file__).resolve().parents[1] / "integrations/karakeep/typecheck/upstream-pins.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert len(doc["ref"]) == 40 and all(c in "0123456789abcdef" for c in doc["ref"])
    assert doc["ref"] != "main"
    assert len(doc["files"]) == 4
    for meta in doc["files"].values():
        assert len(meta["blob"]) == 40
