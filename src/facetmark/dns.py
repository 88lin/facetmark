"""DNS-over-HTTPS JSON replies shared by link health and page fetching."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import httpx


@dataclass(slots=True)
class DohAnswer:
    endpoint: str
    rcode: int | None = None
    addresses: tuple[str, ...] = ()
    error: str = ""

    @property
    def resolved(self) -> bool:
        return bool(self.addresses)

    @property
    def nxdomain(self) -> bool:
        return self.rcode == 3

    @property
    def usable(self) -> bool:
        return not self.error and self.rcode is not None

    def as_dict(self) -> dict:
        return {"endpoint": self.endpoint, "rcode": self.rcode,
                "addresses": list(self.addresses), "error": self.error}


async def doh_query(client: httpx.AsyncClient, host: str, endpoint: str, *,
                    timeout: float = 8.0, record_type: Literal["A", "AAAA"] = "A") -> DohAnswer:
    try:
        url = httpx.URL(endpoint).copy_merge_params({"name": host, "type": record_type})
        response = await client.get(url, headers={"accept": "application/dns-json"}, timeout=timeout)
        if response.status_code != 200:
            return DohAnswer(endpoint, error=f"HTTP {response.status_code}")
        data = response.json()
        rcode = data["Status"]
        answers = data.get("Answer")
        if answers is None:
            answers = []
        if type(rcode) is not int or not isinstance(answers, list):
            return DohAnswer(endpoint, error="Invalid DNS response")
        code = 1 if record_type == "A" else 28
        addresses = tuple(answer["data"] for answer in answers
                          if answer.get("type") == code and answer.get("data")) if rcode == 0 else ()
        if not all(isinstance(address, str) for address in addresses):
            return DohAnswer(endpoint, error="Invalid DNS address")
        return DohAnswer(endpoint, rcode=rcode, addresses=addresses)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return DohAnswer(endpoint, error=f"{type(exc).__name__}: {exc}"[:160])
