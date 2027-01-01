"""Standalone reading jobs use synthetic records and stub every external call."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time

import httpcore
import httpx
import pytest
from fastapi.testclient import TestClient

from facetmark import admin, db, service
from facetmark.api import create_app
from facetmark.config import Settings
from facetmark.db import ensure_vec_tables, upsert_content_vector, upsert_intent_vector
from facetmark.enrich import Enrichment, store_enrichment, targets
from facetmark.enrich.prompts import resolve_summary_language, summary_prompt_hash
from facetmark.fetch import safety
from facetmark.fetch import store as fetchstore
from facetmark.fetch.client import BatchResult, FetchResult, Verdict, fetch_many
from facetmark.fetch.extract import CONFIGURATION_ERROR
from facetmark.providers import Provider, ProviderError


@pytest.fixture()
def client(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "reading", embed_dim=8,
                        privacy_excluded_domains=("private.test",),
                        health_enable_external=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("A reading job must not construct a combined provider")

    monkeypatch.setattr(admin, "get_provider", forbidden)
    fake_fetch(monkeypatch)
    with TestClient(create_app(settings), client=("127.0.0.1", 40001)) as test:
        test.headers["Authorization"] = f"Bearer {test.app.state.fm.token}"
        yield test


def save(client, name, *, url=None, body=None, enriched=False):
    state = client.app.state.fm
    bid = service.save_bookmark(
        state.conn, url or f"https://reading.test/{name}", title=name, tags=["personaltag"],
        settings=state.settings,
    )["bookmark_id"]
    if body is not None:
        fetchstore.store_body(state.conn, bid, body=body)
    if enriched:
        target = targets(state.conn, ids=[bid], force=True)[0]
        store_enrichment(state.conn, target,
                         Enrichment(summary=f"oldsummary {name}", intent_queries=[f"oldquery {name}"]),
                         model="old-chat", language=resolve_summary_language(state.settings.summary_language),
                         prompt_hash=summary_prompt_hash(resolve_summary_language(state.settings.summary_language),
                                                         state.settings.summary_prompt))
    service.sync_fts_tag_refresh(state.conn, bid)
    state.conn.commit()
    return bid


def vectors(client, bids):
    conn = client.app.state.fm.conn
    ensure_vec_tables(conn, 8, "old-embedding")
    for bid in bids:
        upsert_content_vector(conn, bid, [0.1] * 8, text_hash="old-fingerprint")
        for row in conn.execute("SELECT id FROM intent_query WHERE bookmark_id=?", (bid,)):
            upsert_intent_vector(conn, row["id"], [0.1] * 8)
    if len(bids) > 1:
        conn.execute("INSERT INTO edge(src,dst,kind,weight) VALUES(?,?,'semantic',0.4)", bids[:2])
    conn.commit()


def fake_fetch(monkeypatch, *, bodies=None, failures=()):
    contacted = []

    async def fetch_many(urls, *, on_result, **kwargs):
        results = []
        for url in urls:
            contacted.append(url)
            result = FetchResult(
                url=url, verdict=Verdict.REFUSED if url in failures else Verdict.OK,
                body=(bodies or {}).get(url, "Fresh synthetic body with searchable text."),
                http_status=403 if url in failures else 200, extractor="test",
            )
            on_result(result)
            results.append(result)
        return BatchResult(results)

    monkeypatch.setattr(fetchstore, "fetch_many", fetch_many)
    return contacted


def wait_job(client, timeout=5, *, after_run=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get("/admin/job").json()
        if job["state"] != "running" and job.get("run_id") != after_run:
            return job
        time.sleep(0.01)
    raise AssertionError(f"Reading job did not settle: {job}")


def configure_chat(client, monkeypatch, *, fail=False, payload=None):
    state = client.app.state.fm
    state.settings = state.settings.model_copy(update={
        "chat_base_url": "https://chat.test/v1", "chat_api_key": "synthetic-secret",
        "embed_api_key": "", "embed_backend": "local", "local_embed_path": "",
    })
    admin.remember_probe(state.probe_results, "chat", admin.probe_fingerprint(state.settings, "chat"),
                         {"ok": True, "model": state.settings.chat_model}, state.settings)
    instances = []

    class ChatOnly(Provider):
        name = "chat-only-test"

        def __init__(self, settings):
            super().__init__(settings)
            self.prompts = []
            self.closed = False
            instances.append(self)

        async def chat_json(self, system, user):
            self.prompts.append(user)
            if fail and (fail is True or fail in user):
                raise ProviderError("failure synthetic-secret")
            if callable(payload):
                return payload(system, user)
            if payload is not None:
                return payload
            return {"title": "Generated reading title", "summary": "A fresh reading summary.", "topics": ["reading"],
                    "intent_queries": ["new reading question"]}

        async def embed(self, texts):
            raise AssertionError("Standalone summaries cannot call embeddings")

        async def aclose(self):
            self.closed = True

    monkeypatch.setattr(admin, "OpenAICompatibleProvider", ChatOnly)
    return instances


def test_fetch_needs_no_model_or_embedding_apply_and_respects_selection(client, monkeypatch):
    selected = save(client, "selected")
    cached = save(client, "cached", body="Cached page")
    private = save(client, "private", url="https://private.test/item")
    other = save(client, "other")
    contacted = fake_fetch(monkeypatch)
    state = client.app.state.fm
    state.pending_settings["embed_dim"] = 16
    started = client.post("/admin/jobs/start", json={
        "mode": "fetch", "bookmark_ids": [selected, cached, private],
    })
    assert started.status_code == 200, started.text
    job = wait_job(client)
    assert job["state"] == "done", job
    assert job["planned"] == job["done"] == ["fetch"]
    assert job["items"] == {"done": 1, "total": 1, "failed": 0}
    assert job["params"]["mode"] == "fetch"
    assert job["params"]["bookmark_ids"] == [selected, cached, private]
    assert contacted == ["https://reading.test/selected"]
    assert not state.conn.execute("SELECT 1 FROM enrichment").fetchone()
    assert not state.conn.execute("SELECT 1 FROM content WHERE bookmark_id=?", (other,)).fetchone()
    assert client.get("/quick?q=personaltag").json()["total"] == 4


def test_refetch_retires_only_changed_data_and_keeps_failed_cached_content(client, monkeypatch):
    changed = save(client, "changed", body="Old body", enriched=True)
    same = save(client, "same", body="Unchanged body", enriched=True)
    failed = save(client, "failed", body="Keep this cached body", enriched=True)
    other = save(client, "other", body="Other body", enriched=True)
    vectors(client, [changed, same, failed, other])
    fake_fetch(monkeypatch, bodies={"https://reading.test/same": "Unchanged body"},
               failures={"https://reading.test/failed"})
    response = client.post("/admin/jobs/start", json={
        "mode": "fetch", "bookmark_ids": [changed, same, failed], "force": True,
    })
    assert response.status_code == 200
    job = wait_job(client)
    assert job["state"] == "partial", job
    assert job["stages"][0]["value"]["failed"] == 1
    conn = client.app.state.fm.conn
    record = client.get(f"/bookmark/{changed}?body=true").json()
    assert record["summary"] == "oldsummary changed" and record["summary_stale"]
    assert not conn.execute("SELECT 1 FROM intent_query WHERE bookmark_id=?", (changed,)).fetchone()
    assert {r[0] for r in conn.execute("SELECT bookmark_id FROM vec_content")} == {same, failed, other}
    assert not conn.execute("SELECT 1 FROM edge WHERE src=? OR dst=?", (changed, changed)).fetchone()
    assert conn.execute("SELECT body_text FROM content WHERE bookmark_id=?", (failed,)).fetchone()[0] == "Keep this cached body"
    assert {r[0] for r in conn.execute("SELECT bookmark_id FROM enrichment")} == {changed, same, failed, other}
    assert client.get("/quick?q=oldsummary").json()["total"] == 4
    hit = client.get("/quick?q=oldsummary").json()["hits"]
    assert next(item["body_excerpt"] for item in hit if item["bookmark_id"] == changed) == "Fresh synthetic body with searchable text."
    assert client.get("/quick?q=personaltag").json()["total"] == 4


def test_selected_summary_uses_chat_only_and_retires_stale_vectors(client, monkeypatch):
    selected = save(client, "selected", body="A cached article", enriched=True)
    other = save(client, "other", body="A separate article", enriched=True)
    private = save(client, "private", url="https://private.test/item")
    vectors(client, [selected, other])
    contacted = fake_fetch(monkeypatch)
    instances = configure_chat(client, monkeypatch)
    state = client.app.state.fm
    state.pending_settings["embed_dim"] = 16
    response = client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [selected, private], "confirmed": True, "force": True,
    })
    assert response.status_code == 200, response.text
    job = wait_job(client)
    assert job["state"] == "done", job
    assert job["planned"] == job["done"] == ["enrich"]
    assert job["params"]["fetch"] is True and not contacted
    assert job["items"] == {"done": 1, "total": 1, "failed": 0}
    assert len(instances) == 1 and len(instances[0].prompts) == 1
    assert instances[0].settings.base_url == "https://chat.test/v1"
    assert instances[0].settings.api_key == "synthetic-secret"
    assert instances[0].closed
    conn = state.conn
    assert {r[0] for r in conn.execute("SELECT bookmark_id FROM vec_content")} == {other}
    assert conn.execute("SELECT summary,basis FROM enrichment WHERE bookmark_id=?", (selected,)).fetchone()[:] == ("A fresh reading summary.", "body")
    assert conn.execute("SELECT summary FROM enrichment WHERE bookmark_id=?", (other,)).fetchone()[0] == "oldsummary other"
    assert conn.execute("SELECT text,kept FROM intent_query WHERE bookmark_id=?", (selected,)).fetchone()[:] == ("new reading question", 0)
    assert client.get("/quick?q=personaltag").json()["total"] == 3


def test_summary_requires_only_chat_test_and_consent(client, monkeypatch):
    bid = save(client, "uncached")
    fetched = []
    source = "The backup tool verifies each snapshot before restoring files."

    def website(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        fetched.append(str(request.url))
        return httpx.Response(200, headers={"content-type": "text/html"},
                              text=f"<html><body><article><p>{source}</p></article></body></html>")

    async def fetch_fixture(urls, *, client=None, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(website)) as transport:
            return await fetch_many(urls, client=transport, **kwargs)

    monkeypatch.setattr(fetchstore, "fetch_many", fetch_fixture)
    body = {"mode": "summarize", "bookmark_ids": [bid]}
    assert client.post("/admin/jobs/start", json={**body, "confirmed": True}).status_code == 409
    instances = configure_chat(client, monkeypatch)
    assert client.post("/admin/jobs/start", json=body).status_code == 400
    state = client.app.state.fm
    state.probe_results.clear()
    assert client.post("/admin/jobs/start", json={**body, "confirmed": True}).status_code == 409
    admin.remember_probe(state.probe_results, "chat", admin.probe_fingerprint(state.settings, "chat"),
                         {"ok": True, "model": state.settings.chat_model}, state.settings)
    assert client.post("/admin/jobs/start", json={**body, "confirmed": True}).status_code == 200
    job = wait_job(client)
    assert job["state"] == "done", job
    assert len(instances[0].prompts) == 1
    assert fetched == ["https://reading.test/uncached"]
    assert source in instances[0].prompts[0]
    assert state.conn.execute("SELECT basis FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()[0] == "body"


def test_batch_summary_filters_configuration_and_uses_an_official_description(client, monkeypatch):
    description = "This catalog lets teams organize saved reports and find them by product or by date."
    raw = '{"pageType":"Landing","accessToken":null,"featureFlags":[{"name":"hiddenFlag"}]}'
    invalid = save(client, "config")
    usable = save(client, "catalog")
    payloads = {
        "/config": httpx.Response(200, text=raw, headers={"content-type": "text/plain"}),
        "/catalog": httpx.Response(200, html=f'<title>Catalog</title><meta name="description" content="{description}">'),
    }

    async def fetch_fixture(urls, *, client=None, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: payloads[req.url.path])) as transport:
            return await fetch_many(urls, client=transport, **kwargs)

    monkeypatch.setattr(fetchstore, "fetch_many", fetch_fixture)
    instances = configure_chat(client, monkeypatch, payload={
        "title": "Catalog", "summary": description, "key_points": ["Organize reports", "Find reports", "Extra point"],
    })
    response = client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True})
    assert response.status_code == 200, response.text
    assert wait_job(client)["state"] == "partial"
    assert len(instances[0].prompts) == 1 and description in instances[0].prompts[0]
    assert "publisher's page description" in instances[0].prompts[0] and raw not in instances[0].prompts[0]
    good = client.get(f"/bookmark/{usable}?body=true").json()
    assert good["summary"] and good["indexed"]["summary_basis"] == "description"
    assert good["key_points"] == ["Organize reports", "Find reports"]
    assert good["source_description"] == description and good["body_text"] == ""
    bad = client.get(f"/bookmark/{invalid}?body=true").json()
    assert bad["indexed"]["error"] == CONFIGURATION_ERROR and not bad["body_text"] and not bad["summary"]


def test_short_source_reviews_new_price_and_weekday_claims_once(client, monkeypatch):
    ticket = save(client, "tickets", body="The theater sells tickets on Mondays. Collect them at the box office.")
    free = save(client, "entry", body="Admission at the gallery is free on Sundays.")

    def answer(system, user):
        if "verbatim" in system:
            request = json.loads(user)
            assert "Simplified Chinese" in system
            assert request == {"1": "The theater sells tickets on Mondays.", "2": "Collect them at the box office."}
            assert "免费" not in user and "周六" not in user
            return {"1": "周一售票。", "2": "在票房领取。"}
        if "theater sells" in user:
            return {"title": "剧院售票", "summary": "周一免费领票，周六截止。", "topics": ["戏剧"],
                    "intent_queries": ["剧院在哪领票"]}
        return {"title": "画廊开放", "summary": "画廊周日免费入场。"}

    instances = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "summary_language": "zh", "confirmed": True}).is_success
    assert wait_job(client)["items"] == {"done": 2, "failed": 0, "total": 2}
    assert len(instances[0].prompts) == 3
    ready = {row["bookmark_id"]: row for row in client.get("/bookmarks?status=done").json()["items"]}
    assert ready[ticket]["summary"] == "周一售票。 在票房领取。"
    assert ready[free]["summary"] == "画廊周日免费入场。"


def test_publisher_title_reaches_model_separately_from_saved_name_and_body(client, monkeypatch):
    bid = save(client, "My shortcut")
    body = "Focused. A self-hosted bookmark manager with a REST API and multi-user sharing."
    conn = client.app.state.fm.conn
    fetchstore.store_body(conn, bid, body=body, title="CedarShelf", extractor="trafilatura")
    conn.commit()
    models = configure_chat(client, monkeypatch)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"]["failed"] == 0
    metadata, source = models[0].prompts[0].split("<<<PAGE>>>\n", 1)
    assert "CedarShelf" in metadata and "My shortcut" in metadata and source == body
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["title"] == "My shortcut" and record["body_text"] == body


def test_review_rejects_repeated_price_claim_and_unmatched_quote(client, monkeypatch):
    source = "Volunteers meet every Thursday at 19:00. Visitors may bring a damaged umbrella without an appointment."
    bid = save(client, "repair", body=source)
    def answer(system, user):
        if "verbatim" not in system:
            return {"title": "免费修伞", "summary": "志愿者周四晚免费修伞。", "key_points": ["免费维修服务"]}
        return {"sentences": [
            {"source": "Volunteers meet every Thursday at 19:00.", "translation": "志愿者每周四19:00见面。"},
            {"source": "Visitors may bring a damaged umbrella without an appointment.", "translation": "提供免费修伞服务。"},
            {"source": "Visitors must book online.", "translation": "访客要提前在网上预约。"},
        ]}
    instances = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"] == {"done": 1, "failed": 0, "total": 1}
    record = client.get(f"/bookmark/{bid}").json()
    assert record["ai_title"] == record["summary"] == "志愿者每周四19:00见面。"
    assert not record["key_points"] and len(instances[0].prompts) == 2


def test_review_preserves_daily_schedules_only_when_the_timed_source_supports_them(client, monkeypatch):
    weekly = save(client, "clinic", body="The clinic opens on Wednesdays.")
    daily = save(client, "desk", body="The desk opens every day. On Saturday it opens at noon.")
    def answer(system, user):
        if "verbatim" in system:
            return {"sentences": [{"source": "The clinic opens on Wednesdays.", "translation": "诊所周三开放。"}]}
        if "clinic opens" in user:
            return {"title": "诊所开放", "summary": "诊所每天开放四次，周三也开放。"}
        return {"title": "服务台", "summary": "服务台每天开放，周六中午开门。"}
    models = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"] == {"done": 2, "failed": 0, "total": 2}
    assert client.get(f"/bookmark/{weekly}").json()["summary"] == "诊所周三开放。"
    assert client.get(f"/bookmark/{daily}").json()["summary"] == "服务台每天开放，周六中午开门。"
    assert len(models[0].prompts) == 3


def test_review_without_supported_text_keeps_previous_summary(client, monkeypatch):
    bid = save(client, "library", body="The library lends telescopes on Friday.", enriched=True)
    configure_chat(client, monkeypatch, payload=lambda system, user: (
        {"sentences": [{"source": "The library lends telescopes on Friday.", "translation": "周六归还。"}]}
        if "verbatim" in system else {"title": "望远镜", "summary": "周六归还望远镜。"}))
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "bookmark_ids": [bid],
                       "force": True, "confirmed": True}).is_success
    assert wait_job(client)["items"]["failed"] == 1
    record = client.get(f"/bookmark/{bid}").json()
    assert record["summary"] == "oldsummary library" and record["summary_error"]


def test_review_restores_unambiguous_source_clock_and_omits_ambiguous_changes(client, monkeypatch):
    bid = save(client, "workshop", body="The workshop opens at 19:00. Doors close at 21:30. Staff meet at 16:00 and 18:00.")
    def answer(system, user):
        if "verbatim" in system:
            return {"1": "工作坊下午5点开放。", "2": "21:30 关门。", "3": "员工在17:00或20:30碰面。"}
        return {"title": "工作坊营业时间", "summary": "工作坊下午 5 点开放，21:30 关门。"}
    models = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"] == {"done": 1, "failed": 0, "total": 1}
    assert client.get(f"/bookmark/{bid}").json()["summary"] == "工作坊19:00开放。 21:30 关门。"
    assert len(models[0].prompts) == 2


@pytest.mark.parametrize("legacy_summary", [True, False])
def test_short_source_pairs_dates_with_the_action_that_has_the_date(client, monkeypatch, legacy_summary):
    source = "Collect your instrument on Monday and return it to the counter."
    bid = save(client, "rental", body=source)
    def answer(system, user):
        if legacy_summary and "verbatim" not in system:
            return {"title": "乐器借用", "summary": "周一领取乐器，周一晚上归还到柜台。", "topics": ["乐器"]}
        return {"title": "乐器借用", "sentences": [
            {"source": "Collect your instrument on Monday", "translation": "周一领取乐器。"},
            {"source": "return it to the counter", "translation": "周一晚上归还到柜台。"},
            {"source": "return it to the counter", "translation": "归还至柜台。"},
        ], "intent_queries": ["怎样领取乐器"], "topics": ["乐器"]}
    models = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"]["failed"] == 0
    record = client.get(f"/bookmark/{bid}").json()
    assert record["summary"] == "周一领取乐器。 归还至柜台。"
    assert record["topics"] == ["乐器"] and len(models[0].prompts) == (2 if legacy_summary else 1)


def test_short_reply_with_title_and_points_but_no_summary_uses_source_translation(client, monkeypatch):
    source = "Readers collect the telescope on Friday and return it to the science desk."
    bid = save(client, "books", body=source)
    def answer(system, user):
        if "verbatim" in system:
            return {"sentences": [
                {"source": "Readers collect the telescope on Friday", "translation": "读者周五领取望远镜。"},
                {"source": "return it to the science desk", "translation": "归还至科学服务台。"},
            ]}
        return {"title": "图书馆望远镜", "key_points": ["周五领取，周六归还。"],
                "topics": ["望远镜"], "intent_queries": ["在哪里借望远镜"]}
    models = configure_chat(client, monkeypatch, payload=answer)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    assert wait_job(client)["items"]["failed"] == 0
    record = client.get(f"/bookmark/{bid}").json()
    assert record["summary"] == "读者周五领取望远镜。 归还至科学服务台。"
    assert record["topics"] == ["望远镜"] and not record["key_points"]
    assert len(models[0].prompts) == 2


@pytest.mark.skipif(os.environ.get("FACETMARK_RENDER_TEST") != "1", reason="requires isolated Chromium")
def test_one_summary_batch_renders_public_pages_and_preserves_specific_failures(client, monkeypatch):
    paths = ("article", "app", "description", "challenge", "gone")
    ids = {path: save(client, path) for path in paths}
    private = save(client, "excluded", url="https://private.test/excluded")
    article = "A static article explains how to restore a library from its last backup."
    dynamic = "The interactive course catalog lists lessons, instructors and workshops."
    description = "The publisher lists library opening hours, events, and reading groups in this directory."
    visits = []

    def website(request):
        assert request.url.host == "reading.test"
        path = request.url.path
        visits.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /restricted")
        if path == "/article":
            return httpx.Response(200, html=f"<article><p>{article}</p></article>")
        if path == "/app":
            return httpx.Response(200, html='<title>Course catalog</title><meta name="description" '
                                  'content="The course catalog introduction for visiting students."><main></main>'
                                  '<noscript>Enable JavaScript</noscript><script src="/catalog.js"></script>')
        if path == "/catalog.js":
            return httpx.Response(200, headers={"content-type": "text/javascript"}, text=
                "fetch('/restricted'); fetch('/catalog-data').then(r=>r.text()).then(t=>"
                "setTimeout(()=>document.querySelector('main').textContent=t,300));")
        if path == "/catalog-data":
            return httpx.Response(200, text=dynamic)
        if path == "/description":
            return httpx.Response(200, html=f'<meta name="description" content="{description}">')
        if path == "/challenge":
            return httpx.Response(202, headers={"x-amzn-waf-action": "challenge"},
                                  html='<script src="/verification.js"></script>')
        assert path == "/gone"
        return httpx.Response(404)

    async def fetch_fixture(urls, *, client=None, **kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(website)) as transport:
            return await fetch_many(urls, client=transport, **kwargs)

    monkeypatch.setattr(fetchstore, "fetch_many", fetch_fixture)
    instances = configure_chat(client, monkeypatch)
    response = client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True,
                           "request_id": "one-click-public-capture"})
    assert response.status_code == 200, response.text
    job = wait_job(client, timeout=45)
    records = {name: client.get(f"/bookmark/{bid}?body=true").json() for name, bid in ids.items()}
    assert job["items"] == {"done": 5, "total": 5, "failed": 2}, {k: v["indexed"] for k, v in records.items()}
    prompts = instances[0].prompts
    assert len(prompts) == 3
    for path, text in (("article", article), ("app", dynamic), ("description", description)):
        assert any(text in p for p in prompts), (path, visits, records[path]["indexed"], records[path]["source_description"])
    assert dynamic in records["app"]["body_text"] and visits.count("/app") == 1
    assert records["description"]["source_description"] == description and not records["description"]["body_text"]
    assert records["challenge"]["indexed"]["error"] == "Website verification required"
    assert records["gone"]["indexed"]["error"] == "HTTP 404"
    assert not (set(visits) & {"/excluded", "/restricted", "/verification.js"})
    assert not client.get(f"/bookmark/{private}").json()["summary"]
    with db.open_db(client.app.state.fm.settings.db_path) as reopened:
        assert reopened.execute("SELECT count(*) FROM enrichment").fetchone()[0] == 3


def test_upgrade_clears_saved_bootstrap_data_and_keeps_bookmarks_and_summaries(client):
    bid = save(client, "previous", body="Previously accepted source", enriched=True)
    conn = client.app.state.fm.conn
    raw = '{"pageType":"Landing","csrf":null,"featureFlags":[{"name":"hiddenFlag"}]}'
    conn.execute("UPDATE content SET body_text=?,body_seg=? WHERE bookmark_id=?", (raw, raw, bid))
    service.sync_fts_tag_refresh(conn, bid)
    assert client.get("/quick?q=hiddenFlag").json()["hits"]
    conn.execute("ALTER TABLE content DROP COLUMN source_title")
    db.set_meta(conn, "schema_version", "17")
    conn.commit()
    applied, _ = db.apply_pending(conn, backup=False)
    assert [migration.version for migration in applied] == list(range(18, db.SCHEMA_VERSION + 1))
    assert conn.execute("SELECT source_title FROM content WHERE bookmark_id=?", (bid,)).fetchone()[0] == ""
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["indexed"]["error"] == CONFIGURATION_ERROR and not record["body_text"]
    assert record["summary"] == "oldsummary previous" and record["summary_stale"]
    assert not client.get("/quick?q=hiddenFlag").json()["hits"]
    assert client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()["total"] == 1


def test_failed_fetch_keeps_old_summary_and_continues_automatically_when_source_arrives(client, monkeypatch):
    url = "https://reading.test/blocked"
    bid = save(client, "blocked", enriched=True)
    cached = save(client, "cached", body="Already saved source text.")
    assert client.get("/bookmarks?status=done").json()["total"] == 1
    assert client.get("/bookmarks?status=pending").json()["total"] == 1
    saved = client.get("/bookmarks?status=done").json()["items"][0]
    assert saved["bookmark_id"] == bid and saved["summary_basis"] == "title"
    assert saved["summary"] == "oldsummary blocked"
    hit = client.get("/quick?q=blocked").json()["hits"][0]
    assert hit["bookmark_id"] == bid and hit["summary"] == saved["summary"]
    assert hit["summary_basis"] == "title"
    original = client.get(f"/bookmark/{bid}?body=true").json()
    assert original["summary"] == saved["summary"]
    assert original["indexed"]["summary_basis"] == "title"
    contacted = fake_fetch(monkeypatch, failures=(url,))
    instances = configure_chat(client, monkeypatch)
    preview = client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()
    assert preview["total"] == 2
    response = client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid, cached], "confirmed": True,
    })
    assert response.status_code == 200, response.text
    first = wait_job(client)
    assert first["state"] == "partial" and first["items"] == {"total": 2, "done": 2, "failed": 1}
    assert contacted == [url]
    assert len(instances[0].prompts) == 1 and "Already saved source text." in instances[0].prompts[0]
    record = client.get(f"/bookmark/{bid}?body=true").json()
    indexed = record["indexed"]
    assert indexed["error"] and indexed["browser_pending"]
    assert record["summary_error"] == "No source text available to summarize"
    assert client.get("/bookmarks?status=failed").json()["items"][0]["bookmark_id"] == bid
    assert client.get("/bookmarks?status=done").json()["items"][0]["bookmark_id"] == cached
    assert client.get("/bookmarks?status=failed").json()["items"][0]["summary"] == saved["summary"]

    source = f"/admin/library/bookmarks/{bid}/source"
    pasting = {"url": url, "body": "Source text recovered before resume."}
    assert client.post(source, json={**pasting, "url": "https://reading.test/elsewhere"}).status_code == 409
    assert client.post(source, json={**pasting, "body": "  "}).status_code == 422
    assert client.post(source, json=pasting).status_code == 200
    resumed = wait_job(client, after_run=first["run_id"])
    assert resumed["id"] == first["id"] and resumed["state"] == "done"
    assert client.post(source, json=pasting).status_code == 200
    assert client.post(source, json={**pasting, "body": "Do not replace saved text."}).status_code == 409
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["body_text"] == pasting["body"] and record["summary"] == "A fresh reading summary."
    assert not record["indexed"]["error"] and not record["indexed"]["browser_pending"]
    assert contacted == [url]
    assert len(instances[1].prompts) == 1 and "Source text recovered before resume." in instances[1].prompts[0]
    assert client.get(f"/bookmark/{bid}").json()["indexed"]["summary_basis"] == "body"


def test_queue_delivery_only_continues_the_accepted_bookmark_once(client, monkeypatch):
    bids = [save(client, name) for name in ("recoverable", "still-missing")]
    urls = ["https://reading.test/recoverable", "https://reading.test/still-missing"]
    contacted = fake_fetch(monkeypatch, failures=urls)
    instances = configure_chat(client, monkeypatch)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).status_code == 200
    first = wait_job(client)
    assert first["items"]["failed"] == 2 and not instances[0].prompts
    item = next(x for x in client.get("/queue/next?n=2").json()["items"] if x["bookmark_id"] == bids[0])
    body = {"bookmark_id": bids[0], "lease_id": item["lease_id"], "source_url": urls[0],
            "body": "A newly rendered course syllabus lists its weekly assignments.", "request_id": "source-in-queue"}
    assert client.post("/queue/complete", json=body).json()["stored"]
    assert client.post("/queue/complete", json=body).json()["stored"]
    resumed = wait_job(client, after_run=first["run_id"])
    assert resumed["id"] == first["id"] and resumed["items"] == {"total": 2, "done": 2, "failed": 1}
    assert sorted(contacted) == sorted(urls) and len(instances) == 2
    assert len(instances[1].prompts) == 1 and body["body"] in instances[1].prompts[0]
    assert not client.get(f"/bookmark/{bids[1]}").json()["summary"]


def test_ready_source_survives_restart_and_only_uses_the_accepted_connection(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, use_mock_provider=True)
    url = "https://reading.test/restart-capture"
    contacted = fake_fetch(monkeypatch, failures=[url])
    peer = ("127.0.0.1", 40001)
    recovered = "The source saved before restarting contains the final course syllabus."
    with TestClient(create_app(settings), client=peer) as client:
        state = client.app.state.fm
        client.headers["Authorization"] = f"Bearer {state.token}"
        bid = save(client, "restart-capture")
        cached = save(client, "cached-success", body="This source was summarized in the first run.")
        assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).status_code == 200
        first = wait_job(client)
        assert first["items"]["failed"] == 1
        old_summary = client.get(f"/bookmark/{cached}").json()["summary"]
        state.health_running = True  # The accepted delivery must wait for the active check.
        assert client.post(f"/admin/library/bookmarks/{bid}/source", json={"url": url, "body": recovered}).is_success
    from facetmark.processing import ready_summaries
    conn = db.open_db(settings.db_path)
    try:
        assert ready_summaries(conn, "different-connection") is None
        assert ready_summaries(conn, admin.probe_fingerprint(settings, "chat")) == (first["id"], [bid])
    finally:
        conn.close()
    with TestClient(create_app(settings), client=peer) as client:
        client.headers["Authorization"] = f"Bearer {client.app.state.fm.token}"
        resumed = wait_job(client, after_run=first["run_id"])
        assert resumed["id"] == first["id"] and resumed["state"] == "done"
        assert recovered in client.get(f"/bookmark/{bid}").json()["summary"]
        assert client.get(f"/bookmark/{cached}").json()["summary"] == old_summary and contacted == [url]


def test_extension_can_deliver_an_already_deferred_page_during_a_summary_batch(client, monkeypatch):
    state = client.app.state.fm
    state.settings.enrich_concurrency = 1
    waiting, release = threading.Event(), threading.Event()
    bid = save(client, "first")
    save(client, "second")
    first_url = "https://reading.test/first"
    contacted = fake_fetch(monkeypatch, failures=[first_url])
    original = fetchstore.fetch_many

    async def hold_second(urls, **kwargs):
        if any(url.endswith("/second") for url in urls):
            waiting.set()
            while not release.is_set():
                await asyncio.sleep(.01)
        return await original(urls, **kwargs)

    monkeypatch.setattr(fetchstore, "fetch_many", hold_second)
    instances = configure_chat(client, monkeypatch)
    assert client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True}).is_success
    try:
        assert waiting.wait(5)
        run_id = client.get("/admin/job").json()["run_id"]
        item, = client.get("/queue/next").json()["items"]
        assert item["bookmark_id"] == bid
        response = client.post("/queue/complete", json={"bookmark_id": bid, "source_url": first_url,
                               "lease_id": item["lease_id"], "body": "Recovered page content."})
        assert response.is_success and response.json()["stored"]
    finally:
        release.set()
    assert wait_job(client, after_run=run_id)["state"] == "done"
    assert contacted.count(first_url) == 1 and sum(len(instance.prompts) for instance in instances) == 2


def test_manually_provided_source_respects_privacy_exclusions(client):
    url = "https://private.test/source"
    bid = save(client, "private", url=url)
    response = client.post(f"/admin/library/bookmarks/{bid}/source", json={"url": url, "body": "Private text"})
    assert response.status_code == 409
    assert not client.get(f"/bookmark/{bid}?body=true").json().get("body_text")


def test_source_from_the_open_browser_can_replace_an_empty_fetch_in_a_reading_task(client, monkeypatch):
    bid = save(client, "browser-reading", enriched=True)
    conn = client.app.state.fm.conn
    fetchstore.enqueue_for_browser(conn, bid, reason="empty")
    conn.commit()
    source = "The reader opened the page and saved this rendered lesson."
    payload = {"url": "https://reading.test/browser-reading", "title": "Browser page",
               "source_text": source, "request_id": "capture-source"}
    for _ in range(2):
        response = client.post("/bookmark/source", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["bookmark_id"] == bid and response.json()["source_saved"]
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["body_text"] == source and not record["indexed"]["browser_pending"]
    assert record["summary"] == "oldsummary browser-reading"
    assert client.post("/bookmark/source", json={**payload, "request_id": "replace-source",
                       "source_text": "Unrelated browser page."}).status_code == 409
    private = client.post("/bookmark/source", json={**payload, "request_id": "private-source",
                          "url": "https://private.test/reading"})
    assert private.status_code == 409
    assert client.get("/bookmarks", params={"domain": "private.test"}).json()["total"] == 0
    contacted = fake_fetch(monkeypatch)
    instances = configure_chat(client, monkeypatch)
    response = client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid], "confirmed": True,
    })
    assert response.status_code == 200, response.text
    assert wait_job(client)["state"] == "done" and contacted == []
    assert len(instances[0].prompts) == 1 and source in instances[0].prompts[0]


def test_summary_job_uses_the_saved_opt_in_for_fake_ip(client, monkeypatch):
    monkeypatch.setattr(safety, "system_proxy_endpoint", lambda: None)
    async def resolve(_host, _port):
        return ["198.18.0.42"]

    queries = []

    def lookup(request):
        queries.append((request.url.params["name"], request.url.params["type"]))
        answer = [{"type": 1, "data": "93.184.216.34"}] if request.url.params["type"] == "A" else []
        return httpx.Response(200, json={"Status": 0, "Answer": answer})

    network = []
    source = b"The saved setting let the summary job fetch the original text."

    async def connect(_backend, host, port, **_kwargs):
        network.append((host, port))
        return httpcore.AsyncMockStream([
            b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: "
            + str(len(source)).encode() + b"\r\n\r\n" + source,
        ])

    monkeypatch.setattr(fetchstore, "fetch_many", fetch_many)
    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    monkeypatch.setattr(safety, "system_proxy_dns_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lookup), trust_env=False,
    ))
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    bid = save(client, "fake-ip", url="https://example.com/fake-ip-fixture")
    instances = configure_chat(client, monkeypatch)
    task = {"mode": "summarize", "bookmark_ids": [bid], "confirmed": True}
    assert client.post("/admin/jobs/start", json=task).status_code == 200
    assert wait_job(client)["state"] == "partial"
    assert not queries and not network and not instances[0].prompts

    assert client.put("/admin/settings", json={"values": {"fetch_fake_ip_dns": True}}).status_code == 200
    assert client.post("/admin/jobs/start", json=task).status_code == 200
    assert wait_job(client)["state"] == "done"
    assert queries and set(queries) == {("example.com", "A"), ("example.com", "AAAA")}
    assert network and set(network) == {("93.184.216.34", 443)}
    detail = client.get(f"/bookmark/{bid}?body=true").json()
    assert detail["body_text"] == source.decode()
    assert detail["indexed"]["summary_basis"] == "body"
    assert len(instances[1].prompts) == 1 and source.decode() in instances[1].prompts[0]


def test_chat_probe_does_not_construct_an_embedding_provider(client, monkeypatch):
    instances = configure_chat(client, monkeypatch)
    result = client.post("/admin/settings/test", json={"channel": "chat"})
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True, result.json()
    assert len(instances) == 1 and instances[0].closed


def test_generated_title_is_separate_searchable_and_exported_with_its_language(client, monkeypatch):
    bid = save(client, "Original English title", body="Saved source text.")
    instances = configure_chat(client, monkeypatch)
    preview = client.post("/admin/jobs/preview", json={"mode": "summarize", "summary_language": "zh"}).json()
    started = client.post("/admin/jobs/start", json={
        "mode": "summarize", "summary_language": "zh", "confirmed": True,
        "preview_revision": preview["revision"], "preview_prompt_hash": preview["prompt_hash"],
    })
    assert started.status_code == 200, started.text
    assert wait_job(client)["state"] == "done"
    assert "OUTPUT_LANGUAGE: zh" in instances[0].prompts[0]
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["title"] == "Original English title"
    assert record["ai_title"] == "Generated reading title"
    assert record["summary_language"] == "zh"
    assert record["body_text"] == "Saved source text."
    hits = client.get("/quick?q=Generated").json()["hits"]
    assert hits[0]["bookmark_id"] == bid and hits[0]["ai_title"] == record["ai_title"]
    listed = client.get("/bookmarks?sort=title").json()["items"][0]
    assert listed["ai_title"] == record["ai_title"] and listed["title"] == record["title"]
    exported = service.export_reading_data(client.app.state.fm.conn, [bid])[bid]["derived"]
    assert exported["ai_title"] == record["ai_title"]
    assert exported["summary_language"] == "zh"
    assert exported["prompt_hash"] == preview["prompt_hash"]


def test_saved_language_and_custom_prompt_invalidate_completed_summaries_without_retesting_chat(client, monkeypatch):
    bid = save(client, "cached language", body="English source", enriched=True)
    instances = configure_chat(client, monkeypatch)
    original = client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()
    assert original["total"] == 0
    custom = "Focus on practical steps. Keep {literal braces} and examples concise."
    saved = client.put("/admin/settings", json={"values": {"summary_language": "en", "summary_prompt": custom}})
    assert saved.status_code == 200, saved.text
    assert client.get("/admin/setup-status").json()["channels"]["chat"]["tested"]
    assert client.get("/admin/setup-status").json()["summary_language"] == "en"
    preview = client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()
    assert preview["total"] == 1 and preview["prompt_hash"] != original["prompt_hash"]
    started = client.post("/admin/jobs/start", json={
        "mode": "summarize", "confirmed": True, "preview_revision": preview["revision"],
        "preview_prompt_hash": preview["prompt_hash"],
    })
    assert started.status_code == 200, started.text
    finished = wait_job(client)
    assert finished["state"] == "done" and finished["params"]["summary_language"] == "en"
    assert finished["params"]["summary_prompt"] == custom
    assert custom in instances[0].prompts[0] and "OUTPUT_LANGUAGE: en" in instances[0].prompts[0]
    assert client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()["total"] == 0
    assert client.get(f"/bookmark/{bid}").json()["summary_language"] == "en"
    assert client.put("/admin/settings", json={"values": {"summary_prompt": ""}}).status_code == 200
    reset = client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()
    assert reset["total"] == 1 and reset["prompt_hash"] != preview["prompt_hash"]
    stale = client.post("/admin/jobs/start", json={
        "mode": "summarize", "confirmed": True, "preview_prompt_hash": preview["prompt_hash"],
    })
    assert stale.status_code == 409 and "Summary settings changed" in stale.text
    assert len(instances) == 1


def test_resume_keeps_original_language_and_prompt_after_preferences_change(client, monkeypatch):
    save(client, "retry same prompt")
    save(client, "completed same prompt")
    configure_chat(client, monkeypatch, fail="retry same prompt")
    started = client.post("/admin/jobs/start", json={
        "mode": "summarize", "confirmed": True, "summary_language": "en",
        "summary_prompt": "Original task writing instructions.",
    })
    assert started.status_code == 200
    previous = wait_job(client)
    assert previous["state"] == "partial"
    save(client, "added after original task")
    assert client.put("/admin/settings", json={"values": {
        "summary_language": "zh", "summary_prompt": "New task writing instructions.",
    }}).status_code == 200
    instances = configure_chat(client, monkeypatch)
    response = client.post("/admin/jobs/resume", json={"resume_id": previous["id"], "confirmed": True})
    assert response.status_code == 200, response.text
    assert wait_job(client)["state"] == "done"
    assert len(instances[0].prompts) == 1
    prompt = instances[0].prompts[0]
    assert "retry same prompt" in prompt and "OUTPUT_LANGUAGE: en" in prompt
    assert "Original task writing instructions." in prompt and "New task writing instructions." not in prompt


@pytest.mark.parametrize("payload", [{"summary_language": "zh-CN"}, {"summary_prompt": "x" * 10001}])
def test_summary_preferences_reject_invalid_saved_values(client, payload):
    assert client.put("/admin/settings", json={"values": payload}).status_code == 400


def test_builtin_prompt_remains_available_and_custom_instructions_do_not_replace_output_contract(client):
    from facetmark.enrich.prompts import build_user_prompt

    defaults = client.get("/admin/settings").json()["summary_prompt_defaults"]
    assert "中文标题" in defaults["zh"] and "title" in defaults["en"]
    prompt = build_user_prompt(title="Original title", url="https://reading.test/prompt", folder="",
                               body="Original source", n_queries=8, language="zh",
                               custom_prompt="Prefer numbered practical takeaways.")
    assert "Prefer numbered practical takeaways." in prompt
    assert '"title"' in prompt and '"intent_queries"' in prompt
    assert "Required target language: 简体中文" in prompt
    assert prompt.endswith("<<<PAGE>>>\nOriginal source")


@pytest.mark.parametrize("payload", [
    {"summary": "Incomplete replacement", "intent_queries": ["replacement query"]},
    {"title": "Incomplete replacement", "intent_queries": ["replacement query"]},
])
def test_incomplete_model_reply_keeps_previous_title_summary_queries_and_search_index(client, monkeypatch, payload):
    bid = save(client, "original saved title", body="Saved source text", enriched=True)
    state = client.app.state.fm
    state.conn.execute("UPDATE enrichment SET ai_title='previous generated title' WHERE bookmark_id=?", (bid,))
    service.sync_fts_tag_refresh(state.conn, bid)
    state.conn.commit()
    previous = dict(state.conn.execute("SELECT * FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone())
    queries = [tuple(row) for row in state.conn.execute("SELECT * FROM intent_query WHERE bookmark_id=?", (bid,))]
    instances = configure_chat(client, monkeypatch, payload=payload)
    response = client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid], "force": True, "confirmed": True,
    })
    assert response.status_code == 200, response.text
    job = wait_job(client)
    assert job["state"] == "partial" and job["items"] == {"done": 1, "total": 1, "failed": 1}
    assert dict(state.conn.execute("SELECT * FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()) == previous
    assert [tuple(row) for row in state.conn.execute("SELECT * FROM intent_query WHERE bookmark_id=?", (bid,))] == queries
    record = client.get(f"/bookmark/{bid}?body=true").json()
    assert record["ai_title"] == previous["ai_title"] and record["summary"] == previous["summary"]
    assert record["title"] == "original saved title" and record["body_text"] == "Saved source text"
    assert "generated title and summary" in record["summary_error"]
    assert client.get("/quick?q=previous").json()["hits"][0]["bookmark_id"] == bid
    assert len(instances[0].prompts) == 2  # one shorter-body retry; neither reply overwrites saved data


def test_summary_failure_is_partial_keeps_existing_summary_and_redacts_status(client, monkeypatch):
    bid = save(client, "failed", body="Saved page", enriched=True)
    vectors(client, [bid])
    instances = configure_chat(client, monkeypatch, fail=True)
    client.post("/admin/jobs/start", json={
        "mode": "summarize", "bookmark_ids": [bid], "force": True, "confirmed": True,
    })
    job = wait_job(client)
    assert job["state"] == "partial", job
    assert job["stages"][0]["value"]["failed"] == 1
    assert "synthetic-secret" not in json.dumps(job)
    assert instances[0].closed
    conn = client.app.state.fm.conn
    assert conn.execute("SELECT summary FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()[0] == "oldsummary failed"
    assert conn.execute("SELECT count(*) FROM vec_content").fetchone()[0] == 1


@pytest.mark.parametrize("mode", ["fetch", "summarize"])
def test_partial_task_retries_original_snapshot_without_new_library_items(client, monkeypatch, mode):
    failed = save(client, "retry-original")
    save(client, "already-succeeded")
    if mode == "fetch":
        fake_fetch(monkeypatch, failures=("https://reading.test/retry-original",))
    else:
        configure_chat(client, monkeypatch, fail="retry-original")
    response = client.post("/admin/jobs/start", json={"mode": mode, "scope": {}, "confirmed": True})
    assert response.status_code == 200
    previous = wait_job(client)
    assert previous["state"] == "partial" and previous["resumable"]
    added = save(client, "added-after-failure")
    if mode == "fetch":
        contacted = fake_fetch(monkeypatch)
    else:
        instances = configure_chat(client, monkeypatch)
    resumed = client.post("/admin/jobs/resume", json={"resume_id": previous["id"], "confirmed": True})
    assert resumed.status_code == 200, resumed.text
    final = wait_job(client)
    assert final["id"] == previous["id"]
    assert final["state"] == "done" and final["items"] == {"done": 2, "total": 2, "failed": 0}
    if mode == "fetch":
        assert contacted == ["https://reading.test/retry-original"]
    else:
        assert len(instances[0].prompts) == 1
        assert "retry-original" in instances[0].prompts[0]
    table = "content" if mode == "fetch" else "enrichment"
    conn = client.app.state.fm.conn
    assert conn.execute(f"SELECT bookmark_id FROM {table} WHERE bookmark_id IN (?,?)", (failed, added)).fetchall()[0][0] == failed
    assert conn.execute("SELECT count(*) FROM processing_item WHERE job_id=?", (previous["id"],)).fetchone()[0] == 0


def test_discovered_model_is_tested_saved_and_used_by_actual_summary_job(client, monkeypatch):
    from facetmark import local_agents, model_catalog

    calls = []
    monkeypatch.setattr(local_agents, "selected_agent", lambda preference: "opencode")
    monkeypatch.setattr(local_agents, "resolve_command", lambda agent: ["synthetic-agent"])

    async def catalog(preference):
        return {"agent": "opencode", "models": [{"id": "fixture/chosen", "label": "Chosen", "source": "cli"}],
                "default_model": "fixture/default", "warning": ""}

    class Agent(Provider):
        name = "synthetic-agent"

        def __init__(self, settings):
            super().__init__(settings)
            self.chat_model_in_use = settings.chat_agent_model

        async def chat_json(self, system, user):
            calls.append((self.chat_model_in_use, user))
            return {"ok": True, "title": "Selected model title", "summary": "Summary from the selected model", "topics": [], "intent_queries": ["selected model"]}

        async def embed(self, texts):
            raise AssertionError("Summary generation must not require embeddings")

    monkeypatch.setattr(model_catalog, "agent_catalog", catalog)
    monkeypatch.setattr(local_agents, "LocalAgentProvider", Agent)
    draft = {"chat_backend": "agent", "chat_agent": "opencode"}
    choices = client.post("/admin/settings/models", json={"channel": "chat", **draft}).json()
    draft["chat_agent_model"] = choices["models"][0]["id"]
    probe = client.post("/admin/settings/test", json={"channel": "chat", **draft})
    assert probe.json()["chat"]["ok"], probe.text
    assert client.put("/admin/settings", json={"values": draft}).status_code == 200
    bid = save(client, "summary-workflow", body="Saved text to summarize")
    started = client.post("/admin/jobs/start", json={"mode": "summarize", "bookmark_ids": [bid], "confirmed": True})
    assert started.status_code == 200, started.text
    assert wait_job(client)["state"] == "done"
    assert len(calls) == 2 and all(model == "fixture/chosen" for model, _ in calls)
    assert "summary-workflow" in calls[-1][1]
    assert client.app.state.fm.conn.execute("SELECT summary FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()[0] == "Summary from the selected model"


@pytest.mark.parametrize("mode", ["fetch", "summarize"])
def test_limit_applies_to_selected_pending_work_only(client, monkeypatch, mode):
    cached = save(client, "cached", body="Saved", enriched=True)
    first = save(client, "first")
    second = save(client, "second")
    contacted = fake_fetch(monkeypatch)
    instances = configure_chat(client, monkeypatch) if mode == "summarize" else []
    response = client.post("/admin/jobs/start", json={
        "mode": mode, "bookmark_ids": [second, cached, first], "limit": 1, "confirmed": True,
    })
    assert response.status_code == 200
    assert wait_job(client)["items"] == {"done": 1, "total": 1, "failed": 0}
    assert contacted == ["https://reading.test/first"]
    if mode == "summarize":
        assert len(instances[0].prompts) == 1
        assert "https://reading.test/first" in instances[0].prompts[0]


@pytest.mark.parametrize("ids", [[], [0], [-1], [True], [2**64], [1, 1], list(range(1, 10002))])
def test_invalid_selection_never_starts_a_job(client, ids):
    response = client.post("/admin/jobs/start", json={"mode": "fetch", "bookmark_ids": ids})
    assert response.status_code == 422
    assert client.get("/admin/job").json()["state"] == "idle"


def test_missing_ids_and_selected_index_fail_before_work(client):
    bid = save(client, "exists")
    assert client.post("/admin/jobs/start", json={"mode": "fetch", "bookmark_ids": [bid, 9999]}).status_code == 404
    assert client.post("/admin/jobs/start", json={"mode": "index", "bookmark_ids": [bid]}).status_code == 400
    assert client.get("/admin/job").json()["state"] == "idle"


def test_new_route_requires_token(client):
    response = client.post("/admin/jobs/start", json={"mode": "fetch"}, headers={"Authorization": ""})
    assert response.status_code == 401


def test_fetch_cancellation_is_persisted_and_blocks_imports(client, monkeypatch):
    save(client, "cancellation target")
    async def slow(*args, **kwargs):
        await asyncio.sleep(0.2)
        return fetchstore.CrawlReport()

    monkeypatch.setattr(fetchstore, "crawl", slow)
    assert client.post("/admin/jobs/start", json={"mode": "fetch"}).status_code == 200
    assert client.post("/admin/jobs/start", json={"mode": "fetch"}).status_code == 409
    raw = '<DL><DT><A HREF="https://reading.test/import">Synthetic</A></DL>'
    assert client.post("/admin/import", content=raw).status_code == 409
    assert client.post("/admin/job/cancel").json()["cancel_requested"] is True
    job = wait_job(client)
    assert job["state"] == "cancelled"
    saved = admin.JobRunner(client.app.state.fm.settings.data_dir).previous
    assert saved["state"] == "cancelled" and saved["params"]["mode"] == "fetch"


async def test_fetch_shutdown_persists_interrupted(tmp_path, monkeypatch):
    entered = asyncio.Event()

    async def slow(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(fetchstore, "crawl", slow)
    settings = Settings(data_dir=tmp_path)
    from facetmark.db import open_db
    conn = open_db(settings.db_path)
    service.save_bookmark(conn, "https://fetch.test/pending", settings=settings)
    conn.close()
    runner = admin.JobRunner(tmp_path)
    runner.start(settings, mode="fetch", fetch=True, limit=None, force=False)
    await asyncio.wait_for(entered.wait(), 2)
    await runner.shutdown()
    assert admin.JobRunner(tmp_path).previous["state"] == "interrupted"


async def test_summary_shutdown_drains_model_tasks_before_closing_provider(tmp_path, monkeypatch):
    from facetmark.db import open_db

    settings = Settings(data_dir=tmp_path, use_mock_provider=True, enrich_concurrency=2)
    conn = open_db(settings.db_path)
    for i in range(2):
        bid = service.save_bookmark(conn, f"https://reading.test/{i}", settings=settings)["bookmark_id"]
        fetchstore.store_body(conn, bid, body="Saved source text.")
    conn.close()
    entered = asyncio.Event()
    events = []

    class WaitingChat(Provider):
        async def embed(self, texts):
            raise AssertionError("Summary jobs never embed")

        async def chat_json(self, system, user):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                events.append("call ended")

        async def aclose(self):
            events.append("provider closed")

    monkeypatch.setattr(admin, "get_chat_provider", lambda settings: WaitingChat(settings))
    runner = admin.JobRunner(tmp_path)
    runner.start(settings, mode="summarize", fetch=False, limit=None, force=False)
    await asyncio.wait_for(entered.wait(), 2)
    await runner.shutdown()
    assert events == ["call ended", "call ended", "provider closed"]
    assert admin.JobRunner(tmp_path).previous["state"] == "interrupted"


def test_unfinished_snapshot_reloads_without_claiming_a_current_stage(tmp_path):
    (tmp_path / "last-index-job.json").write_text(json.dumps({
        "state": "running", "current": "fetch", "params": {"mode": "fetch"},
    }), encoding="utf-8")
    previous = admin.JobRunner(tmp_path).previous
    assert previous["state"] == "interrupted"
    assert previous["current"] is None


def test_scoped_summary_preview_and_execution_skip_exclusions_and_private_rows(client, monkeypatch):
    first = save(client, "chosen first")
    excluded = save(client, "chosen excluded")
    save(client, "outside")
    save(client, "chosen private", url="https://private.test/excluded")
    contacted = fake_fetch(monkeypatch)
    instances = configure_chat(client, monkeypatch)
    scope = {"q": "chosen", "exclude_ids": [excluded]}
    preview = client.post("/admin/jobs/preview", json={"mode": "summarize", "scope": scope}).json()
    assert preview["total"] == 1
    response = client.post("/admin/jobs/start", json={"mode": "summarize", "scope": scope,
        "confirmed": True, "preview_revision": preview["revision"]})
    assert response.status_code == 200, response.text
    assert wait_job(client)["items"] == {"done": 1, "total": 1, "failed": 0}
    assert len(instances[0].prompts) == 1 and "chosen first" in instances[0].prompts[0]
    data = client.get("/bookmarks", params={"q": "chosen", "status": "done"}).json()
    assert [row["bookmark_id"] for row in data["items"]] == [first]
    assert data["items"][0]["summary"] == "A fresh reading summary."
    assert data["items"][0]["summary_basis"] == "body"
    assert contacted == ["https://reading.test/chosen first"]


def test_preview_rejects_changed_library_without_reprocessing_valid_summary(client, monkeypatch):
    save(client, "before", body="Existing text.", enriched=True)
    configure_chat(client, monkeypatch)
    assert client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()["total"] == 0
    legacy = save(client, "legacy", enriched=True)
    fetchstore.record_failure(client.app.state.fm.conn, legacy, verdict=Verdict.DNS_FAIL)
    save(client, "new bookmark without a summary")
    preview = client.post("/admin/jobs/preview", json={"mode": "summarize"}).json()
    assert preview["total"] == 2
    save(client, "added after preview")
    response = client.post("/admin/jobs/start", json={"mode": "summarize", "confirmed": True,
        "preview_revision": preview["revision"]})
    assert response.status_code == 409
    assert client.get("/admin/job").json()["state"] == "idle"


def test_failure_filter_retry_does_not_reprocess_success(client, monkeypatch):
    failed = save(client, "will fail", enriched=True)
    save(client, "successful", body="Source of previous summary.", enriched=True)
    configure_chat(client, monkeypatch, fail=True)
    client.post("/admin/jobs/start", json={"mode": "summarize", "bookmark_ids": [failed], "force": True, "confirmed": True})
    assert wait_job(client)["state"] == "partial"
    data = client.get("/bookmarks?status=failed").json()
    assert data["total"] == 1 and "synthetic-secret" not in json.dumps(data)
    assert client.get("/bookmarks?status=done").json()["total"] == 1
    instances = configure_chat(client, monkeypatch)
    client.post("/admin/jobs/start", json={"mode": "summarize", "scope": {"status": "failed"}, "confirmed": True})
    assert wait_job(client)["state"] == "done"
    assert len(instances[0].prompts) == 1
    assert client.get("/bookmarks?status=failed").json()["total"] == 0


async def test_pause_drains_inflight_work_and_restart_resumes_original_snapshot(tmp_path, monkeypatch):
    from facetmark.db import open_db
    settings = Settings(data_dir=tmp_path, use_mock_provider=True, enrich_concurrency=2)
    conn = open_db(settings.db_path)
    ids = [service.save_bookmark(conn, f"https://resume.test/{i}", title=f"item {i}", settings=settings)["bookmark_id"] for i in range(6)]
    for bid in ids:
        fetchstore.store_body(conn, bid, body="Saved source text.")
    conn.close()
    runner = admin.JobRunner(tmp_path)
    calls = []
    class Chat(Provider):
        async def embed(self, texts):
            raise AssertionError("No embeddings")
        async def chat_json(self, system, user):
            calls.append(user)
            runner.pause()
            await asyncio.sleep(0.01)
            return {"title": "Saved title", "summary": "saved summary"}
    monkeypatch.setattr(admin, "get_chat_provider", lambda s: Chat(s))
    job = runner.start(settings, fetch=False, limit=None, force=True, mode="summarize", bookmark_ids=ids)
    await runner._task
    assert job.state == "paused" and not job.pause_requested
    assert job.items_done == 2 and len(calls) == 2
    conn = open_db(settings.db_path)
    conn.execute("DELETE FROM bookmark WHERE id=?", (ids[-1],))
    conn.close()
    restarted = admin.JobRunner(tmp_path)
    saved = restarted.saved(job.id)
    assert saved["resumable"]
    # A different task must not erase this resume handle.
    other = restarted.start(settings, fetch=False, limit=None, force=False, mode="summarize", bookmark_ids=[ids[0]])
    await restarted._task
    assert other.state == "done" and restarted.saved(job.id)["resumable"]
    resumed = restarted.start(settings, fetch=False, limit=None, force=True, mode="summarize",
        bookmark_ids=ids, resume_id=job.id, snapshot_ready=True)
    await restarted._task
    assert resumed.state == "done" and resumed.items_done == 5
    assert len(calls) == 5  # two committed + three pending; no repeat or deleted item


async def test_summary_and_progress_rollback_together_on_callback_failure(tmp_path):
    from facetmark.db import open_db
    from facetmark.enrich import enrich_all
    from facetmark.providers import MockProvider
    settings = Settings(data_dir=tmp_path, use_mock_provider=True)
    conn = open_db(settings.db_path)
    bid = service.save_bookmark(conn, "https://atomic.test/page", title="atomic", settings=settings)["bookmark_id"]
    fetchstore.store_body(conn, bid, body="Saved source text.")
    def failed_callback(target, enrichment, error):
        assert conn.execute("SELECT summary FROM enrichment WHERE bookmark_id=?", (bid,)).fetchone()
        raise RuntimeError("injected after summary before progress commit")
    with pytest.raises(RuntimeError, match="injected"):
        await enrich_all(conn, settings=settings, provider=MockProvider(settings), ids=[bid], progress=failed_callback)
    assert conn.execute("SELECT count(*) FROM enrichment").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM intent_query").fetchone()[0] == 0
    conn.close()
