"""Bounded reads for public web responses."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

PLAIN_TEXT_TYPES = {"text/plain", "text/markdown"}


def media_type(response: httpx.Response) -> str:
    return response.headers.get("content-type", "").partition(";")[0].strip().lower()


def requires_verification(response: httpx.Response) -> bool:
    return (response.headers.get("x-amzn-waf-action", "").lower() in {"challenge", "captcha"}
            or response.headers.get("cf-mitigated", "").lower() == "challenge")


@asynccontextmanager
async def stream_page(client: httpx.AsyncClient, method: str, url: str, **kwargs) -> AsyncIterator[httpx.Response]:
    request = client.build_request(method, url, **kwargs)
    for _ in range(client.max_redirects + 1):
        response = await client.send(request, stream=True, follow_redirects=False)
        try:
            if response.next_request is None:
                yield response
                return
            request = response.next_request
        finally:
            await response.aclose()
    raise httpx.TooManyRedirects("Exceeded maximum allowed redirects.", request=request)


async def read_text(response: httpx.Response, limit: int) -> str | None:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > limit:
            return None
        body.extend(chunk)
    return body.decode(response.encoding or "utf-8", errors="replace")
