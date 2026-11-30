"""Channel A: fetch pages directly from the service.

Politeness is not optional here. This runs against a few thousand hosts that
never asked to be crawled, from a home IP, on behalf of one person. The limits
below are deliberately conservative: a global concurrency cap, at most two
in-flight requests to any one host, and a minimum interval between requests to
the same host regardless of concurrency.

What this module will *not* do is retry its way past a refusal. A 401, 403 or
429 means channel A is the wrong tool, and the job is handed to channel B (the
browser extension), where the user's own session and cookies apply and where
the request is indistinguishable from the user visiting the page -- because
that is what it is.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import Enum

import httpx

from .extract import (
    CONFIGURATION_ERROR,
    DESCRIPTION_EXTRACTOR,
    extract,
    has_access_gate,
    is_application_configuration,
    looks_like_wall,
    meta_description,
)
from .render import RENDERER_UNAVAILABLE, PublicPageRenderer
from .response import PLAIN_TEXT_TYPES, media_type, read_text, requires_verification, stream_page
from .robots import DEFAULT_ROBOTS_TOKEN, RobotsCache
from .safety import PublicFetchTransport

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36 facetmark/0.1 (personal bookmark indexer)"
)

#: Hosts that render everything client-side. Sending channel A at these wastes a
#: request and a rate-limit slot to receive an empty shell.
SPA_HOSTS: frozenset[str] = frozenset({
    "twitter.com", "x.com", "www.instagram.com", "instagram.com",
    "www.facebook.com", "facebook.com", "www.linkedin.com", "linkedin.com",
    "www.xiaohongshu.com", "xiaohongshu.com", "www.zhihu.com", "zhihu.com",
    "weibo.com", "www.weibo.com", "www.douyin.com", "douyin.com",
    "docs.google.com", "drive.google.com", "mail.google.com",
    "www.notion.so", "notion.so", "www.figma.com", "figma.com",
    "mp.weixin.qq.com", "docs.qq.com", "www.yuque.com", "yuque.com",
})

MAX_BYTES = 3_000_000  # 3 MB: past this it is a download, not an article.

#: Documents smaller than this are taken at face value. A 2 KB page that yields
#: 130 characters is not a failed extraction -- it is a short page, and sending
#: it round the browser channel would produce the same 130 characters after
#: spending one of the user's tabs. Above this, a thin result means the text is
#: probably somewhere we could not reach, which is what channel B is for.
#: (Found by the P2 smoke test: example.com kept being deferred forever.)
SMALL_DOC_BYTES = 8_000


class Verdict(str, Enum):
    OK = "ok"
    EMPTY = "empty"                # 200, but nothing worth indexing
    WALL = "wall"                  # 200, but a bot check or login gate
    VERIFICATION_REQUIRED = "verification_required"
    REFUSED = "refused"            # 401 / 403 / 429
    NOT_FOUND = "not_found"        # 404 / 410
    SERVER_ERROR = "server_error"  # 5xx
    DNS_FAIL = "dns_fail"
    UNREACHABLE = "unreachable"    # timeout, reset, TLS failure
    SKIPPED = "skipped"            # non-http(s), or a known SPA host
    TOO_LARGE = "too_large"
    NOT_HTML = "not_html"
    ROBOTS_DENIED = "robots_denied"  # the host's robots.txt disallows this path


#: Verdicts where the browser channel has a real chance of doing better.
#:
#: ``ROBOTS_DENIED`` is deliberately **not** in this set. Channel B would in fact
#: succeed -- it is the user's own browser and session -- and that is precisely
#: the manoeuvre robots.txt exists to prevent. A page refused here stays
#: title-only in the index, and the user is told which pages and why.
DEFER_TO_BROWSER: frozenset[Verdict] = frozenset({
    Verdict.REFUSED, Verdict.WALL, Verdict.EMPTY, Verdict.SKIPPED,
})


@dataclass(slots=True)
class FetchResult:
    url: str
    verdict: Verdict
    http_status: int | None = None
    final_url: str = ""
    body: str = ""
    title: str = ""
    extractor: str = "none"
    error: str = ""
    elapsed_ms: int = 0

    @property
    def should_defer_to_browser(self) -> bool:
        return self.verdict in DEFER_TO_BROWSER


@dataclass(slots=True)
class FetchPolicy:
    concurrency: int = 30
    per_host_concurrency: int = 2
    per_host_min_interval_s: float = 0.5
    timeout_s: float = 15.0
    max_redirects: int = 5
    user_agent: str = DEFAULT_UA
    skip_spa_hosts: bool = True
    max_bytes: int = MAX_BYTES
    respect_robots: bool = True
    #: What an *unreachable* robots.txt means. ``"allow"`` (default) keeps a
    #: flaky CDN from quietly deleting the user's own pages from their own
    #: index; ``"deny"`` is the letter of RFC 9309.
    robots_on_error: str = "allow"
    #: Ceiling on an honoured ``Crawl-delay``. Some hosts publish 30s or more,
    #: aimed at search engines sweeping millions of URLs; a personal library has
    #: a handful per host and would otherwise stall the whole sweep on one site.
    max_crawl_delay_s: float = 5.0
    excluded_domains: tuple[str, ...] = ()
    fake_ip_dns: bool = False


class _HostLimiter:
    """Per-host concurrency *and* spacing. Concurrency alone is not politeness:
    two slots can still fire back-to-back forever."""

    def __init__(self, policy: FetchPolicy) -> None:
        self._policy = policy
        self._sems: dict[str, asyncio.Semaphore] = {}
        self._next_ok: dict[str, float] = defaultdict(float)
        self._intervals: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def note_crawl_delay(self, host: str, delay: float | None) -> None:
        """Raise this host's spacing to its published ``Crawl-delay``.

        Only ever raises. A host asking for less than our own floor does not get
        to talk us into being ruder than we already decided to be.
        """
        if not delay or delay <= 0:
            return
        delay = min(delay, self._policy.max_crawl_delay_s)
        if delay > self._intervals.get(host, self._policy.per_host_min_interval_s):
            self._intervals[host] = delay

    def interval_for(self, host: str) -> float:
        return self._intervals.get(host, self._policy.per_host_min_interval_s)

    async def acquire(self, host: str) -> asyncio.Semaphore:
        async with self._lock:
            sem = self._sems.get(host)
            if sem is None:
                sem = self._sems[host] = asyncio.Semaphore(self._policy.per_host_concurrency)
        await sem.acquire()
        try:
            async with self._lock:
                wait = self._next_ok[host] - time.monotonic()
                self._next_ok[host] = max(
                    time.monotonic(), self._next_ok[host]
                ) + self.interval_for(host)
            if wait > 0:
                await asyncio.sleep(wait)
        except BaseException:
            sem.release()
            raise
        return sem


def _classify_exception(exc: Exception) -> tuple[Verdict, str]:
    if isinstance(exc, httpx.ConnectError):
        msg = str(exc).lower()
        if "dns lookup" in msg or "name or service not known" in msg or "nodename nor servname" in msg \
           or "temporary failure in name resolution" in msg or "getaddrinfo" in msg:
            return Verdict.DNS_FAIL, str(exc)
        return Verdict.UNREACHABLE, str(exc)
    if isinstance(exc, httpx.TimeoutException):
        return Verdict.UNREACHABLE, f"timeout: {exc}"
    if isinstance(exc, httpx.TooManyRedirects):
        return Verdict.UNREACHABLE, "redirect loop"
    if isinstance(exc, httpx.HTTPError):
        return Verdict.UNREACHABLE, str(exc)
    return Verdict.UNREACHABLE, f"{type(exc).__name__}: {exc}"


def _verdict_for_status(status: int) -> Verdict | None:
    if status in (401, 403, 429):
        return Verdict.REFUSED
    if status in (404, 410):
        return Verdict.NOT_FOUND
    if status >= 500:
        return Verdict.SERVER_ERROR
    if status >= 400:
        return Verdict.REFUSED
    return None


async def fetch_one(
    client: httpx.AsyncClient,
    url: str,
    *,
    policy: FetchPolicy | None = None,
    limiter: _HostLimiter | None = None,
    title_hint: str = "",
    robots: RobotsCache | None = None,
    renderer: PublicPageRenderer | None = None,
) -> FetchResult:
    pol = policy or FetchPolicy()
    started = time.monotonic()

    def done(**kw) -> FetchResult:
        return FetchResult(url=url, elapsed_ms=int((time.monotonic() - started) * 1000), **kw)

    if not url.lower().startswith(("http://", "https://")):
        return done(verdict=Verdict.SKIPPED, error="not an http(s) url")
    host = httpx.URL(url).host or ""
    if renderer is None and pol.skip_spa_hosts and host in SPA_HOSTS:
        return done(verdict=Verdict.SKIPPED, error=f"{host} renders client-side")

    # Ask before knocking. This runs before the host limiter is acquired so a
    # published Crawl-delay applies to the very first request it governs, not
    # from the second one onwards.
    if robots is not None and pol.respect_robots:
        allowed, delay = await robots.allows(client, url)
        if limiter is not None:
            limiter.note_crawl_delay(host, delay)
        if not allowed:
            return done(verdict=Verdict.ROBOTS_DENIED,
                        error=f"{host}/robots.txt disallows this path")

    async def read_page():
        sem = await limiter.acquire(host) if limiter else None
        try:
            async with stream_page(client, "GET", url, headers={"User-Agent": pol.user_agent}) as resp:
                details = {"http_status": resp.status_code, "final_url": str(resp.url)}
                if requires_verification(resp):
                    return done(verdict=Verdict.VERIFICATION_REQUIRED, **details, error="Website verification required")
                bad = _verdict_for_status(resp.status_code)
                if bad is not None:
                    return done(verdict=bad, **details, error=f"HTTP {resp.status_code}")

                ctype = media_type(resp)
                plain_text = ctype in PLAIN_TEXT_TYPES
                if ctype and not plain_text and ctype != "application/json" and "html" not in ctype and "xml" not in ctype:
                    return done(verdict=Verdict.NOT_HTML, **details, error=resp.headers["content-type"])
                return await read_text(resp, pol.max_bytes), resp, ctype, plain_text
        except Exception as exc:  # noqa: BLE001 - mapped to a verdict below
            v, msg = _classify_exception(exc)
            return done(verdict=v, error=msg)
        finally:
            if sem is not None:
                sem.release()

    response = await read_page()
    if isinstance(response, FetchResult):
        return response
    text, resp, ctype, plain_text = response
    details = {"http_status": resp.status_code, "final_url": str(resp.url)}
    if text is None:
        return done(verdict=Verdict.TOO_LARGE, **details, error=f"Body exceeds {pol.max_bytes} bytes")
    if is_application_configuration(text):
        return done(verdict=Verdict.EMPTY, **details, error=CONFIGURATION_ERROR)
    if ctype == "application/json":
        return done(verdict=Verdict.NOT_HTML, **details, error=ctype)
    if plain_text:
        body = text.strip()
        return done(verdict=Verdict.OK if body else Verdict.EMPTY, **details,
                    title=title_hint, extractor="plain-text", body=body)

    def classify(html):
        try:
            ex = extract(html, url=str(resp.url), title_hint=title_hint)
        except Exception as exc:  # noqa: BLE001 - a bad page must not end the crawl
            # The request succeeded; our parser did not. That is the same
            # situation as an unextractable page, and a real browser has a real
            # chance of doing better -- so it defers rather than dying.
            return done(verdict=Verdict.EMPTY, http_status=resp.status_code,
                        final_url=str(resp.url),
                        error=f"extraction failed: {type(exc).__name__}: {exc}")
        if ex.extractor in {"none", "metadata"} or (not ex.ok and len(html) >= SMALL_DOC_BYTES):
            description = meta_description(html)[:1000].strip()
            if (len(description) >= 60 and not has_access_gate(html, ex.text)
                    and not has_access_gate(html, description) and not is_application_configuration(description)):
                return done(verdict=Verdict.OK, **details, title=ex.title,
                            extractor=DESCRIPTION_EXTRACTOR, body=description)
        if looks_like_wall(html, ex.text):
            return done(verdict=Verdict.WALL, http_status=resp.status_code,
                        final_url=str(resp.url), title=ex.title,
                        extractor=ex.extractor, body=ex.text)
        if ex.extractor == "metadata":
            return done(verdict=Verdict.EMPTY, http_status=resp.status_code,
                        final_url=str(resp.url), title=ex.title, extractor=ex.extractor)
        if not ex.ok:
            # A short body from a short document is the whole document.
            if ex.text and len(html) < SMALL_DOC_BYTES:
                return done(verdict=Verdict.OK, http_status=resp.status_code,
                            final_url=str(resp.url), title=ex.title,
                            extractor=ex.extractor, body=ex.text)
            return done(verdict=Verdict.EMPTY, http_status=resp.status_code,
                        final_url=str(resp.url), title=ex.title,
                        extractor=ex.extractor, body=ex.text)
        return done(verdict=Verdict.OK, http_status=resp.status_code,
                    final_url=str(resp.url), body=ex.text, title=ex.title,
                    extractor=ex.extractor)
    result = classify(text)
    if renderer is None or "<script" not in text.lower() or has_access_gate(text, result.body):
        return result
    placeholder = result.body.strip(" .…\n\t").lower() in {"loading", "loading page", "加载中", "正在加载"}
    if result.verdict not in {Verdict.EMPTY, Verdict.WALL} and not placeholder:
        return result
    if robots is not None and not (await robots.allows(client, str(resp.url)))[0]:
        return done(verdict=Verdict.ROBOTS_DENIED, **details, error="robots.txt disallows this path")
    try:
        rendered = await renderer.read(client, str(resp.url), text, resp.headers, policy=pol,
                                       limiter=limiter or _HostLimiter(pol), robots=robots)
    except Exception as exc:
        return done(verdict=Verdict.EMPTY, **details, error=RENDERER_UNAVAILABLE
                    if str(exc) == RENDERER_UNAVAILABLE else "Rendered page contained no readable text")
    if rendered:
        result = classify(rendered)
        if result.verdict is Verdict.OK:
            result.extractor = "rendered-" + result.extractor
            return result
        if has_access_gate(rendered, result.body):
            return done(verdict=Verdict.VERIFICATION_REQUIRED, **details, error="Website verification required")
    return done(verdict=Verdict.EMPTY, **details, error="Rendered page contained no readable text")


@dataclass(slots=True)
class BatchResult:
    results: list[FetchResult] = field(default_factory=list)

    @property
    def ok(self) -> list[FetchResult]:
        return [r for r in self.results if r.verdict is Verdict.OK]

    @property
    def deferred(self) -> list[FetchResult]:
        return [r for r in self.results if r.should_defer_to_browser]

    def by_verdict(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.verdict.value] = out.get(r.verdict.value, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))


async def fetch_many(
    urls: Sequence[str] | Iterable[str],
    *,
    policy: FetchPolicy | None = None,
    client: httpx.AsyncClient | None = None,
    on_result=None,
    renderer: PublicPageRenderer | None = None,
) -> BatchResult:
    """Fetch a batch under the global and per-host limits.

    Results come back in input order regardless of completion order, so a caller
    can zip them against bookmark ids without bookkeeping.
    """
    pol = policy or FetchPolicy()
    urls = list(urls)
    limiter = _HostLimiter(pol)
    robots = RobotsCache(
        DEFAULT_ROBOTS_TOKEN,
        on_error=pol.robots_on_error,
        fetch_user_agent=pol.user_agent,
    ) if pol.respect_robots else None
    gate = asyncio.Semaphore(pol.concurrency)
    owned = client is None
    cl = client or httpx.AsyncClient(
        timeout=pol.timeout_s,
        max_redirects=pol.max_redirects,
        follow_redirects=True,
        limits=httpx.Limits(max_connections=pol.concurrency,
                            max_keepalive_connections=pol.concurrency),
        transport=PublicFetchTransport(excluded_domains=pol.excluded_domains,
                                       max_connections=pol.concurrency, fake_ip_dns=pol.fake_ip_dns),
        trust_env=False,
    )

    async def one(u: str) -> FetchResult:
        async with gate:
            try:
                r = await fetch_one(cl, u, policy=pol, limiter=limiter, robots=robots, renderer=renderer)
            except Exception as exc:  # noqa: BLE001 - one bad url, not the batch
                # ``gather`` without ``return_exceptions`` would drop every
                # result in the batch, including the ones already fetched, and
                # would break the input-order contract callers zip against.
                # A URL that finds a new way to fail becomes a verdict here.
                r = FetchResult(url=u, verdict=Verdict.UNREACHABLE,
                                error=f"{type(exc).__name__}: {exc}")
            if on_result is not None:
                on_result(r)
            return r

    tasks = [asyncio.create_task(one(u)) for u in urls]
    try:
        results = await asyncio.gather(*tasks)
    finally:
        # A persistence callback can fail while sibling requests are in
        # flight. Drain them before the caller closes its database/client.
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if owned:
            await cl.aclose()
    return BatchResult(list(results))
