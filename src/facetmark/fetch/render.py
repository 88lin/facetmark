"""Read public JavaScript pages in an ephemeral Chromium context."""
from __future__ import annotations

import asyncio
import contextlib
from contextlib import AsyncExitStack

import httpx
from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright

from ..normalize import host_excluded
from .response import requires_verification

RENDERER_UNAVAILABLE = "Background browser unavailable"
SANDBOX_UNAVAILABLE = "Background browser sandbox unavailable"


class RendererUnavailable(RuntimeError):
    """An isolated browser could not start on this host."""


class PublicPageRenderer:
    def __init__(self):
        self._resources = AsyncExitStack()
        self._launch_lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(2)
        self._driver = self._browser = None
        self._unavailable = ""

    async def aclose(self):
        await self._resources.aclose()

    async def _get_browser(self):
        async with self._launch_lock:
            if self._unavailable:
                raise RendererUnavailable(self._unavailable)
            if self._browser and self._browser.is_connected():
                return self._browser
            try:
                if self._driver is None:
                    self._driver = await self._resources.enter_async_context(async_playwright())
                # Prefer bundled Playwright Chromium when installed; only when its
                # executable is missing, fall back to system Edge/Chrome so lean
                # desktop builds can omit the 124 MB Chromium shell without losing
                # dynamic public-page reading or masking sandbox errors.
                launch_kwargs = {
                    "chromium_sandbox": True,
                    "proxy": {"server": "http://127.0.0.1:0", "bypass": "<-loopback>"},
                    "args": ["--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                             "--host-resolver-rules=MAP * ~NOTFOUND"],
                }
                try:
                    self._browser = await self._driver.chromium.launch(**launch_kwargs)
                except (BrowserError, OSError, NotImplementedError) as first_exc:
                    first_msg = str(first_exc).lower()
                    missing = isinstance(first_exc, FileNotFoundError) or any(
                        token in first_msg for token in (
                            "executable doesn't exist",
                            "not found",
                            "no such file",
                        )
                    )
                    if not missing or "sandbox" in first_msg:
                        raise
                    for channel in ("msedge", "chrome"):
                        try:
                            self._browser = await self._driver.chromium.launch(
                                **launch_kwargs, channel=channel,
                            )
                            break
                        except (BrowserError, OSError, NotImplementedError):
                            continue
                    if self._browser is None:
                        raise first_exc
            except (BrowserError, OSError, NotImplementedError) as exc:
                message = str(exc).lower()
                self._unavailable = (SANDBOX_UNAVAILABLE if "no usable sandbox" in message
                                     or "chromium sandboxing failed" in message else RENDERER_UNAVAILABLE)
                raise RendererUnavailable(self._unavailable) from exc
            self._resources.push_async_callback(self._browser.close)
            return self._browser

    async def read(self, client, url, html, headers, *, policy, limiter, robots):
        async with self._slots:
            browser = await self._get_browser()
            context = await browser.new_context(offline=True, service_workers="block",
                                                accept_downloads=False, user_agent=policy.user_agent)
            try:
                return await asyncio.wait_for(
                    self._read(context, client, url, html, headers, policy, limiter, robots),
                    timeout=max(2, policy.timeout_s),
                )
            finally:
                with contextlib.suppress(BrowserError):
                    await context.close()

    async def _read(self, context, client, url, html, headers, policy, limiter, robots):
        page = await context.new_page()
        target = httpx.URL(url).copy_with(fragment=None)
        main_sent = False
        requests_left, bytes_left = 48, 4 * policy.max_bytes
        active = set()

        async def fulfill(route):
            nonlocal main_sent, requests_left, bytes_left
            req = route.request
            dest = httpx.URL(req.url)
            if req.resource_type == "document":
                if main_sent or dest != target:
                    return await route.abort()
                main_sent = True
                return await route.fulfill(body=html, headers={
                    "content-type": "text/html; charset=utf-8",
                    **{k: v for k, v in headers.items() if k in ("content-security-policy", "referrer-policy")},
                })
            if (req.method != "GET" or req.resource_type not in {"script", "stylesheet", "xhr", "fetch"}
                    or req.frame != page.main_frame or dest.scheme not in ("http", "https")
                    or dest.userinfo or host_excluded(dest.host, policy.excluded_domains)
                    or requests_left <= 0 or bytes_left <= 0):
                return await route.abort()
            requests_left -= 1
            if robots is not None:
                allowed, delay = await robots.allows(client, req.url)
                limiter.note_crawl_delay(dest.host, delay)
                if not allowed:
                    return await route.abort()
            slot = await limiter.acquire(dest.host)
            try:
                request_headers = {"User-Agent": policy.user_agent, "Accept": req.headers.get("accept", "*/*")}
                if "origin" in req.headers:
                    request_headers["Origin"] = req.headers["origin"]
                async with client.stream("GET", dest, headers=request_headers, follow_redirects=False) as response:
                    if not response.is_success or requires_verification(response):
                        return await route.abort()
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                        bytes_left -= len(chunk)
                        if bytes_left < 0 or len(body) + len(chunk) > policy.max_bytes:
                            return await route.abort()
                        body.extend(chunk)
                    keep = {"content-type", "access-control-allow-origin", "cross-origin-resource-policy",
                            "x-content-type-options"}
                    await route.fulfill(status=response.status_code, body=bytes(body),
                                        headers={k: v for k, v in response.headers.items() if k in keep})
            finally:
                slot.release()

        async def handle(route):
            task = asyncio.current_task()
            active.add(task)
            try:
                await fulfill(route)
            except (BrowserError, httpx.HTTPError, ValueError):
                with contextlib.suppress(BrowserError):
                    await route.abort()
            finally:
                active.discard(task)

        await context.route("**/*", handle)
        await context.route_web_socket("**/*", lambda socket: socket.close())
        try:
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_function("""() => {
                const root = document.querySelector('main, article, [role=main]') || document.body;
                return (root?.innerText || '').trim().length >= 20;
            }""")
            if httpx.URL(page.url).copy_with(fragment=None) != target:
                return ""
            return await page.evaluate("""limit => {
                const root = document.querySelector('main, article, [role=main]') || document.body;
                const article = root.cloneNode(true);
                article.querySelectorAll('script, style, noscript, nav, footer, template, [hidden]')
                    .forEach(node => node.remove());
                const doc = document.implementation.createHTMLDocument(document.title);
                doc.body.append(article);
                if (doc.documentElement.outerHTML.length > limit)
                    doc.body.textContent = root.innerText.slice(0, limit / 4);
                return doc.documentElement.outerHTML;
            }""", policy.max_bytes)
        finally:
            with contextlib.suppress(BrowserError):
                await context.unroute("**/*", handle)
            for task in list(active):
                task.cancel()
            await asyncio.gather(*list(active), return_exceptions=True)
