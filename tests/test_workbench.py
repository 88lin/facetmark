"""Regression tests for independent credentials, browsing and safe setup."""

from __future__ import annotations

import asyncio
import json
import sys
import time

import pytest
import respx
from fastapi.testclient import TestClient

from facetmark import admin, service
from facetmark.api import create_app
from facetmark.config import Settings
from facetmark.configfile import read_config, write_config
from facetmark.db import ensure_vec_tables, get_meta, upsert_content_vector
from facetmark.fetch.store import store_body
from facetmark.providers import ProviderError, get_provider


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FACETMARK_DATA_DIR", str(tmp_path))
    with TestClient(
        create_app(Settings(data_dir=tmp_path, embed_dim=8)), client=("127.0.0.1", 40404)
    ) as c:
        c.headers["Authorization"] = f"Bearer {c.app.state.fm.token}"
        yield c


def test_legacy_environment_outranks_channel_file_without_crossing_keys(monkeypatch):
    write_config(
        {
            "chat_base_url": "https://chat.example/v1",
            "chat_api_key": "chat-secret",
            "embed_base_url": "https://embed.example/v1",
            "embed_api_key": "embed-secret",
        }
    )
    monkeypatch.setenv("FACETMARK_BASE_URL", "https://env.example/v1")
    settings = Settings()
    for channel in ("chat", "embed"):
        assert settings.channel_settings(channel).base_url == "https://env.example/v1"
        assert settings.channel_settings(channel).api_key == ""
    monkeypatch.setenv("FACETMARK_API_KEY", "env-secret")
    assert Settings().channel_settings("embed").api_key == "env-secret"
    assert (
        Settings(chat_base_url="https://override.example/v1").channel_settings("chat").api_key == ""
    )


def test_library_revision_tracks_committed_job_writes_and_stays_stable_on_reads(client):
    from facetmark.db import open_db

    before = client.get("/admin/setup-status").json()["library_revision"]
    assert client.get("/admin/setup-status").json()["library_revision"] == before
    created = client.post("/admin/library/bookmarks", json={
        "url": "https://revision.example/saved", "title": "Before fetching",
    })
    assert created.status_code == 200, created.text
    bid = created.json()["bookmark_id"]
    saved = client.get("/admin/setup-status").json()["library_revision"]
    assert saved != before
    # Jobs own a separate connection, so conn.total_changes alone misses them.
    other = open_db(client.app.state.fm.settings.db_path)
    try:
        baseline = client.get("/admin/setup-status").json()["library_revision"]
        other.execute("BEGIN")
        other.execute("INSERT INTO content(bookmark_id, body_text) VALUES(?, ?)",
                      (bid, "Text fetched by a background job"))
        assert client.get("/admin/setup-status").json()["library_revision"] == baseline
        other.commit()
        updated = client.get("/admin/setup-status").json()["library_revision"]
        assert updated != baseline
        assert client.get("/admin/setup-status").json()["library_revision"] == updated
    finally:
        other.close()


@pytest.mark.parametrize("group", ["folders", "tags", "domains"])
def test_facet_directory_reaches_values_beyond_overview_limit(client, group):
    state = client.app.state.fm
    for index in range(207):
        service.save_bookmark(state.conn, f"https://site-{index:03}.example/item",
                              title=f"Page {index}", folder=f"Folder {index:03}",
                              tags=[f"Tag {index:03}"], settings=state.settings)
    assert len(client.get("/bookmarks/facets").json()[group]) == 200
    first = client.get(f"/bookmarks/facets/{group}?limit=200").json()
    last = client.get(f"/bookmarks/facets/{group}?limit=200&offset=200").json()
    assert first["total"] == last["total"] == 207
    assert len(first["items"]) == 200 and first["has_more"]
    assert len(last["items"]) == 7 and not last["has_more"]
    assert len({item["value"] for item in first["items"] + last["items"]}) == 207
    match = client.get(f"/bookmarks/facets/{group}", params={"q": "206"}).json()
    assert match["items"] == [last["items"][-1]]


@pytest.mark.parametrize("group", ["folders", "tags", "domains"])
def test_exact_category_search_precedes_more_than_one_page_of_partial_matches(client, group):
    state = client.app.state.fm
    target = "knowledge.example" if group == "domains" else "知识管理"
    prefix = f"{target}more" if group == "domains" else f"{target} / 入门"
    names = [f"a{index:03}-{target}" if group == "domains" else f"A {index:03} / {target}"
             for index in range(60)] + [prefix, target]
    for index, name in enumerate(names):
        url = f"https://{name}/entry" if group == "domains" else f"https://ranking.example/{index}"
        service.save_bookmark(state.conn, url, folder=name, tags=[name], settings=state.settings)
    first = client.get(f"/bookmarks/facets/{group}", params={"q": target.upper()}).json()
    assert first["total"] == 62 and first["has_more"]
    assert [item["value"] for item in first["items"][:2]] == [target, prefix]
    second = client.get(f"/bookmarks/facets/{group}",
                        params={"q": target.upper(), "offset": 50}).json()
    assert not second["has_more"]
    assert len({item["value"] for item in first["items"] + second["items"]}) == 62


def test_facet_directory_search_is_literal_and_requires_auth(client):
    state = client.app.state.fm
    for index, value in enumerate(['研发 50%_ "one"', '研发 500xx "one"']):
        service.save_bookmark(state.conn, f"https://facets.example/{index}",
                              folder=value, tags=[value], settings=state.settings)
    for group in ["folders", "tags"]:
        result = client.get(f"/bookmarks/facets/{group}", params={"q": '%_ "ONE"'}).json()
        assert result["items"] == [{"value": '研发 50%_ "one"', "count": 1}]
    assert client.get("/bookmarks/facets/unknown").status_code == 422
    assert client.get("/bookmarks/facets/folders?limit=201").status_code == 422
    assert client.get("/bookmarks/facets/folders?offset=-1").status_code == 422
    client.headers.pop("Authorization")
    assert client.get("/bookmarks/facets/folders").status_code == 401


def test_folder_picker_can_search_a_full_length_literal_path(client):
    folder = "研究 / " + "资料%_" * 180
    created = client.post("/admin/library/bookmarks", json={
        "url": "https://facets.example/long-path", "folder": folder,
    })
    assert created.status_code == 200, created.text
    response = client.get("/bookmarks/facets/folders", params={"q": folder})
    assert response.status_code == 200
    assert response.json()["items"] == [{"value": folder, "count": 1}]
    assert client.get("/bookmarks/facets/folders", params={"q": "x" * 2049}).status_code == 422


def test_folder_tree_discloses_virtual_ancestors_without_expanding_selection(client):
    state = client.app.state.fm
    paths = [("研究", 1), ("研究/中文排版", 2), ("研究/中文排版/长标题与中英混排", 3),
             ("研究/中文排版/长标题与中英混排", 3), ("研究/Motion", 2), ("研究资料/原文", 2), ("a/b", 1)]
    for index, (folder, depth) in enumerate(paths):
        record = service.save_bookmark(state.conn, f"https://tree.example/{index}",
                                       folder=folder, settings=state.settings)
        state.conn.execute("UPDATE bookmark SET folder_depth=? WHERE id=?", (depth, record["bookmark_id"]))
    state.conn.commit()
    roots = client.get("/bookmarks/folders/tree").json()
    assert roots["items"] == [
        {"value": "a/b", "label": "a/b", "count": 1, "has_children": False},
        {"value": "研究", "label": "研究", "count": 1, "has_children": True},
        {"value": "研究资料", "label": "研究资料", "count": 0, "has_children": True},
    ]
    children = client.get("/bookmarks/folders/tree", params={"parent": "研究"}).json()
    assert children["items"] == [
        {"value": "研究/Motion", "label": "Motion", "count": 1, "has_children": False},
        {"value": "研究/中文排版", "label": "中文排版", "count": 1, "has_children": True},
    ]
    deep = client.get("/bookmarks/folders/tree", params={"parent": "研究/中文排版"}).json()
    assert deep["items"] == [{"value": "研究/中文排版/长标题与中英混排",
                             "label": "长标题与中英混排", "count": 2, "has_children": False}]
    assert client.get("/bookmarks", params={"folder": "研究"}).json()["total"] == 1
    assert client.get("/bookmarks/folders/tree", params={"parent": "不存在"}).json()["items"] == []


def test_folder_tree_pages_every_child_and_matches_literal_parents(client):
    state = client.app.state.fm
    parent = '资料 50%_ "one"'
    for index in range(207):
        record = service.save_bookmark(state.conn, f"https://tree-pages.example/{index}",
                                       folder=f"{parent}/项目 {index:03}", settings=state.settings)
        state.conn.execute("UPDATE bookmark SET folder_depth=2 WHERE id=?", (record["bookmark_id"],))
    other = service.save_bookmark(state.conn, "https://tree-pages.example/other",
                                  folder='资料 500xx "one"/其他', settings=state.settings)
    state.conn.execute("UPDATE bookmark SET folder_depth=2 WHERE id=?", (other["bookmark_id"],))
    state.conn.commit()
    first = client.get("/bookmarks/folders/tree", params={"parent": parent, "limit": 200}).json()
    last = client.get("/bookmarks/folders/tree", params={"parent": parent, "limit": 200, "offset": 200}).json()
    assert first["total"] == last["total"] == 207
    assert len(first["items"]) == 200 and first["has_more"]
    assert len(last["items"]) == 7 and not last["has_more"]
    assert len({item["value"] for item in first["items"] + last["items"]}) == 207
    # Flat search remains available, including a full path outside the first page.
    target = f"{parent}/项目 206"
    assert client.get("/bookmarks/facets/folders", params={"q": target}).json()["items"] == [
        {"value": target, "count": 1}]


def test_folder_tree_is_authenticated_and_bounds_requests(client):
    assert client.get("/bookmarks/folders/tree?limit=201").status_code == 422
    assert client.get("/bookmarks/folders/tree?offset=-1").status_code == 422
    assert client.get("/bookmarks/folders/tree", params={"parent": "x" * 2049}).status_code == 422
    assert client.get("/bookmarks/folders/path", params={"folder": "x" * 2049}).status_code == 422
    client.headers.pop("Authorization")
    assert client.get("/bookmarks/folders/tree").status_code == 401
    assert client.get("/bookmarks/folders/path").status_code == 401


def test_folder_tree_follows_real_import_depth_and_keeps_slash_names_literal(client):
    state = client.app.state.fm
    service.import_content(state.conn, """<!DOCTYPE NETSCAPE-Bookmark-file-1>
        <DL><DT><H3>资料</H3><DL><DT><H3>中文排版</H3><DL>
        <DT><A HREF="https://imported-tree.example/clear">Imported nested bookmark</A></DL>
        <DT><H3>AI/ML</H3><DL>
        <DT><A HREF="https://imported-tree.example/ambiguous">A slash in an ancestor name</A></DL>
        </DL></DL>""", settings=state.settings)
    for index, folder in enumerate(["read/write ratio", "带空格 / 单一名称", "/"]):
        service.save_bookmark(state.conn, f"https://literal-tree.example/{index}",
                              folder=folder, settings=state.settings)
    children = client.get("/bookmarks/folders/tree", params={"parent": "资料"}).json()
    assert children["items"] == [
        {"value": "资料/中文排版", "label": "中文排版", "count": 1, "has_children": False},
    ]
    roots = {row["value"]: row for row in client.get("/bookmarks/folders/tree").json()["items"]}
    for folder in ["read/write ratio", "带空格 / 单一名称", "/", "资料/AI/ML"]:
        assert roots[folder] == {"value": folder, "label": folder, "count": 1, "has_children": False}
        assert client.get("/bookmarks/folders/path", params={"folder": folder}).json()["parts"] == [folder]
        assert client.get("/bookmarks", params={"folder": folder}).json()["total"] == 1
    assert roots["资料"] == {"value": "资料", "label": "资料", "count": 0, "has_children": True}
    assert client.get("/bookmarks/folders/path", params={"folder": "资料/中文排版"}).json()["parts"] == ["资料", "中文排版"]


def test_channel_override_does_not_inherit_lower_source_key(monkeypatch):
    write_config({"chat_base_url": "https://a.example/v1", "chat_api_key": "a-secret"})
    monkeypatch.setenv("FACETMARK_CHAT_BASE_URL", "https://b.example/v1")
    settings = Settings()
    assert not settings.channel_ready("chat")
    assert settings.channel_settings("chat").api_key == ""
    assert Settings(**settings.model_dump()).model_dump() == settings.model_dump()


def test_saved_pending_endpoint_never_receives_the_other_key(client):
    state = client.app.state.fm
    state.settings = Settings(
        data_dir=state.settings.data_dir,
        embed_dim=8,
        chat_base_url="https://chat.example/v1",
        chat_api_key="chat-secret",
        embed_base_url="https://old.example/v1",
        embed_api_key="old-secret",
    )
    r = client.put(
        "/admin/settings",
        json={
            "values": {"embed_base_url": "https://new.example/v1", "embed_api_key": "new-secret"}
        },
    )
    assert r.status_code == 200, r.text
    assert state.settings.channel_settings("embed").base_url == "https://old.example/v1"
    assert state.settings.channel_settings("embed").api_key == "old-secret"
    assert (
        admin.draft_settings(state.settings, state.pending_settings)
        .channel_settings("embed")
        .api_key
        == "new-secret"
    )
    assert (
        client.put(
            "/admin/settings", json={"values": {"chat_base_url": "https://other.example/v1"}}
        ).status_code
        == 200
    )
    assert state.settings.channel_settings("chat").api_key == ""
    assert read_config()["chat_api_key"] == ""


async def test_unconfigured_provider_never_returns_mock_vectors():
    provider = get_provider(Settings())
    with pytest.raises(ProviderError, match="not configured"):
        await provider.embed(["test"])
    await provider.aclose()


def test_probes_are_independent_and_discover_dimension_without_saving(client):
    with respx.mock as router:
        chat = router.post("https://chat.example/v1/chat/completions").respond(
            200, json={"choices": [{"message": {"content": '{"ok":true}'}}]}
        )
        embed = router.post("http://127.0.0.1:11434/v1/embeddings").respond(
            200, json={"data": [{"index": 0, "embedding": [0.2] * 12}]}
        )
        result = client.post(
            "/admin/settings/test",
            json={
                "channel": "embed",
                "embed_base_url": "http://127.0.0.1:11434/v1",
                "embed_allow_no_key": True,
                "embed_model": "small",
            },
        ).json()
        assert result["embed"]["dim"] == 12 and not result["ok"]
        assert not chat.called
        assert "authorization" not in embed.calls.last.request.headers
        result = client.post(
            "/admin/settings/test",
            json={
                "channel": "chat",
                "chat_base_url": "https://chat.example/v1",
                "chat_api_key": "chat-secret",
            },
        ).json()
        assert result["ok"]
        assert chat.calls.last.request.headers["authorization"] == "Bearer chat-secret"
    assert read_config() == {}


@pytest.mark.parametrize("url", ["https://public.example/v1", "http://localhost.evil.example/v1"])
def test_keyless_remote_endpoint_is_rejected(client, url):
    assert (
        client.post(
            "/admin/settings/test", json={"embed_base_url": url, "embed_allow_no_key": True}
        ).status_code
        == 400
    )


def test_probe_errors_redact_secret_and_untrusted_validation_inputs(client, monkeypatch):
    async def fail(self, system, user):
        raise RuntimeError("upstream echoed super-secret-key")

    monkeypatch.setattr("facetmark.providers.OpenAICompatibleProvider.chat_json", fail)
    result = client.post(
        "/admin/settings/test", json={"channel": "chat", "chat_api_key": "super-secret-key"}
    )
    assert "super-secret-key" not in result.text
    assert not result.json()["ok"]
    result = client.put(
        "/admin/settings", json={"values": {"chat_api_key": "super-secret-key", "embed_dim": "bad"}}
    )
    assert result.status_code == 400 and "super-secret-key" not in result.text


def test_browse_filters_paging_ties_and_auth(client):
    state = client.app.state.fm
    for i in range(67):
        service.save_bookmark(
            state.conn,
            f"https://example.test/{i}",
            title=f"Title {i}",
            folder="folder' OR 1=1 --" if i == 0 else "Notes",
            tags=["one"] if i % 2 else ["two"],
            date_added=1700000000,
            settings=state.settings,
        )
    first = client.get("/bookmarks?limit=30").json()
    second = client.get("/bookmarks?limit=30&offset=30").json()
    assert first["total"] == 67 and first["has_more"]
    assert not {b["bookmark_id"] for b in first["items"]} & {
        b["bookmark_id"] for b in second["items"]
    }
    assert client.get("/bookmarks", params={"folder": "folder' OR 1=1 --"}).json()["total"] == 1
    assert client.get("/bookmarks?tag=one").json()["total"] == 33
    assert client.get("/bookmarks/facets").json()["domains"] == [
        {"value": "example.test", "count": 67}
    ]
    client.headers.pop("Authorization")
    assert client.get("/bookmarks").status_code == 401
    assert client.get("/bookmarks/facets").status_code == 401


def test_rediscovery_ranks_before_paging_without_changing_the_collection_scope(client):
    state = client.app.state.fm
    ids = [
        service.save_bookmark(state.conn, f"https://example.test/{i}", title=title,
                              date_added=1700000000 + i, folder="Elsewhere" if i == 3 else "Research",
                              settings=state.settings)["bookmark_id"]
        for i, title in enumerate(["Lighthouse navigation", "Atlas", "Index", "Lighthouse"])
    ]
    for bid in ids[1:3]:
        store_body(state.conn, bid, body="A guide to lighthouse navigation.")
    params = {"q": "lighthouse", "folder": "Research", "limit": 1}
    latest = client.get("/bookmarks", params=params).json()
    assert latest["items"][0]["bookmark_id"] == ids[2]
    pages = [client.get("/bookmarks", params={**params, "sort": "relevance", "offset": n}).json()
             for n in range(3)]
    paged_ids = [p["items"][0]["bookmark_id"] for p in pages]
    assert pages[0]["items"][0]["bookmark_id"] == ids[0]
    assert sorted(paged_ids) == sorted(ids[:3]) and len(set(paged_ids)) == 3
    assert all(p["total"] == 3 and p["summary_counts"] == latest["summary_counts"] for p in pages)
    filtered = client.get("/bookmarks", params={"q": "folder:Research", "sort": "relevance"}).json()
    assert filtered["items"][0]["bookmark_id"] == ids[2]
    assert all("match" not in item for item in filtered["items"])


def test_relevance_prefers_content_bearing_pages_over_identical_title_stubs(client):
    state = client.app.state.fm
    for i in range(4):
        service.save_bookmark(
            state.conn, f"https://stub.test/{i}", title="Quokka Atlas",
            date_added=1800000000 + i, folder="Stubs", settings=state.settings,
        )
    real_ids = []
    for i in range(4):
        bid = service.save_bookmark(
            state.conn, f"https://real.test/{i}", title="Quokka Atlas",
            date_added=1700000000 + i, folder="Real", settings=state.settings,
        )["bookmark_id"]
        store_body(state.conn, bid, body="Full saved notes about quokka navigation and fieldwork.")
        real_ids.append(bid)
    page = client.get("/bookmarks", params={"q": "Quokka Atlas", "sort": "relevance", "limit": 4}).json()
    assert page["sort"] == "relevance" and page["total"] == 8
    assert all(item["bookmark_id"] in real_ids and item["snippet"] for item in page["items"])


def test_deep_source_context_is_shared_by_library_quick_and_ranked_search(client):
    state = client.app.state.fm
    bid = service.save_bookmark(state.conn, "https://example.test/story", title="Archive",
                                settings=state.settings)["bookmark_id"]
    store_body(state.conn, bid, body="Archive " * 140 + "在海边找到蓝色灯塔，旁边有一座小桥。" + " Tail" * 140)
    q = "domain:example.test 蓝色灯塔 -unrelated"
    body = "Archive " * 140 + "在海边找到蓝色灯塔，旁边有一座小桥。" + " Tail" * 140
    for data, key in [
        (client.get("/bookmarks", params={"q": q}).json(), "items"),
        (client.get("/quick", params={"q": "蓝色灯塔", "with_match": "true"}).json(), "hits"),
        (client.post("/search", json={"q": "蓝色灯塔"}).json(), "hits"),
    ]:
        match = data[key][0]["match"]
        assert match["source"] == "body" and match["text"] == "蓝色灯塔"
        assert body[match["start"]:match["end"]] == match["text"]
        assert match["before"].endswith("在海边找到") and match["after"].startswith("，旁边")
        assert len(match["before"] + match["after"]) <= 160
    # Default /quick (used by omnibox) skips deep-body match extraction for speed.
    assert "match" not in client.get("/quick", params={"q": "蓝色灯塔"}).json()["hits"][0]
    assert "match" not in client.get("/bookmarks").json()["items"][0]


def test_browse_handles_url_sort_directive_and_invalid_tokens(client):
    from facetmark.collection import CollectionScope, matching_ids

    state = client.app.state.fm
    target = service.save_bookmark(
        state.conn, "https://github.com/example/rediscovery-slug-xyz", title="普通收藏",
        folder="IsoUrl", date_added=1000, settings=state.settings,
    )["bookmark_id"]
    a = service.save_bookmark(
        state.conn, "https://example.test/lh-a", title="Lighthouse alpha",
        folder="IsoSearch", date_added=1000, settings=state.settings,
    )["bookmark_id"]
    b = service.save_bookmark(
        state.conn, "https://example.test/lh-b", title="Lighthouse beta",
        folder="IsoSearch", date_added=2000, settings=state.settings,
    )["bookmark_id"]

    url_hit = client.get("/bookmarks", params={"q": "github.com/example/rediscovery-slug-xyz"}).json()
    assert target in [item["bookmark_id"] for item in url_hit["items"]]

    invalid = client.get(
        "/bookmarks",
        params={"q": "added:90d lighthouse", "folder": "IsoSearch", "sort": "relevance"},
    )
    assert invalid.status_code == 200
    assert invalid.json()["ignored"] == ["added:90d"] and invalid.json()["total"] == 2
    with pytest.raises(ValueError):
        list(matching_ids(state.conn, CollectionScope(q="added:90d lighthouse")))

    ordered = client.get(
        "/bookmarks", params={"q": "lighthouse sort:-date", "folder": "IsoSearch", "sort": "relevance"},
    ).json()
    assert ordered["sort"] == "oldest"
    assert [x["bookmark_id"] for x in ordered["items"]] == [a, b]

    filt = client.get("/bookmarks", params={"q": "folder:IsoSearch", "sort": "relevance"}).json()
    assert filt["sort"] == "newest" and filt["relevance_available"] is False
    assert [x["bookmark_id"] for x in filt["items"]] == [b, a]
    for extra_sort in ("domain", "-domain", "-title", "url", "-url", "opened", "-opened"):
        ok_sort = client.get("/bookmarks", params={"q": "lighthouse", "folder": "IsoSearch", "sort": extra_sort})
        assert ok_sort.status_code == 200 and ok_sort.json()["sort"] == extra_sort

    now_ts = int(time.time())
    recent = service.save_bookmark(
        state.conn, "https://example.test/recent-7d", title="Recent page",
        folder="IsoDate", date_added=now_ts, settings=state.settings,
    )["bookmark_id"]
    service.save_bookmark(
        state.conn, "https://example.test/old-30d", title="Old page",
        folder="IsoDate", date_added=now_ts - 30 * 86400, settings=state.settings,
    )
    dated = client.get("/bookmarks", params={"q": "added:<7d", "folder": "IsoDate"}).json()
    assert [x["bookmark_id"] for x in dated["items"]] == [recent]

    state.conn.execute("INSERT INTO enrichment(bookmark_id, summary) VALUES (?, ?)", (a, "已完成摘要"))
    state.conn.commit()
    done = client.get(
        "/bookmarks", params={"q": "lighthouse", "folder": "IsoSearch", "status": "done"},
    ).json()
    assert done["total"] == done["summary_counts"]["done"] == 1
    assert done["summary_counts"]["total"] == 2 and done["summary_counts"]["pending"] == 1


def test_store_enrichment_rebuilds_fts_from_full_saved_record(client):
    from facetmark.enrich.pipeline import Target, store_enrichment
    from facetmark.enrich.schema import Enrichment

    state = client.app.state.fm
    deep_token = "zephyrdeep7788"
    tag_word = "quokkatag"
    folder = "FolderQuokka"
    summary_word = "quokkasummaryphrase"
    bid = service.save_bookmark(
        state.conn, "https://example.test/long-enrich", title="Guide", folder=folder,
        tags=[tag_word], settings=state.settings,
    )["bookmark_id"]
    body = "front section " * 40 + f" {deep_token} " + "filler words " * 6000
    store_body(state.conn, bid, body=body)
    assert client.get("/bookmarks", params={"q": deep_token}).json()["total"] == 1

    # Target.body is prompt-truncated like iter_targets(body_chars=...) produces.
    target = Target(bid, f"https://example.test/{bid}", "Guide", folder, body[:1200],
                    "hash-1", False, "")
    store_enrichment(
        state.conn, target,
        Enrichment(summary=summary_word, ai_title="新标题", intent_queries=["why save"]),
        model="synthetic-test", language="zh", prompt_hash="ph1",
    )
    state.conn.commit()

    for term in (deep_token, tag_word, folder, summary_word, "新标题"):
        res = client.get("/bookmarks", params={"q": term}).json()
        assert bid in [item["bookmark_id"] for item in res["items"]], term


def test_discovery_requires_selection_and_rejects_arbitrary_path(client, monkeypatch, tmp_path):
    source = tmp_path / "Bookmarks"
    raw = json.dumps(
        {
            "roots": {
                "bookmark_bar": {
                    "type": "folder",
                    "children": [
                        {"type": "url", "name": "Synthetic", "url": "https://synthetic.test"}
                    ],
                }
            }
        }
    )
    source.write_text(raw)
    monkeypatch.setattr(
        "facetmark.workbench.discover_bookmark_files",
        lambda: [(source, "Test browser", "Test profile")],
    )
    listed = client.get("/admin/import/sources").json()["sources"]
    assert str(source) not in json.dumps(listed)
    assert client.post("/admin/import/source", json={"source_id": str(source)}).status_code == 404
    assert (
        client.post("/admin/import/source", json={"source_id": listed[0]["id"]}).status_code == 200
    )
    assert source.read_text() == raw
    assert client.get("/bookmarks").json()["total"] == 1


def test_rebuild_requires_confirmation_and_keeps_original_records(client):
    state = client.app.state.fm
    state.settings.use_mock_provider = True
    bid = service.save_bookmark(
        state.conn, "https://example.test", title="Retained", settings=state.settings
    )["bookmark_id"]
    ensure_vec_tables(state.conn, 8, state.settings.embed_model)
    upsert_content_vector(state.conn, bid, [0.1] * 8)
    assert client.put("/admin/settings", json={"values": {"embed_dim": 16}}).status_code == 200
    assert client.post("/admin/settings/apply", json={}).status_code == 409
    assert client.get("/bookmarks").json()["total"] == 1
    result = client.post("/admin/settings/apply", json={"confirm_rebuild": True})
    assert result.status_code == 200, result.text
    assert (
        result.json()["backup"]
        and (state.settings.data_dir / "backups" / result.json()["backup"]).is_file()
    )
    assert state.settings.embed_dim == 16 and not state.pending_settings
    assert get_meta(state.conn, "embed_dim") is None
    assert client.get("/quick?q=Retained").json()["total"] == 1


async def test_job_completion_and_shutdown_are_persisted(tmp_path, monkeypatch):
    async def complete(*args, **kwargs):
        return service.IndexReport()

    monkeypatch.setattr(service, "index_all", complete)
    runner = admin.JobRunner(tmp_path)
    runner.start(
        Settings(data_dir=tmp_path, use_mock_provider=True), fetch=False, limit=None, force=False
    )
    await runner._task
    assert admin.JobRunner(tmp_path).previous["state"] == "done"

    async def wait(*args, **kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(service, "index_all", wait)
    runner.start(
        Settings(data_dir=tmp_path, use_mock_provider=True), fetch=False, limit=None, force=False
    )
    await asyncio.sleep(0.01)
    await runner.shutdown()
    assert admin.JobRunner(tmp_path).previous["state"] == "interrupted"


def test_index_requires_real_config_test_and_explicit_consent(client):
    assert client.post("/admin/index", json={"confirmed": True}).status_code == 409
    state = client.app.state.fm
    state.settings = Settings(data_dir=state.settings.data_dir, api_key="test", embed_dim=8)
    assert client.post("/admin/index", json={}).status_code == 400
    assert client.post("/admin/index", json={"confirmed": True}).status_code == 409


async def test_vector_stages_reject_same_dimension_different_endpoint(client):
    from facetmark.db import SchemaMismatch, set_meta
    from facetmark.enrich.vectors import embed_content
    from facetmark.modelspace import space_id
    from facetmark.search.vectors import vector_lists

    state = client.app.state.fm
    original = Settings(data_dir=state.settings.data_dir, embed_dim=8, api_key="test")
    ensure_vec_tables(state.conn, 8, original.embed_model)
    set_meta(state.conn, "embedding_space", space_id(original))
    changed = original.model_copy(update={"embed_base_url": "https://different.example/v1"})
    with pytest.raises(SchemaMismatch, match="endpoint or model changed"):
        await vector_lists(state.conn, "question", settings=changed)
    with pytest.raises(SchemaMismatch, match="endpoint or model changed"):
        await embed_content(state.conn, settings=changed)


def test_session_filter_is_shared_by_browse_and_query(client):
    state = client.app.state.fm
    bids = [service.save_bookmark(state.conn, f"https://session.example/{i}", title=f"session target {i}", settings=state.settings)["bookmark_id"] for i in range(3)]
    sid = state.conn.execute("INSERT INTO session(started_at,ended_at,size,method) VALUES(1,2,2,'temporal')").lastrowid
    state.conn.executemany("INSERT INTO bookmark_session(bookmark_id,session_id) VALUES(?,?)", [(bid, sid) for bid in bids[:2]])
    state.conn.commit()
    browse = client.get(f"/bookmarks?session={sid}").json()
    search = client.get("/quick", params={"q": f"target session:{sid}"}).json()
    assert {row["bookmark_id"] for row in browse["items"]} == set(bids[:2])
    assert {row["bookmark_id"] for row in search["hits"]} == set(bids[:2])


def test_update_check_and_extension_connection_are_observed(client):
    assert not client.get("/admin/extension-status").json()["recently_connected"]
    client.get("/stats", headers={"X-Facetmark-Client": "extension"})
    assert client.get("/admin/extension-status").json()["recently_connected"]
    with respx.mock as router:
        route = router.get("https://api.github.com/repos/88lin/facetmark/releases/latest")
        route.respond(404)
        missing = client.post("/admin/updates/check").json()
        assert missing["latest"] is None
        assert missing["url"] == "https://github.com/88lin/facetmark/actions/workflows/ci.yml"
        route.respond(200, json={"tag_name": "v999.0.0"})
        assert client.post("/admin/updates/check").json()["available"]
        route.respond(503)
        assert client.post("/admin/updates/check").status_code == 502


@pytest.mark.parametrize("payload", [[], None, {}, {"tag_name": None}, {"tag_name": 12},
                                      {"tag_name": {}}, {"tag_name": ""}, {"tag_name": "not-a-version"}])
def test_malformed_update_metadata_reports_a_retryable_read_failure(client, payload):
    with respx.mock as router:
        router.get("https://api.github.com/repos/88lin/facetmark/releases/latest").respond(200, json=payload)
        response = client.post("/admin/updates/check")
    assert response.status_code == 502
    assert "retry or open the downloads" in response.json()["detail"]


def test_real_provider_setup_apply_index_and_search(client):
    """Exercise the HTTP provider contract without contacting a real model."""
    import httpx

    state = client.app.state.fm
    bid = service.save_bookmark(state.conn, "https://guide.example/sqlite", title="SQLite retrieval guide", settings=state.settings)["bookmark_id"]
    source_text = "SQLite stores bookmark text and its search index in a single local database."
    store_body(state.conn, bid, body=source_text)
    values = {
        "chat_base_url": "https://chat.example/v1", "chat_api_key": "chat-only",
        "chat_model": "chat-test", "embed_base_url": "https://embed.example/v1",
        "embed_api_key": "embed-only", "embed_model": "embed-test", "embed_dim": 8,
    }
    assert not state.settings.use_mock_provider
    with respx.mock as router:
        chat = router.post("https://chat.example/v1/chat/completions").respond(200, json={"choices": [{"message": {"content": json.dumps({"title": "SQLite for reliable local retrieval", "summary": "SQLite provides a reliable local retrieval store.", "key_points": ["Keep the source"], "entities": ["SQLite"], "topics": ["databases"], "utility": "reference", "content_type": "article", "intent_queries": ["How does SQLite store local data?"]})}}]})

        def embeddings(request):
            payload = json.loads(request.content)
            assert request.headers["authorization"] == "Bearer embed-only"
            return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.0] + [0.0] * 7} for i, _ in enumerate(payload["input"])]})

        router.post("https://embed.example/v1/embeddings").mock(side_effect=embeddings)
        assert client.put("/admin/settings", json={"values": values}).status_code == 200
        assert client.post("/admin/settings/apply", json={}).status_code == 409
        for channel in ("chat", "embed"):
            probe = client.post("/admin/settings/test", json={"channel": channel})
            assert probe.status_code == 200 and probe.json()["ok"], probe.text
        assert client.post("/admin/settings/apply", json={}).status_code == 200
        assert client.post("/admin/index", json={"confirmed": True, "fetch": False}).status_code == 200
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = client.get("/admin/job").json()
            if job["state"] not in ("running", "cancelling"):
                break
            time.sleep(.02)
        assert job["state"] == "done", job
        record = client.get(f"/bookmark/{bid}").json()
        assert record["ai_title"] == "SQLite for reliable local retrieval"
        assert record["title"] == "SQLite retrieval guide"
        assert record["indexed"]["summary_basis"] == "body"
        assert all(call.request.headers["authorization"] == "Bearer chat-only" for call in chat.calls)
        assert any(source_text in call.request.content.decode() for call in chat.calls)
        result = client.post("/search", json={"q": "SQLite"})
        assert result.status_code == 200 and bid in [row["bookmark_id"] for row in result.json()["hits"]]
        assert client.get("/admin/setup-status").json()["has_vectors"]


def test_opencode_detection_probe_save_and_actual_configuration_agree(client, tmp_path, monkeypatch):
    script = tmp_path / "fixture_agent.py"
    script.write_text('''import json, sys
assert 'Return exactly' in sys.stdin.read()
print(json.dumps({"type":"text", "part":{"text":'{"ok":true}'}}))
''', encoding="utf-8")
    monkeypatch.setattr("facetmark.local_agents.resolve_command",
                        lambda agent: [sys.executable, str(script)] if agent == "opencode" else None)
    monkeypatch.setattr("facetmark.local_agents.Path.home", lambda: tmp_path)
    for key in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT", "OPENCODE_AUTH_CONTENT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    detected = client.get("/admin/agents").json()["agents"]
    assert [agent["id"] for agent in detected if agent["installed"]] == ["opencode"]
    values = {"chat_backend": "agent", "chat_agent": "opencode"}
    result = client.post("/admin/settings/test", json={"channel": "chat", **values})
    assert result.status_code == 200 and result.json()["chat"]["ok"], result.text
    assert result.json()["chat"]["model"] == "opencode/configured default"
    assert client.put("/admin/settings", json={"values": values}).status_code == 200
    status = client.get("/admin/setup-status").json()
    assert status["channels"]["chat"]["configured"] and status["channels"]["chat"]["tested"]
    assert status["channels"]["chat"]["validation"] == "ready"
    assert status["channels"]["chat"]["tested_model"] == "opencode/configured default"
    assert client.app.state.fm.settings.chat_agent == "opencode"
    monkeypatch.setattr("facetmark.local_agents.resolve_command", lambda _: None)
    assert not client.get("/admin/setup-status").json()["channels"]["chat"]["tested"]
