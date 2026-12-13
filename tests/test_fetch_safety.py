"""Destination checks with simulated DNS and socket streams; no real network."""

from __future__ import annotations

from collections import deque

import httpcore
import httpx
import pytest

from facetmark.fetch import safety
from facetmark.fetch.client import FetchPolicy, Verdict, fetch_many
from facetmark.fetch.robots import RobotsCache


class RecordingStream(httpcore.AsyncMockStream):
    def __init__(self, response):
        super().__init__(response if isinstance(response, list) else [response])
        self.writes = []
        self.server_hostname = None

    async def write(self, buffer, timeout=None):
        self.writes.append(buffer)

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.server_hostname = server_hostname
        return self


class RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.connected = []
        self.streams = []

    async def connect_tcp(self, host, port, **kwargs):
        self.connected.append((host, port))
        stream = RecordingStream(self.responses.popleft())
        self.streams.append(stream)
        return stream


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.20.0.1", "192.168.1.1", "169.254.169.254", "198.18.0.20",
    "100.100.100.200", "168.63.129.16", "0.0.0.0", "224.0.0.1", "192.0.2.1",
    "::1", "fe80::1", "fc00::1", "ff02::1", "::ffff:127.0.0.1", "2002:7f00:1::",
])
def test_local_reserved_metadata_and_tunnel_addresses_are_not_public(address):
    assert not safety.public_address(address)


@pytest.mark.parametrize("address", ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111"])
def test_globally_routed_addresses_are_supported(address):
    assert safety.public_address(address)


async def test_dns_answer_is_pinned_and_keeps_original_host_and_tls_name(monkeypatch):
    lookups = []

    async def resolve(host, port):
        lookups.append((host, port))
        # A second lookup would be unsafe; the TCP backend must receive the
        # first checked numeric address instead of resolving this name again.
        return ["93.184.216.34"] if len(lookups) == 1 else ["127.0.0.1"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    backend = RecordingBackend(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        response = await client.get("https://public.test/article")
    assert response.text == "ok"
    assert lookups == [("public.test", 443)]
    assert backend.connected == [("93.184.216.34", 443)]
    assert backend.streams[0].server_hostname == "public.test"
    assert b"Host: public.test" in b"".join(backend.streams[0].writes)


async def test_mixed_dns_answers_fail_before_opening_any_socket(monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34", "10.0.0.1"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    backend = RecordingBackend()
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("https://mixed.test")
    assert backend.connected == []


async def test_fake_ip_dns_has_a_distinct_error_and_is_not_queued(monkeypatch):
    async def resolve(host, port):
        return ["198.19.0.20"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    backend = RecordingBackend()
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        batch = await fetch_many(["https://example.com/page"], client=client)
    result = batch.results[0]
    assert result.verdict is Verdict.DNS_FAIL and "Fake-IP" in result.error
    assert not result.should_defer_to_browser and not backend.connected


def proxy_dns_fixture(monkeypatch, answers):
    queries = []
    monkeypatch.setattr(safety, "system_proxy_endpoint", lambda: None)

    def lookup(request):
        queries.append(request.url)
        kind = request.url.params["type"]
        return httpx.Response(200, json={"Status": 0, "Answer": [
            {"data": address, "type": 1 if kind == "A" else 28}
            for address in answers.get(kind, [])
        ]})

    monkeypatch.setattr(safety, "system_proxy_dns_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lookup), trust_env=False,
    ))
    return queries


@pytest.mark.parametrize(("scheme", "port", "server_name"), [("https", 443, "example.com"), ("http", 80, None)])
@pytest.mark.parametrize("local_dns_fails", [False, True])
async def test_system_proxy_carries_the_page_request_and_pins_the_checked_address(monkeypatch, scheme, port, server_name, local_dns_fails):
    async def resolve(host, _port):
        if host == "example.com" and local_dns_fails:
            raise OSError("No local DNS response")
        return ["198.18.0.42"] if host == "example.com" else ["127.0.0.1"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    proxy_dns_fixture(monkeypatch, {"A": ["93.184.216.34"]})
    monkeypatch.setattr(safety, "system_proxy_endpoint", lambda: httpx.URL("http://127.0.0.1:7890"))
    backend = RecordingBackend([b"HTTP/1.1 200 Connection Established\r\n\r\n",
                                b"HTTP/1.1 302 Found\r\nLocation: http://private.test/\r\nContent-Length: 0\r\n\r\n"])
    transport = safety.PublicFetchTransport(fake_ip_dns=True, backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get(f"{scheme}://example.com/read", follow_redirects=True)
    assert backend.connected == [("127.0.0.1", 7890)]
    assert backend.streams[0].server_hostname == server_name
    wire = b"".join(backend.streams[0].writes)
    assert f"CONNECT 93.184.216.34:{port} HTTP/1.1".encode() in wire
    assert b"GET /read HTTP/1.1" in wire and b"Host: example.com" in wire


async def test_opt_in_fake_ip_lookup_pins_a_real_address_and_keeps_the_original_origin(monkeypatch):
    async def resolve(host, port):
        return ["198.18.0.42"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    queries = proxy_dns_fixture(monkeypatch, {"A": ["93.184.216.34"], "AAAA": ["2606:4700:4700::1111"]})
    backend = RecordingBackend(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
    transport = safety.PublicFetchTransport(fake_ip_dns=True, backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        assert (await client.get("https://example.com/private-path?draft=not-for-dns")).text == "ok"
    assert len(queries) == 2 and {url.params["type"] for url in queries} == {"A", "AAAA"}
    assert all(url.host == "cloudflare-dns.com" and set(url.params) == {"name", "type"}
               and url.params["name"] == "example.com" for url in queries)
    assert backend.connected == [("93.184.216.34", 443)]
    assert backend.streams[0].server_hostname == "example.com"
    assert b"Host: example.com" in b"".join(backend.streams[0].writes)


@pytest.mark.parametrize("host,answers,expected_queries", [
    ("example.com", ["198.18.0.42"], 2),
    ("private.example.com", ["10.1.2.3"], 0),
    ("mixed.example.com", ["198.18.0.42", "127.0.0.1"], 0),
    ("198.18.0.42", ["198.18.0.42"], 0),
    ("router.local", ["198.18.0.42"], 0),
    ("local-site.test", ["198.18.0.42"], 0),
])
async def test_fake_ip_opt_in_never_dials_private_or_synthetic_addresses(monkeypatch, host, answers, expected_queries):
    async def resolve(_host, _port):
        return answers

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    queries = proxy_dns_fixture(monkeypatch, {"A": ["93.184.216.34", "10.20.30.40"]})
    backend = RecordingBackend()
    transport = safety.PublicFetchTransport(fake_ip_dns=True, backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(f"https://{host}/article")
    assert len(queries) == expected_queries and backend.connected == []


@pytest.mark.parametrize("destination", ["http://127.0.0.1/admin", "http://metadata.test/latest"])
async def test_each_redirect_destination_is_checked(monkeypatch, destination):
    async def resolve(host, port):
        return ["93.184.216.34"] if host == "public.test" else ["169.254.169.254"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    redirect = f"HTTP/1.1 302 Found\r\nLocation: {destination}\r\nContent-Length: 0\r\n\r\n".encode()
    backend = RecordingBackend(redirect)
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=True) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("http://public.test/article")
    assert backend.connected == [("93.184.216.34", 80)]


@pytest.mark.parametrize("redirect_host", ["secret.test", "secret.test."])
async def test_privacy_excluded_redirect_is_rejected_before_dns(monkeypatch, redirect_host):
    lookups = []

    async def resolve(host, port):
        lookups.append(host)
        return ["93.184.216.34"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    queries = proxy_dns_fixture(monkeypatch, {"A": ["93.184.216.34"]})
    backend = RecordingBackend(
        f"HTTP/1.1 302 Found\r\nLocation: https://{redirect_host}/page\r\nContent-Length: 0\r\n\r\n".encode(),
    )
    transport = safety.PublicFetchTransport(backend=backend, excluded_domains=("secret.test",), fake_ip_dns=True)
    async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=True) as client:
        with pytest.raises(httpx.ConnectError, match="privacy-excluded"):
            await client.get("https://public.test/article")
    assert lookups == ["public.test"]
    assert queries == []
    assert len(backend.connected) == 1


async def test_robots_redirect_cannot_reach_private_host(monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"] if host == "public.test" else ["10.0.0.1"]

    monkeypatch.setattr(safety, "resolve_addresses", resolve)
    backend = RecordingBackend(
        b"HTTP/1.1 302 Found\r\nLocation: http://private.test/robots.txt\r\nContent-Length: 0\r\n\r\n",
    )
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        rules = await RobotsCache("facetmark").get(client, "http://public.test/article")
    assert rules.unreachable
    assert backend.connected == [("93.184.216.34", 80)]
    assert b"GET /robots.txt" in b"".join(backend.streams[0].writes)


async def test_credential_urls_are_not_sent_to_the_network():
    backend = RecordingBackend()
    transport = safety.PublicFetchTransport(backend=backend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        with pytest.raises(httpx.ConnectError, match="without credentials"):
            await client.get("https://name:password@public.test/article")
    assert backend.connected == []


async def test_owned_fetch_client_rejects_loopback_without_socket_or_proxy(monkeypatch):
    sockets = []

    async def connect(*args, **kwargs):
        sockets.append((args, kwargs))
        raise AssertionError("No socket should be opened for loopback")

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.test:8080")
    result = await fetch_many(["http://127.0.0.1/private"], policy=FetchPolicy())
    assert result.results[0].verdict is Verdict.UNREACHABLE
    assert not result.results[0].should_defer_to_browser
    assert sockets == []


def test_system_proxy_endpoint_accepts_schemeless_loopback_proxy(monkeypatch):
    monkeypatch.setattr(safety, "getproxies", lambda: {"https": "127.0.0.1:7897"})
    proxy = safety.system_proxy_endpoint()
    assert proxy == httpx.URL("http://127.0.0.1:7897")


async def test_resolve_fake_ip_falls_back_when_primary_doh_fails():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "cloudflare-dns.com" in str(request.url):
            return httpx.Response(503)
        kind = request.url.params["type"]
        if kind == "A":
            return httpx.Response(200, json={"Status": 0, "Answer": [{"type": 1, "data": "93.184.216.34"}]})
        return httpx.Response(200, json={"Status": 0, "Answer": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False) as client:
        addresses = await safety.resolve_fake_ip(client, "example.com")
    assert addresses == ["93.184.216.34"]
    assert any("dns.google" in u for u in seen)
