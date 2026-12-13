"""Public-page HTTP transport with DNS validation at the actual connection.

Checking a hostname and then handing it back to a resolver leaves a rebinding
window. The backend below connects to the validated numeric address instead;
httpcore still owns the original origin, Host header and TLS server name.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
from urllib.request import getproxies

import h11
import httpcore
import httpx

from ..dns import doh_query
from ..normalize import host_excluded

# Azure's platform virtual IP is globally numbered but serves host metadata.
_PLATFORM_ADDRESSES = frozenset({"168.63.129.16"})
_FAKE_IP_RANGE = ipaddress.ip_network("198.18.0.0/15")
_FAKE_IP_V6_RANGE = ipaddress.ip_network("fc00::/7")
_PUBLIC_DNS_ENDPOINT = "https://cloudflare-dns.com/dns-query"
_FALLBACK_DNS_ENDPOINT = "https://dns.google/resolve"
_LOCAL_SUFFIXES = ("local", "localhost", "lan", "internal", "home.arpa", "test", "invalid", "example", "onion")


def public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if (not address.is_global or address.is_multicast or address.is_reserved
            or "%" in value or str(address) in _PLATFORM_ADDRESSES):
        return False
    if isinstance(address, ipaddress.IPv6Address):
        # Transition/tunnel addresses can carry an otherwise blocked IPv4
        # destination. Ordinary globally routed IPv6 remains supported.
        return not (address.ipv4_mapped or address.sixtofour or address.teredo)
    return True


async def resolve_addresses(host: str, port: int) -> list[str]:
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        rows = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM,
        )
        return list(dict.fromkeys(row[4][0] for row in rows))


def system_proxy_endpoint() -> httpx.URL | None:
    proxies = getproxies()
    for key in ("https", "http", "all"):
        value = (proxies.get(key) or "").strip()
        if not value:
            continue
        if "://" not in value:
            value = f"http://{value}"
        try:
            proxy = httpx.URL(value)
            if (proxy.scheme != "http" or proxy.userinfo or proxy.path not in ("", "/")
                    or proxy.query or proxy.fragment):
                continue
            if proxy.host == "localhost":
                proxy = proxy.copy_with(host="127.0.0.1")
            if not ipaddress.ip_address(proxy.host).is_loopback:
                continue
            return proxy
        except (ValueError, httpx.InvalidURL):
            continue
    return None


def system_proxy_dns_client() -> httpx.AsyncClient | None:
    proxy = system_proxy_endpoint()
    return httpx.AsyncClient(proxy=proxy, trust_env=False, follow_redirects=False) if proxy else None


async def resolve_fake_ip(client: httpx.AsyncClient, host: str) -> list[str]:
    for endpoint in (_PUBLIC_DNS_ENDPOINT, _FALLBACK_DNS_ENDPOINT):
        replies = await asyncio.gather(
            doh_query(client, host, endpoint, record_type="A"),
            doh_query(client, host, endpoint, record_type="AAAA"),
        )
        addresses = list(dict.fromkeys(address for reply in replies for address in reply.addresses))
        if addresses or not all(reply.error for reply in replies):
            return addresses
    return []


class PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, *, excluded_domains=(), backend=None, dns_client=None, proxy=None):
        self.excluded_domains = tuple(excluded_domains)
        self.backend = backend or httpcore.AnyIOBackend()
        self.dns_client = dns_client
        self.proxy = proxy

    async def _connect_proxy(self, address, port, timeout, local_address, socket_options):
        proxy = self.proxy
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout if timeout is not None else None

        def remaining():
            return max(0.0, deadline - loop.time()) if deadline is not None else None

        stream = await self.backend.connect_tcp(proxy.host, proxy.port or 80, timeout=timeout,
            local_address=local_address, socket_options=socket_options)
        target = f"[{address}]:{port}" if ":" in address else f"{address}:{port}"
        handshake = h11.Connection(h11.CLIENT, max_incomplete_event_size=8192)
        try:
            opening = handshake.send(h11.Request(method="CONNECT", target=target, headers=[("Host", target)]))
            await stream.write(opening + handshake.send(h11.EndOfMessage()), timeout=remaining())
            while True:
                reply = handshake.next_event()
                if isinstance(reply, h11.Response):
                    break
                if isinstance(reply, h11.InformationalResponse):
                    continue
                if reply is not h11.NEED_DATA or remaining() == 0:
                    raise httpcore.ConnectError("System proxy did not open a tunnel")
                handshake.receive_data(await stream.read(4096, timeout=remaining()))
            if not 200 <= reply.status_code < 300 or handshake.trailing_data[0]:
                raise httpcore.ConnectError(f"System proxy refused the tunnel (HTTP {reply.status_code})")
        except BaseException as exc:
            await stream.aclose()
            if isinstance(exc, (h11.ProtocolError, httpcore.ReadError, httpcore.WriteError,
                                httpcore.ReadTimeout, httpcore.WriteTimeout)):
                raise httpcore.ConnectError("System proxy tunnel could not be opened") from exc
            raise
        return stream

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if host_excluded(host, self.excluded_domains):
            raise httpcore.ConnectError("Fetch destination is privacy-excluded")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout if timeout is not None else None
        name = host.rstrip(".").lower()
        public_name = ("." in name and ":" not in name and not name.replace(".", "").isdigit()
                       and not host_excluded(name, _LOCAL_SUFFIXES))
        proxy_dns = public_name and self.dns_client is not None
        try:
            try:
                local_timeout = timeout / 2 if proxy_dns and timeout else timeout
                addresses = await asyncio.wait_for(resolve_addresses(host, port), local_timeout)
            except (OSError, asyncio.TimeoutError):
                if not proxy_dns:
                    raise
                addresses = []
            parsed_addrs = [ipaddress.ip_address(a) for a in addresses]
            fake = public_name and bool(parsed_addrs) and any(
                a in _FAKE_IP_RANGE for a in parsed_addrs
            ) and all(
                a in _FAKE_IP_RANGE or a in _FAKE_IP_V6_RANGE for a in parsed_addrs
            )
            if fake or (proxy_dns and not addresses):
                reason = "DNS lookup returned a Fake-IP (198.18.0.0/15)" if fake else "Fetch destination DNS lookup failed"
                if self.dns_client is None:
                    raise httpcore.ConnectError(reason)
                remaining = max(0.0, deadline - loop.time()) if deadline is not None else None
                addresses = await asyncio.wait_for(resolve_fake_ip(self.dns_client, name), remaining)
                if not addresses:
                    raise httpcore.ConnectError(reason + "; public DNS provided no address")
        except asyncio.TimeoutError as exc:
            raise httpcore.ConnectTimeout("Fetch destination DNS lookup timed out") from exc
        except (OSError, ValueError) as exc:
            raise httpcore.ConnectError("Fetch destination DNS lookup failed") from exc
        # Reject mixed public/private answers as a whole, including every
        # fallback address. A subsequent connection resolves and checks again.
        if not addresses or not all(public_address(address) for address in addresses):
            raise httpcore.ConnectError("Public-page fetch blocked a non-public destination")
        last_error = None
        for address in addresses:
            remaining = max(0.0, deadline - loop.time()) if deadline is not None else None
            if remaining == 0:
                raise httpcore.ConnectTimeout("Fetch connection timed out")
            try:
                if self.proxy:
                    return await self._connect_proxy(address, port, remaining, local_address, socket_options)
                return await self.backend.connect_tcp(
                    address, port, timeout=remaining, local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        assert last_error is not None
        raise last_error

    async def connect_unix_socket(self, *args, **kwargs):
        raise httpcore.ConnectError("Public-page fetch does not use Unix sockets")

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


class PublicFetchTransport(httpx.AsyncHTTPTransport):
    """Apply destination policy to every HTTP request, redirects included."""

    def __init__(self, *, excluded_domains=(), max_connections=30, backend=None, fake_ip_dns=False):
        self.excluded_domains = tuple(excluded_domains)
        proxy = system_proxy_endpoint() if fake_ip_dns else None
        self._dns_client = system_proxy_dns_client() if fake_ip_dns else None
        # AsyncHTTPTransport delegates request/error/response adaptation to
        # this pool. httpx exposes no network_backend constructor parameter;
        # keep that one adapter detail here instead of rewriting its protocol.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(), max_connections=max_connections,
            max_keepalive_connections=max_connections,
            network_backend=PublicNetworkBackend(excluded_domains=excluded_domains, backend=backend,
                                                 dns_client=self._dns_client, proxy=proxy),
        )

    async def __aexit__(self, *exc_info):
        await self.aclose()

    async def aclose(self):
        try:
            await super().aclose()
        finally:
            if self._dns_client is not None:
                await self._dns_client.aclose()

    async def handle_async_request(self, request):
        url = request.url
        if url.scheme not in {"http", "https"} or not url.host or url.username or url.password:
            raise httpx.ConnectError("Fetch requires an HTTP(S) URL without credentials", request=request)
        if host_excluded(url.host, self.excluded_domains):
            raise httpx.ConnectError("Fetch destination is privacy-excluded", request=request)
        return await super().handle_async_request(request)
