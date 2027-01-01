"""Tests for the local HTTP service and the MCP server.

The security-relevant assertions are the ones about the token. "It only listens
on loopback" is not an access control: any local process, and under Chrome's
Local Network Access rules a web page the user is merely visiting, can reach
127.0.0.1. Every route that reads or writes the index must reject an
unauthenticated caller, and the test below enumerates the routes rather than
spot-checking one, so a new endpoint cannot quietly ship without auth.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from facetmark import service
from facetmark.api import PUBLIC_PATHS, create_app
from facetmark.config import Settings
from facetmark.fetch import store as fetchstore
from facetmark.health import store as hstore
from facetmark.health.synth import HealthCheck
from facetmark.health.verdicts import Status
from facetmark.mcp_server import create_server
from facetmark.text import sync_fts

DAY = 86_400


@pytest.fixture()
def st(tmp_path) -> Settings:
    return Settings(data_dir=tmp_path / "fm", use_mock_provider=True)


@pytest.fixture()
def client(st):
    app = create_app(st)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def token(client) -> str:
    return client.app.state.fm.token


@pytest.fixture()
def auth(token) -> dict:
    return {"Authorization": f"Bearer {token}"}


def seed(client, url: str, title: str, *, body: str = "") -> int:
    conn = client.app.state.fm.conn
    st = client.app.state.fm.settings
    rec = service.save_bookmark(conn, url, title=title, settings=st)
    bid = rec["bookmark_id"]
    if body:
        conn.execute(
            "INSERT OR REPLACE INTO content(bookmark_id, body_text, body_hash, "
            "char_count, extractor, fetch_channel, http_status, fetched_at) "
            "VALUES(?,?,?,?,'test','a',200,?)",
            (bid, body, f"h{bid}", len(body), int(time.time())),
        )
        sync_fts(conn, bid, title=title, body=body)
    conn.commit()
    return bid


@pytest.mark.parametrize("folder", ["Work | Ideas", ""])
def test_quick_and_ranked_search_keep_the_exact_selected_folder(client, auth, folder):
    selected = seed(client, "https://inside.example/retained", "Synthetic filter benchmark")
    other = seed(client, "https://outside.example/related", "Synthetic filter comparison")
    conn = client.app.state.fm.conn
    conn.execute("UPDATE bookmark SET folder=? WHERE id=?", (folder, selected))
    conn.execute("UPDATE bookmark SET folder=? WHERE id=?", (f"{folder}/Archive", other))
    conn.commit()
    first = client.get("/quick", params={"q": "Synthetic filter", "folder": folder}, headers=auth)
    ranked = client.post("/search", json={"q": "Synthetic filter", "filters": {"folder": folder}, "config": "B"}, headers=auth)
    for response in (first, ranked):
        assert response.status_code == 200, response.text
        assert [hit["bookmark_id"] for hit in response.json()["hits"]] == [selected]


def test_synthesis_uses_only_the_supplied_existing_eligible_bookmarks(client, auth):
    common = "Synthetic notes about how to keep citations inside the selected collection."
    selected = seed(client, "https://visible.example/saved", "Synthetic visible result", body=common)
    blocked = seed(client, "https://private.example/saved", "Synthetic excluded result", body=common)
    seed(client, "https://elsewhere.example/saved", "Synthetic unrelated result", body=common)
    conn = client.app.state.fm.conn
    conn.execute("UPDATE bookmark SET privacy_skipped=1 WHERE id=?", (blocked,))
    conn.commit()
    response = client.post("/synthesize", json={"q": "Synthetic citations", "bookmark_ids": [selected, blocked, selected, 1000]}, headers=auth)
    assert response.status_code == 200, response.text
    assert [source["bookmark_id"] for source in response.json()["sources"]] == [selected]


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------


class TestAuth:
    def test_the_liveness_probe_needs_no_token_and_leaks_nothing(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert set(r.json()) == {"service", "version", "ok"}

    def test_every_other_route_rejects_an_unauthenticated_caller(self, client):
        """Enumerated, not spot-checked: a new route cannot ship without auth."""
        checked = 0
        for route in client.app.routes:
            path = getattr(route, "path", "")
            methods = getattr(route, "methods", set()) or set()
            if path in PUBLIC_PATHS or "{" in path:
                continue
            for method in sorted(methods & {"GET", "POST"}):
                resp = client.request(method, path, json={})
                assert resp.status_code == 401, f"{method} {path} did not require a token"
                checked += 1
        assert checked >= 8

    def test_a_parameterised_route_also_rejects(self, client):
        assert client.get("/bookmark/1").status_code == 401
        assert client.get("/session/1").status_code == 401

    def test_a_wrong_token_is_rejected(self, client):
        r = client.get("/stats", headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401

    def test_the_header_alternative_works_for_clients_that_cannot_set_authorization(
        self, client, token
    ):
        r = client.get("/stats", headers={"X-Facetmark-Token": token})
        assert r.status_code == 200

    def test_the_token_is_the_one_on_disk(self, client, st):
        assert client.app.state.fm.token == st.token_path.read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


class TestSearchRoutes:
    def test_quick_search_returns_hits(self, client, auth):
        seed(client, "https://a.example/1", "sqlite vector search notes")
        r = client.get("/quick", params={"q": "sqlite"}, headers=auth)
        assert r.status_code == 200
        assert [h["title"] for h in r.json()["hits"]] == ["sqlite vector search notes"]

    def test_full_search_reports_the_configuration_it_actually_ran(self, client, auth):
        # "full" names whatever this deployment ships, and the test app has no
        # real embeddings, so it ships the pre-gate fused pipeline. The response
        # has to say `fused`, not echo the request back: a client that logs
        # "config: full" while the server ran something else is a client that
        # will misattribute every result it ever files a bug about.
        seed(client, "https://a.example/2", "rrf fusion", body="reciprocal rank fusion " * 20)
        r = client.post("/search", json={"q": "fusion", "limit": 5}, headers=auth)
        assert r.status_code == 200
        assert r.json()["config"] == "fused"
        assert r.json()["hits"]

    def test_a_named_rung_is_still_addressable_by_name(self, client, auth):
        seed(client, "https://a.example/3", "rrf fusion", body="reciprocal rank fusion " * 20)
        r = client.post("/search", json={"q": "fusion", "limit": 5, "config": "A"},
                        headers=auth)
        # The test library has no vectors, so the all-vector rung "A" cannot
        # run as named: the response says what stood in (`config`) and what
        # was asked for (`degraded_from`) rather than echoing the request.
        assert r.status_code == 200
        assert r.json()["config"] == "A/lex"
        assert r.json()["degraded_from"] == "A"
        assert client.post("/search", json={"q": "x", "config": "nope"},
                           headers=auth).status_code == 400

    def test_an_unknown_ablation_config_is_a_400_not_a_silent_default(self, client, auth):
        r = client.post("/search", json={"q": "x", "config": "Z"}, headers=auth)
        assert r.status_code == 400

    def test_the_ablation_rungs_are_reachable_by_name(self, client, auth):
        seed(client, "https://a.example/3", "graph expansion")
        r = client.post("/search", json={"q": "graph", "config": "B"}, headers=auth)
        assert r.status_code == 200
        assert r.json()["config"] == "B"

    def test_suggest_needs_no_model_call(self, client, auth):
        seed(client, "https://a.example/4", "docker compose cheatsheet")
        r = client.post("/suggest", json={"text": "setting up docker compose today"},
                        headers=auth)
        assert r.json()["hits"][0]["title"] == "docker compose cheatsheet"

    def test_synthesize_returns_the_documented_shape(self, client, auth):
        seed(client, "https://a.example/5", "vector db comparison",
             body="pgvector qdrant milvus comparison " * 20)
        r = client.post("/synthesize", json={"q": "vector db", "limit": 3}, headers=auth)
        body = r.json()
        assert set(body) >= {"claims", "sources", "gaps", "degraded", "model"}


# ---------------------------------------------------------------------------
# paging
# ---------------------------------------------------------------------------


PAGE_KEYS = {"limit", "offset", "depth", "total", "has_more", "depth_capped"}


def seed_many(client, n: int, *, word: str = "kafka") -> None:
    """A library big enough to have a second page."""
    for i in range(n):
        seed(client, f"https://p{i}.example/", f"{word} note {i}", body=f"{word} " * 30)


class TestPagingOverHttp:
    def test_both_search_routes_report_the_window_they_served(self, client, auth):
        seed_many(client, 25)
        q = client.get("/quick", params={"q": "kafka", "limit": 5}, headers=auth).json()
        assert set(q) >= PAGE_KEYS
        f = client.post("/search", json={"q": "kafka", "limit": 5}, headers=auth).json()
        assert set(f) >= PAGE_KEYS

    def test_offset_walks_the_ranking_instead_of_restarting_it(self, client, auth):
        # The property that makes paging worth having: page 2 continues page 1
        # rather than re-ranking from scratch and repeating half of it.
        seed_many(client, 25)
        whole = client.get(
            "/quick", params={"q": "kafka", "limit": 20, "depth": 60}, headers=auth
        ).json()
        ids = [h["bookmark_id"] for h in whole["hits"]]
        second = client.get(
            "/quick",
            params={"q": "kafka", "limit": 10, "offset": 10, "depth": 60},
            headers=auth,
        ).json()
        assert [h["bookmark_id"] for h in second["hits"]] == ids[10:20]
        assert second["offset"] == 10 and second["depth"] == 60

    def test_the_full_pipeline_pages_too(self, client, auth):
        seed_many(client, 25)
        body = {"q": "kafka", "limit": 20, "depth": 60}
        whole = client.post("/search", json=body, headers=auth).json()
        ids = [h["bookmark_id"] for h in whole["hits"]]
        page2 = client.post(
            "/search", json={**body, "limit": 10, "offset": 10}, headers=auth
        ).json()
        assert [h["bookmark_id"] for h in page2["hits"]] == ids[10:20]

    def test_reaching_the_end_of_the_library_is_reported_as_such(self, client, auth):
        seed_many(client, 12)
        first = client.get(
            "/quick", params={"q": "kafka", "limit": 10, "depth": 40}, headers=auth
        ).json()
        assert first["total"] == 12 and first["has_more"]
        last = client.get(
            "/quick",
            params={"q": "kafka", "limit": 10, "offset": 10, "depth": 40},
            headers=auth,
        ).json()
        assert len(last["hits"]) == 2 and not last["has_more"]

    def test_an_oversized_limit_is_clamped_and_the_clamp_is_visible(self, tmp_path):
        # Not a 422. The ceiling is an operator setting, so it has to be able to
        # move; and a caller handed 20 rows after asking for 500 needs to be
        # told that is all it is getting, or it will page forever.
        st = Settings(data_dir=tmp_path / "fm", use_mock_provider=True, max_page_size=20)
        with TestClient(create_app(st)) as c:
            auth = {"Authorization": f"Bearer {c.app.state.fm.token}"}
            seed_many(c, 30)
            r = c.get("/quick", params={"q": "kafka", "limit": 500}, headers=auth).json()
            assert r["limit"] == 20 and len(r["hits"]) == 20 and r["has_more"]

    def test_the_depth_ceiling_is_distinguishable_from_the_last_page(self, tmp_path):
        st = Settings(
            data_dir=tmp_path / "fm", use_mock_provider=True, max_candidate_depth=15
        )
        with TestClient(create_app(st)) as c:
            auth = {"Authorization": f"Bearer {c.app.state.fm.token}"}
            seed_many(c, 40)
            r = c.get(
                "/quick", params={"q": "kafka", "limit": 10, "depth": 999}, headers=auth
            ).json()
            assert r["depth"] == 15
            assert r["has_more"] and r["depth_capped"]

    def test_a_negative_offset_is_still_a_validation_error(self, client, auth):
        assert client.get(
            "/quick", params={"q": "x", "offset": -1}, headers=auth
        ).status_code == 422
        assert client.post(
            "/search", json={"q": "x", "offset": -1}, headers=auth
        ).status_code == 422
        assert client.post(
            "/search", json={"q": "x", "depth": 0}, headers=auth
        ).status_code == 422


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------


class TestRecordRoutes:
    def test_a_missing_bookmark_is_404(self, client, auth):
        assert client.get("/bookmark/9999", headers=auth).status_code == 404

    def test_a_missing_session_is_404(self, client, auth):
        assert client.get("/session/9999", headers=auth).status_code == 404

    def test_an_unknown_edge_kind_is_400(self, client, auth):
        bid = seed(client, "https://b.example/1", "x")
        r = client.get(f"/bookmark/{bid}/related", params={"kind": "vibes"}, headers=auth)
        assert r.status_code == 400

    def test_saving_a_bookmark_then_reading_it_back(self, client, auth):
        r = client.post("/bookmark", json={"url": "https://b.example/2", "title": "saved"},
                        headers=auth)
        bid = r.json()["bookmark_id"]
        assert r.json()["created"] is True
        assert client.get(f"/bookmark/{bid}", headers=auth).json()["title"] == "saved"

    def test_recording_an_open_increments_the_counter(self, client, auth):
        bid = seed(client, "https://b.example/3", "x")
        client.post("/open", json={"bookmark_id": bid, "query": "q"}, headers=auth)
        assert client.get(f"/bookmark/{bid}", headers=auth).json()["open_count"] == 1


# ---------------------------------------------------------------------------
# channel B
# ---------------------------------------------------------------------------


class TestChannelB:
    def test_leasing_hands_out_work_and_marks_it_leased(self, client, auth):
        conn = client.app.state.fm.conn
        bid = seed(client, "https://c.example/1", "walled page")
        fetchstore.enqueue_for_browser(conn, bid, reason="wall")
        conn.commit()
        r = client.get("/queue/next", params={"n": 3}, headers=auth)
        items = r.json()["items"]
        assert [i["bookmark_id"] for i in items] == [bid]
        assert r.json()["queue"]["leased"] == 1

    def test_a_lease_is_not_handed_out_twice(self, client, auth):
        conn = client.app.state.fm.conn
        bid = seed(client, "https://c.example/2", "walled")
        fetchstore.enqueue_for_browser(conn, bid, reason="wall")
        conn.commit()
        client.get("/queue/next", headers=auth)
        assert client.get("/queue/next", headers=auth).json()["items"] == []

    def test_completing_with_a_body_stores_it(self, client, auth):
        conn = client.app.state.fm.conn
        bid = seed(client, "https://c.example/3", "walled")
        fetchstore.enqueue_for_browser(conn, bid, reason="wall")
        conn.commit()
        client.get("/queue/next", headers=auth)
        r = client.post("/queue/complete",
                        json={"bookmark_id": bid, "body": "the real text " * 30,
                              "title": "walled", "final_url": "https://c.example/3"},
                        headers=auth)
        assert r.json()["stored"] is True
        assert r.json()["queue"].get("done") == 1
        row = conn.execute("SELECT fetch_channel, char_count FROM content WHERE bookmark_id=?",
                           (bid,)).fetchone()
        assert row["fetch_channel"] == "b" and row["char_count"] > 200

    def test_session_text_from_another_site_is_not_attached_to_the_bookmark(self, client, auth):
        conn = client.app.state.fm.conn
        original = "https://c.example/article"
        bid = seed(client, original, "article")
        fetchstore.enqueue_for_browser(conn, bid, reason="empty")
        conn.commit()
        item, = client.get("/queue/next", headers=auth).json()["items"]
        response = client.post("/queue/complete", headers=auth, json={
            "bookmark_id": bid, "lease_id": item["lease_id"], "source_url": original,
            "final_url": "https://account.example/profile", "body": "Unrelated account details",
        })
        assert response.is_success and not response.json()["stored"]
        record = client.get(f"/bookmark/{bid}?body=true", headers=auth).json()
        assert not record["body_text"] and record["indexed"]["error"] == "Browser redirected to another site"

    def test_completing_empty_returns_the_item_to_the_queue(self, client, auth):
        conn = client.app.state.fm.conn
        bid = seed(client, "https://c.example/4", "walled")
        fetchstore.enqueue_for_browser(conn, bid, reason="wall")
        conn.commit()
        client.get("/queue/next", headers=auth)
        r = client.post("/queue/complete",
                        json={"bookmark_id": bid, "error": "tab timed out"}, headers=auth)
        assert r.json()["stored"] is False
        assert r.json()["queue"].get("pending") == 1

    def test_the_lease_size_is_capped(self, client, auth):
        assert client.get("/queue/next", params={"n": 999}, headers=auth).status_code == 422


# ---------------------------------------------------------------------------
# link health
# ---------------------------------------------------------------------------


class TestHealthRoutes:
    def test_the_summary_counts_unchecked_bookmarks(self, client, auth):
        seed(client, "https://d.example/1", "x")
        assert client.get("/link-health/summary", headers=auth).json()["unchecked"] == 1

    def test_a_never_checked_bookmark_reports_unknown(self, client, auth):
        bid = seed(client, "https://d.example/2", "x")
        assert client.get(f"/link-health/{bid}", headers=auth).json()["status"] == "unknown"

    def test_the_graveyard_needs_two_confirmations_a_week_apart(self, client, auth):
        conn = client.app.state.fm.conn
        bid = seed(client, "https://d.example/3", "dead")
        now = int(time.time())
        hstore.record_check(conn, bid, HealthCheck(
            url="https://d.example/3", status=Status.GONE, confidence=0.9,
            http_status=404, checked_at=now))
        conn.commit()
        assert client.get("/graveyard", headers=auth).json() == []
        hstore.record_check(conn, bid, HealthCheck(
            url="https://d.example/3", status=Status.GONE, confidence=0.9,
            http_status=404, checked_at=now + 8 * DAY))
        conn.commit()
        out = client.get("/graveyard", headers=auth).json()
        assert [r["bookmark_id"] for r in out] == [bid]

    def test_a_graveyard_entry_is_still_searchable(self, client, auth):
        """The contract the whole health layer is built around."""
        conn = client.app.state.fm.conn
        bid = seed(client, "https://d.example/4", "vanished tutorial")
        now = int(time.time())
        for t in (now, now + 8 * DAY):
            hstore.record_check(conn, bid, HealthCheck(
                url="https://d.example/4", status=Status.GONE, confidence=0.9,
                http_status=404, checked_at=t))
        conn.commit()
        hits = client.get("/quick", params={"q": "vanished"}, headers=auth).json()["hits"]
        assert [h["bookmark_id"] for h in hits] == [bid]


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------


class TestMcpServer:
    @pytest.fixture()
    def srv(self, st, tmp_path):
        from facetmark.db import open_db

        conn = open_db(":memory:")
        server = create_server(st, conn)
        yield server
        conn.close()

    async def test_it_exposes_exactly_the_documented_tools(self, srv):
        names = sorted(t.name for t in await srv.list_tools())
        assert names == [
            "check_link_health", "find_related", "get_bookmark", "get_session",
            "list_sessions", "list_taxonomy", "manage_taxonomy", "organize_bookmarks",
            "save_bookmark", "search_bookmarks", "suggest_from_context",
            "synthesize", "update_bookmark",
        ]

    async def test_organization_tools_curate_without_deleting(self, srv):
        a = await srv.call_tool("save_bookmark", {"url": "https://org.example/1", "title": "Alpha", "folder": "Inbox"})
        b = await srv.call_tool("save_bookmark", {"url": "https://org.example/2", "title": "Beta", "folder": "Inbox"})
        aid = a.structured_content["bookmark_id"]
        bid = b.structured_content["bookmark_id"]
        tax = await srv.call_tool("list_taxonomy", {"group": "folders"})
        assert any(item["value"] == "Inbox" and item["count"] == 2 for item in tax.structured_content["items"])
        upd = await srv.call_tool("update_bookmark", {"bookmark_id": aid, "tags": ["reading"]})
        assert upd.structured_content["updated"] is True
        assert upd.structured_content["tags"] == ["reading"]
        moved = await srv.call_tool("organize_bookmarks", {
            "bookmark_ids": [aid, bid], "action": "move", "folder": "Research/AI",
        })
        assert moved.structured_content["updated"] == 2
        assert moved.structured_content["deleted"] == 0
        tagged = await srv.call_tool("organize_bookmarks", {
            "bookmark_ids": [aid, bid], "action": "tag-add", "tags": ["curated"],
        })
        assert tagged.structured_content["updated"] == 2
        renamed = await srv.call_tool("manage_taxonomy", {
            "kind": "folder", "action": "rename", "name": "Research/AI", "new_name": "AI",
        })
        assert renamed.structured_content["updated"] == 2
        rec = await srv.call_tool("get_bookmark", {"bookmark_id": bid})
        assert rec.structured_content["folder"] == "AI"
        assert "curated" in rec.structured_content["tags"]

    async def test_every_tool_carries_a_description_an_agent_can_act_on(self, srv):
        for t in await srv.list_tools():
            assert t.description and len(t.description) > 60, t.name

    async def test_the_two_documented_resource_templates_exist(self, srv):
        tpls = {t.uri_template for t in await srv.list_resource_templates()}
        assert tpls == {"bookmark://{bookmark_id}", "session://{session_id}"}

    async def test_saving_then_searching_round_trips(self, srv):
        await srv.call_tool("save_bookmark", {"url": "https://m.example/1",
                                              "title": "quokka husbandry guide"})
        out = await srv.call_tool("search_bookmarks", {"query": "quokka", "quick": True})
        assert out.structured_content["hits"][0]["title"] == "quokka husbandry guide"

    async def test_an_unknown_bookmark_raises_rather_than_returning_null(self, srv):
        from fastmcp.exceptions import ToolError

        with pytest.raises(ToolError):
            await srv.call_tool("get_bookmark", {"bookmark_id": 4242})

    async def test_check_link_health_makes_no_request_when_probe_is_false(self, srv):
        import respx

        await srv.call_tool("save_bookmark", {"url": "https://m.example/2", "title": "t"})
        with respx.mock(assert_all_called=False) as mock:
            out = await srv.call_tool("check_link_health", {"probe": False})
            assert len(mock.calls) == 0
        assert out.structured_content["probed"] is False

    async def test_find_related_names_the_valid_kinds_when_given_a_bad_one(self, srv):
        from fastmcp.exceptions import ToolError

        r = await srv.call_tool("save_bookmark", {"url": "https://m.example/3", "title": "t"})
        bid = r.structured_content["bookmark_id"]
        with pytest.raises(ToolError, match="supersession"):
            await srv.call_tool("find_related", {"bookmark_id": bid, "kind": "nope"})

    async def test_the_instructions_tell_an_agent_that_nothing_is_deleted(self, srv):
        assert "never removed" in srv.instructions or "removed" in srv.instructions

    async def test_an_agent_can_page_instead_of_re_running_a_bigger_query(self, srv):
        # The small default is a context-window budget, so the way out of it has
        # to be paging. Re-running at a bigger limit is the thing the tool
        # description tells an agent not to do, and it only stops being the
        # obvious move if offset actually works.
        for i in range(25):
            await srv.call_tool("save_bookmark", {"url": f"https://m.example/p{i}",
                                                  "title": f"kafka rebalance note {i}"})
        first = (await srv.call_tool(
            "search_bookmarks", {"query": "kafka", "limit": 10, "depth": 60, "quick": True}
        )).structured_content
        assert first["has_more"] and first["depth"] == 60
        second = (await srv.call_tool(
            "search_bookmarks",
            {"query": "kafka", "limit": 10, "offset": 10, "depth": 60, "quick": True},
        )).structured_content
        ids = [h["bookmark_id"] for h in first["hits"]]
        assert not set(ids) & {h["bookmark_id"] for h in second["hits"]}
        whole = (await srv.call_tool(
            "search_bookmarks", {"query": "kafka", "limit": 20, "depth": 60, "quick": True}
        )).structured_content
        assert [h["bookmark_id"] for h in whole["hits"]] == ids + [
            h["bookmark_id"] for h in second["hits"]
        ]

    async def test_an_oversized_limit_costs_the_agent_a_clamp_not_a_turn(self, srv, st):
        # A validation error here is expensive in a way it is not over HTTP: the
        # agent has to read it, decide what happened and call again. Clamping
        # and reporting the served window is the cheaper true answer. The
        # ceiling is the operator's setting, so this also pins that MCP has no
        # second ceiling of its own hidden in the schema.
        out = await srv.call_tool("search_bookmarks", {"query": "x", "limit": 10_000})
        assert out.structured_content["limit"] == st.max_page_size

    async def test_the_declared_schema_does_not_contradict_the_clamp(self, srv):
        tool = next(t for t in await srv.list_tools() if t.name == "search_bookmarks")
        limit = tool.parameters["properties"]["limit"]
        assert limit["minimum"] == 1 and "maximum" not in limit


# ---------------------------------------------------------------------------
# the extension boundary
# ---------------------------------------------------------------------------


def _ts_source() -> str:
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "extension" / "src" / "api.ts"
    if not p.exists():
        pytest.skip("extension sources not in this tree")
    return p.read_text(encoding="utf-8")


def _ts_paths(src: str) -> set[str]:
    """Normalize URL-encoded template parameters to the server's route syntax."""
    import re

    out = set()
    for lit in re.findall(r"[\"`](/[^\"`]*)[\"`]", src):
        path = lit.split("?", 1)[0]
        path = re.sub(r"\$\{encodeURIComponent\((\w+)\)\}", r"{\1}", path)
        path = re.sub(r"\$\{(\w+)\}", r"{\1}", path)
        out.add(path)
    return out


def _ts_interface(src: str, name: str) -> dict[str, bool]:
    """``{field: required}`` for the top level of one ``export interface``."""
    import re

    m = re.search(rf"export interface {name} \{{\n(.*?)\n\}}", src, re.S)
    assert m, f"interface {name} not found -- rename?"
    fields: dict[str, bool] = {}
    depth = 0
    for line in m.group(1).splitlines():
        bare = line.strip()
        if not bare.startswith(("//", "/*", "*")):
            f = re.match(r"(\w+)(\??):", bare)
            if depth == 0 and f:
                fields[f.group(1)] = f.group(2) != "?"
        depth += line.count("{") - line.count("}")
    assert fields, f"parsed no fields out of {name}"
    return fields


def _ts_queue_keys(src: str) -> set[str]:
    """Every ``/queue/stats`` key the client reads by name."""
    import re

    m = re.search(r"export function summarizeQueue\(.*?\n\}", src, re.S)
    assert m, "summarizeQueue not found -- rename?"
    return set(re.findall(r"n\(\"(\w+)\"\)", m.group(0)))


class TestTheExtensionContract:
    """The one boundary the type checker cannot see.

    `request<T>` in the extension is `await res.json() as T` -- an unchecked
    cast. TypeScript will believe any shape written there, so a field the
    server renamed, or never sent, arrives as `undefined` and renders as an
    empty string or `[object Object]`. Both have happened. These assertions run
    on the Python side because that is where the truth is.
    """

    def test_every_path_the_extension_calls_is_a_real_route(self, client):
        declared = _ts_paths(_ts_source())
        routes = {r.path for r in client.app.routes}
        assert declared, "parsed no paths out of api.ts"
        assert declared <= routes, f"extension calls routes that do not exist: {declared - routes}"

    def test_the_hit_type_describes_what_the_server_actually_sends(self, client, auth):
        seed(client, "https://a.example/rust", "Rust ownership", body="borrow checker rust")
        r = client.post("/search", json={"q": "rust", "limit": 5}, headers=auth)
        assert r.status_code == 200 and r.json()["hits"]
        actual = set(r.json()["hits"][0])
        required = {k for k, req in _ts_interface(_ts_source(), "Hit").items() if req}
        assert required <= actual, f"declared but never sent: {sorted(required - actual)}"

    def test_the_response_type_describes_what_the_server_actually_sends(self, client, auth):
        seed(client, "https://a.example/rust", "Rust ownership", body="borrow checker rust")
        for r in (client.get("/quick?q=rust", headers=auth),
                  client.post("/search", json={"q": "rust"}, headers=auth)):
            actual = set(r.json())
            required = {
                k for k, req in _ts_interface(_ts_source(), "SearchResponse").items() if req
            }
            assert required <= actual, f"declared but never sent: {sorted(required - actual)}"

    def test_took_ms_is_a_breakdown_and_the_client_is_told_so(self, client, auth):
        """It was typed `number`. The popup printed `[object Object] ms`."""
        seed(client, "https://a.example/rust", "Rust ownership", body="borrow checker rust")
        took = client.post("/search", json={"q": "rust"}, headers=auth).json()["took_ms"]
        assert isinstance(took, dict) and "total" in took
        assert "took_ms: Record<string, number>" in _ts_source()

    def test_the_expansion_group_is_part_of_the_response_the_client_declares(self, client, auth):
        seed(client, "https://a.example/rust", "Rust ownership", body="borrow checker rust")
        assert "expanded" in client.post("/search", json={"q": "rust"}, headers=auth).json()
        assert "expanded" in _ts_interface(_ts_source(), "SearchResponse")

    def test_a_graph_neighbour_actually_reaches_the_client(self, client, auth):
        """The key being present is not the same as the group being reachable.

        Asserting on the key passed for as long as the expansion group was
        empty on every query, which it was.
        """
        a = seed(client, "https://a.example/rust", "Rust ownership",
                 body="borrow checker rust lifetimes")
        b = seed(client, "https://b.example/cook", "Braising short ribs",
                 body="low oven braise beef stock aromatics")
        conn = client.app.state.fm.conn
        conn.execute("INSERT OR REPLACE INTO edge(src,dst,kind,weight) "
                     "VALUES(?,?,'session',1.0)", (a, b))
        conn.commit()
        body = client.post("/search", json={"q": "rust", "limit": 1},
                           headers=auth).json()
        assert [h["bookmark_id"] for h in body["hits"]] == [a]
        assert [h["bookmark_id"] for h in body["expanded"]] == [b]
        assert body["expanded"][0]["via"] == a
        assert body["expanded"][0]["via_kind"] == "session"

    def test_the_queue_states_the_client_reads_are_the_ones_the_server_writes(self, client, auth):
        """``/queue/stats`` is a ``GROUP BY state``: a state nobody is in is absent.

        So the client reads it key by key, and a state renamed on this side
        arrives over there as a zero rather than as an error. Put one bookmark
        in every state the store can write and check that the two vocabularies
        are the same set.
        """
        conn = client.app.state.fm.conn
        ids = [seed(client, f"https://q{i}.example/p", f"page {i}") for i in range(4)]
        for bid in ids:
            fetchstore.enqueue_for_browser(conn, bid, reason="wall")

        fetchstore.complete_browser_item(conn, ids[0], body="a body long enough to keep")
        conn.execute(
            "UPDATE fetch_queue SET attempts=? WHERE bookmark_id=?",
            (fetchstore.MAX_BROWSER_ATTEMPTS, ids[1]),
        )
        fetchstore.complete_browser_item(conn, ids[1], body="")
        conn.execute("UPDATE fetch_queue SET attempts=1 WHERE bookmark_id=?", (ids[2],))
        fetchstore.complete_browser_item(conn, ids[2], body="")  # back to pending, in backoff
        leased = fetchstore.lease_browser_batch(conn, 10)
        assert [r["bookmark_id"] for r in leased] == [ids[3]], "a backoff must not be leasable"

        got = client.get("/queue/stats", headers=auth).json()
        assert got == {"done": 1, "failed": 1, "pending": 1, "leased": 1, "waiting": 1}
        assert set(got) == _ts_queue_keys(_ts_source())

    def test_waiting_is_a_share_of_pending_and_the_client_subtracts_it(self, client, auth):
        """`waiting` counts pending rows in backoff. Adding the two double-counts."""
        conn = client.app.state.fm.conn
        bid = seed(client, "https://slow.example/p", "slow")
        fetchstore.enqueue_for_browser(conn, bid, reason="wall")
        fetchstore.complete_browser_item(conn, bid, body="")  # first failure -> backoff

        got = client.get("/queue/stats", headers=auth).json()
        assert got["pending"] == 1 and got["waiting"] == 1
        src = _ts_source()
        assert "pending - waiting" in src, "the client must carve `waiting` out of `pending`"


class TestKarakeepRoutes:
    """The five routes karakeep's plugin calls, plus the guard rails."""

    DOC = {
        "id": "kk-a",
        "userId": "u1",
        "url": "https://example.com/kafka-partitions",
        "title": "How Kafka partitions actually rebalance",
        "content": "Consumer group rebalancing, sticky assignment and why it stalls.",
        "tags": ["kafka", "distributed"],
        "createdAt": "2025-02-02T00:00:00Z",
    }

    def test_karakeep_routes_require_the_pairing_token(self, client):
        assert client.post("/karakeep/documents", json={"documents": []}).status_code == 401
        assert client.post("/karakeep/documents/delete", json={"ids": []}).status_code == 401
        assert client.post("/karakeep/documents/delete-user", json={"userId": "u1"}).status_code == 401
        assert client.post("/karakeep/search", json={"query": "x"}).status_code == 401
        assert client.post("/karakeep/clear").status_code == 401

    def test_deleting_one_user_keeps_shared_pages_and_other_mappings(self, client, auth):
        docs = [self.DOC, {**self.DOC, "id": "other", "userId": "u2"},
                {**self.DOC, "id": "mine", "url": "https://example.com/mine"}]
        added = client.post("/karakeep/documents", json={"documents": docs}, headers=auth)
        assert added.json()["created"] == 2
        path = "/karakeep/documents/delete-user"
        assert client.post(path, json={"userId": "  "}, headers=auth).status_code == 422
        wrong = client.post("/karakeep/documents/delete", json={"ids": ["other"], "userId": "u1"}, headers=auth)
        assert wrong.json()["removed"] == 0
        assert client.post(path, json={"userId": "u1"}, headers=auth).json() == {
            "purged_bookmarks": 1, "cleared_mappings": 2,
        }
        assert client.post(path, json={"userId": "u1"}, headers=auth).json()["cleared_mappings"] == 0
        assert client.post("/karakeep/search", json={"query": ""}, headers=auth).json()["hits"] == [{"id": "other"}]
        assert client.post(path, json={"userId": "u2"}, headers=auth).json()["purged_bookmarks"] == 1

    def test_karakeep_id_filters_intersect_even_when_the_result_is_empty(self, client, auth):
        client.post("/karakeep/documents", json={"documents": [self.DOC]}, headers=auth)
        for query in ("", "kafka"):
            for allowed in ([], ["elsewhere"]):
                filters = [{"field": "id", "type": "in", "values": allowed},
                           {"field": "id", "type": "eq", "value": "kk-a"}]
                result = client.post("/karakeep/search", json={"query": query, "filter": filters}, headers=auth)
                assert result.json()["hits"] == []

    def test_add_then_search_returns_the_karakeep_id(self, client, auth):
        r = client.post("/karakeep/documents", json={"documents": [self.DOC]}, headers=auth)
        assert r.status_code == 200
        assert r.json()["created"] == 1
        s = client.post("/karakeep/search", json={"query": "kafka rebalance"}, headers=auth)
        assert s.status_code == 200
        body = s.json()
        assert body["engine"] == "facetmark:full"
        assert [h["id"] for h in body["hits"]] == ["kk-a"]

    def test_stats_report_the_mapping(self, client, auth):
        client.post("/karakeep/documents", json={"documents": [self.DOC]}, headers=auth)
        assert client.get("/karakeep/stats", headers=auth).json() == {
            "documents": 1, "users": 1, "with_body": 1,
        }

    def test_an_unknown_config_is_rejected_rather_than_silently_defaulted(self, client, auth):
        r = client.post(
            "/karakeep/search", json={"query": "x", "config": "nope"}, headers=auth
        )
        assert r.status_code == 400

    def test_delete_and_clear_are_reachable_and_report_counts(self, client, auth):
        client.post("/karakeep/documents", json={"documents": [self.DOC]}, headers=auth)
        d = client.post(
            "/karakeep/documents/delete", json={"ids": ["kk-a"]}, headers=auth
        ).json()
        assert d["removed"] == 1
        client.post("/karakeep/documents", json={"documents": [self.DOC]}, headers=auth)
        c = client.post("/karakeep/clear", headers=auth).json()
        assert c["purged_bookmarks"] == 1

    def test_limit_above_the_ceiling_is_a_validation_error_not_a_huge_query(self, client, auth):
        r = client.post("/karakeep/search", json={"query": "x", "limit": 5000}, headers=auth)
        assert r.status_code == 422


class TestQueryLanguageApi:
    """The grammar rides on the same query string every client already sends."""

    def test_field_filters_work_through_the_api(self, client, auth):
        seed(client, "https://ql.example/rust", "rust page")
        seed(client, "https://other.example/crafts", "crafts page")
        r = client.post("/search", json={"q": "domain:ql.example", "limit": 10},
                        headers=auth)
        body = r.json()
        assert [h["url"] for h in body["hits"]] == ["https://ql.example/rust"]

    def test_the_response_echoes_what_the_grammar_applied(self, client, auth):
        seed(client, "https://ql.example/e", "echo page")
        r = client.post("/search", json={"q": "domain:ql.example", "limit": 10},
                        headers=auth)
        filters = r.json()["filters"]
        assert filters and filters["fields"][0]["field"] == "domain"

    def test_a_plain_query_has_no_filters_echo(self, client, auth):
        seed(client, "https://ql.example/plain", "plain page")
        r = client.post("/search", json={"q": "plain", "limit": 10}, headers=auth)
        assert r.json()["filters"] is None

    def test_saving_with_tags_round_trips(self, client, auth):
        r = client.post(
            "/bookmark",
            json={"url": "https://ql.example/tagged", "title": "tagged", "tags": ["a", "b"]},
            headers=auth,
        )
        assert r.json()["tags"] == ["a", "b"]
        hits = client.post("/search", json={"q": "tag:a", "limit": 10},
                           headers=auth).json()["hits"]
        assert [h["title"] for h in hits] == ["tagged"]

    def test_quick_search_supports_the_grammar_too(self, client, auth):
        seed(client, "https://ql.example/quick", "quick page")
        r = client.get("/quick", params={"q": "domain:ql.example"}, headers=auth)
        assert [h["title"] for h in r.json()["hits"]] == ["quick page"]
