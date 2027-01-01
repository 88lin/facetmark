"""Browse results expose lexical/url match facets so the UI can explain matches."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from facetmark import service
from facetmark.api import create_app
from facetmark.config import Settings
from facetmark.fetch import store as fetchstore


@pytest.fixture()
def client(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "browse-facets",
        use_mock_provider=True,
        embed_dim=32,
        chat_model="demo",
        embed_model="demo",
        health_enable_external=False,
        privacy_excluded_domains=(),
    )
    with TestClient(create_app(settings), client=("127.0.0.1", 40201)) as client:
        client.headers["Authorization"] = f"Bearer {client.app.state.fm.token}"
        yield client


def _seed(client):
    state = client.app.state.fm
    settings = state.settings
    b1 = service.save_bookmark(
        state.conn, "https://port.example/path/guide", title="Zephyr atlas guide",
        folder="IsoFacets", settings=settings,
    )["bookmark_id"]
    fetchstore.store_body(state.conn, b1, body="Coastal field notes and navigation charts.")
    b2 = service.save_bookmark(
        state.conn, "https://other.example/plain", title="Harbor notes",
        folder="IsoFacets", settings=settings,
    )["bookmark_id"]
    fetchstore.store_body(state.conn, b2, body="Zephyr appears inside this body passage.")
    state.conn.commit()
    return b1, b2


def test_browse_reports_matching_lexical_facets_per_item(client):
    b1, b2 = _seed(client)
    data = client.get("/bookmarks", params={"q": "zephyr", "sort": "relevance"}).json()
    assert data["total"] == 2
    by_id = {item["bookmark_id"]: item for item in data["items"]}
    assert set(by_id) == {b1, b2}
    for item in data["items"]:
        assert isinstance(item["facets"], list)
        assert "lex_seg" in item["facets"] or "lex_tri" in item["facets"]


def test_browse_reports_url_facet_and_empty_facets_for_filter_only_queries(client):
    b1, _ = _seed(client)
    url_data = client.get("/bookmarks", params={"q": "port.example/path"}).json()
    target = next(item for item in url_data["items"] if item["bookmark_id"] == b1)
    assert "url" in target["facets"]

    folder_only = client.get("/bookmarks", params={"q": "folder:IsoFacets"}).json()
    assert folder_only["total"] == 2
    assert all(item["facets"] == [] for item in folder_only["items"])
