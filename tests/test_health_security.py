"""Link health checks must use the SSRF-checked fetch transport on every hop."""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

import httpcore
import httpx

from facetmark import health
from facetmark.fetch import safety
from facetmark.fetch.client import FetchPolicy
from facetmark.fetch.safety import PublicFetchTransport
from facetmark.health import local as health_local


def _spy_client_factory(monkeypatch):
    original = httpx.AsyncClient
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    return calls


def test_probe_many_default_client_uses_public_fetch_transport(monkeypatch):
    calls = _spy_client_factory(monkeypatch)
    out = asyncio.run(health_local.probe_many([], policy=FetchPolicy(), client=None))
    assert out == []
    assert len(calls) == 1
    assert isinstance(calls[0].get("transport"), PublicFetchTransport)
    assert calls[0].get("trust_env") is False


def test_check_bookmarks_default_client_uses_public_fetch_transport(monkeypatch):
    calls = _spy_client_factory(monkeypatch)
    rows = [{
        "id": 7, "url": "https://public.example/page",
        "known_chars": 0, "known_body": "", "known_hash": "", "title": "page",
    }]
    monkeypatch.setattr(health, "due_for_check", lambda *a, **k: rows)

    async def fake_probe_many(targets, *, policy, client, soft_gone_ratio):
        return []

    monkeypatch.setattr(health, "probe_many", fake_probe_many)
    conn = sqlite3.connect(":memory:")
    st = SimpleNamespace(health_soft_gone_length_ratio=0.3)
    rep = asyncio.run(health.check_bookmarks(
        conn, settings=st, policy=FetchPolicy(), client=None, save_recovered=False,
    ))
    assert rep.probed == 0
    assert len(calls) == 1
    assert isinstance(calls[0].get("transport"), PublicFetchTransport)
    assert calls[0].get("trust_env") is False


class _RedirectStream(httpcore.AsyncMockStream):
    def __init__(self, response):
        super().__init__([response])
        self.writes = []

    async def write(self, buffer, timeout=None):
        self.writes.append(buffer)

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return self


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self):
        self.connected = []
        self._responses = [
            b"HTTP/1.1 302 Found\r\nLocation: http://169.254.169.254/latest/meta-data\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\nsecret",
        ]

    async def connect_tcp(self, host, port, **kwargs):
        self.connected.append((host, port))
        return _RedirectStream(self._responses.pop(0))


def test_health_redirect_to_metadata_ip_never_opens_socket(monkeypatch):
    real_transport = PublicFetchTransport
    backend = _RecordingBackend()

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    monkeypatch.setattr(
        health_local, "PublicFetchTransport",
        lambda **kw: real_transport(**kw, backend=backend),
    )
    policy = FetchPolicy(respect_robots=False, concurrency=1)
    out = asyncio.run(health_local.probe_many(
        [{"url": "https://public.test/redirect"}],
        policy=policy,
        client=None,
    ))
    assert len(out) == 1
    assert ("169.254.169.254", 80) not in backend.connected
    assert all(host != "169.254.169.254" for host, _ in backend.connected)
    assert ("93.184.216.34", 443) in backend.connected
