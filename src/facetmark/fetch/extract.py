"""Three-tier body extraction.

Tier 1  trafilatura      Best boilerplate removal; wrong or empty on some
                         layouts, and returns nothing at all for pages whose
                         content is one short block.
Tier 2  readability-lxml The Arc90 heuristic. Coarser than trafilatura -- keeps
                         more navigation -- but succeeds on plain or unusual
                         markup where trafilatura declines to guess.
Tier 3  title + meta     Not really extraction. It exists because *something*
                         must reach the index: a bookmark with no body still has
                         to be findable by its title, and returning empty here
                         would silently drop it out of the content facet.

Each tier records which one produced the text, so the evaluation harness can
tell "the retriever failed" apart from "there was nothing to retrieve".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Below this many characters, a tier is treated as having failed and the next
#: one is tried. Cookie banners and "enable JavaScript" pages land here.
MIN_USEFUL_CHARS = 200
CONFIGURATION_ERROR = "Page returned application configuration"
DESCRIPTION_EXTRACTOR = "page-description"

_WS = re.compile(r"[ \t\u00a0]+")
_BLANKS = re.compile(r"\n{3,}")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_DESC_RE = re.compile(
    r"""<meta\s[^>]*?(?:name|property)\s*=\s*["'](?:description|og:description)["'][^>]*?"""
    r"""content\s*=\s*(["'])(.*?)\1""",
    re.I | re.S,
)
_META_DESC_REV_RE = re.compile(
    r"""<meta\s[^>]*?content\s*=\s*(["'])(.*?)\1[^>]*?"""
    r"""(?:name|property)\s*=\s*["'](?:description|og:description)["']""",
    re.I | re.S,
)
_TAG = re.compile(r"<[^>]+>")
_NOSCRIPT = re.compile(r"<noscript\b[^>]*>(.*?)</noscript\s*>", re.I | re.S)
_CHALLENGE_CONTROL = re.compile(r"""\bid\s*=\s*["'](?:challenge-form|cf-challenge-running)["']""", re.I)

#: Phrases that mean "this is not the page, this is a wall". A 200 response
#: containing one of these is not a successful fetch.
ACCESS_GATES: tuple[str, ...] = (
    "verify you are human",
    "checking your browser",
    "just a moment",
    "cf-browser-verification",
    "access denied",
    "attention required",
    "unusual traffic",
    "人机验证",
    "验证码",
    "滑动验证",
    "login to continue",
    "请登录",
    "登录后查看",
    "sign in to continue",
)
WALL_MARKERS = ("enable javascript", "请开启 javascript", "javascript is required", *ACCESS_GATES)


@dataclass(slots=True)
class Extraction:
    text: str
    title: str
    #: ``trafilatura`` | ``readability`` | ``metadata`` | ``none``
    extractor: str
    looks_like_wall: bool = False
    #: Tiers that raised, as ``"tier: ExcName: msg"``. Empty when nothing crashed.
    failures: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return len(self.text) >= MIN_USEFUL_CHARS and not self.looks_like_wall

    @property
    def parse_failed(self) -> bool:
        """True when every tier that ran crashed and nothing was recovered.

        This is the case a caller must not read as "the page is empty". It
        means the instrument broke, not that there was nothing to measure.

        ``metadata`` counts as nothing recovered on purpose. That tier returns
        the ``<title>`` and meta description, which is not a body measurement:
        put nine characters of title next to a 900-character indexed copy and
        the similarity score is 0.0, indistinguishable from a page that was
        gutted. A crash laundered through the metadata tier is still a crash.
        """
        return bool(self.failures) and self.extractor in ("none", "metadata")


def _clean(text: str) -> str:
    text = _WS.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [ln.strip() for ln in text.split("\n")]
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


def _unescape(s: str) -> str:
    import html

    return html.unescape(_TAG.sub(" ", s)).strip()


def html_title(html: str) -> str:
    m = _TITLE_RE.search(html)
    return _WS.sub(" ", _unescape(m.group(1))) if m else ""


def meta_description(html: str) -> str:
    m = _META_DESC_RE.search(html) or _META_DESC_REV_RE.search(html)
    return _unescape(m.group(2)) if m else ""


def is_application_configuration(text: str) -> bool:
    start = text.lstrip("\ufeff \r\n\t")[:2000]
    if not start.startswith("{"):
        return False
    if '"pageType"' in start and any(
        key in start for key in ('"embeddingType"', '"featureFlags"', '"initialState"')
    ):
        return True
    return ('"pageType"' in start and '"featureFlags"' in start
            and any(key in start for key in ('"sessionToken"', '"accessToken"', '"csrf"')))


def has_access_gate(html: str, body: str) -> bool:
    head = html[:20_000]
    title = html_title(head).partition("|")[0].lower().strip(" .…!:\t")
    return (title in ACCESS_GATES or bool(_CHALLENGE_CONTROL.search(head))
            or (len(body) < MIN_USEFUL_CHARS and any(marker in body.lower() for marker in ACCESS_GATES)))


def looks_like_wall(html: str, body: str) -> bool:
    """A 200 that is really a bot check, a login gate or a JS shell.

    Check page controls and the title first, then check short visible pages and
    noscript fallbacks. Documentation can legitimately discuss gate phrases.
    """
    head = html[:20_000]
    title = html_title(head).partition("|")[0].lower().strip(" .…!:\t")
    if title in WALL_MARKERS or _CHALLENGE_CONTROL.search(head):
        return True
    if len(body) < MIN_USEFUL_CHARS:
        fallback = " ".join(_unescape(value) for value in _NOSCRIPT.findall(head))
        if any(marker in f"{body}\n{fallback}".lower() for marker in WALL_MARKERS):
            return True
    # A large HTML document that yields almost no text is a client-rendered
    # shell. Small documents are just small.
    return len(html) > 30_000 and len(body) < 120


def _try_trafilatura(html: str, url: str | None) -> str:
    try:
        import trafilatura
    except ImportError:  # pragma: no cover - declared dependency
        return ""
    got = trafilatura.extract(
        html, url=url, include_comments=False, include_tables=True,
        favor_recall=True, no_fallback=False,
    )
    return _clean(got or "")


def _try_readability(html: str) -> str:
    try:
        from readability import Document
    except ImportError:
        return ""
    return _clean(_unescape(Document(html).summary(html_partial=True)))


def _guard(name: str, fn, failures: list[str]) -> str:
    """Run one extractor tier, converting a crash into a *named* empty result.

    The tiers parse arbitrary bytes off the open internet, so they crash: lxml
    rejects control characters, malformed markup blows the recursion limit,
    a hostile document exhausts memory. Swallowing that into a bare ``""`` is
    what makes it dangerous -- downstream, "the parser died" then looks exactly
    like "the page went blank", and the health checker turns the difference
    into a verdict. Record the failure instead so the caller can tell the two
    apart.
    """
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - any parser crash, named not hidden
        failures.append(f"{name}: {type(exc).__name__}: {str(exc)[:120]}")
        return ""


def extract(html: str, *, url: str | None = None, title_hint: str = "") -> Extraction:
    """Run the tiers in order, stopping at the first that yields usable text."""
    if not html or not html.strip():
        return Extraction("", title_hint, "none")

    title = html_title(html) or title_hint
    failures: list[str] = []

    body = _guard("trafilatura", lambda: _try_trafilatura(html, url), failures)
    if is_application_configuration(body):
        body = ""
    if len(body) >= MIN_USEFUL_CHARS:
        return Extraction(body, title, "trafilatura", looks_like_wall(html, body))

    alt = _guard("readability", lambda: _try_readability(html), failures)
    if is_application_configuration(alt):
        alt = ""
    if len(alt) >= MIN_USEFUL_CHARS:
        return Extraction(alt, title, "readability", looks_like_wall(html, alt),
                          tuple(failures))

    # Neither tier cleared the bar. Keep the longer of the two anyway if it beat
    # metadata, so a genuinely short page is not thrown away.
    best = max((body, alt), key=len)
    desc = meta_description(html)
    meta_text = _clean("\n".join(x for x in (title, desc) if x))
    if len(best) > len(meta_text):
        return Extraction(best, title, "trafilatura" if best is body else "readability",
                          looks_like_wall(html, best), tuple(failures))
    if meta_text:
        return Extraction(meta_text, title, "metadata", looks_like_wall(html, meta_text),
                          tuple(failures))
    return Extraction("", title, "none", looks_like_wall(html, ""), tuple(failures))
