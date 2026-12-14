"""Hard quality gates for the Facetmark v3 bilingual landing & documentation site.

Enforces durable quality invariants without locking layout, palette, or prose:
1. All 14 bilingual HTML pages exist and match a fresh `build.py` render.
2. Zero unresolved placeholders (`@@`), zero third-party font/CDN requests in CSS/JS.
3. Self-hosted display/latin fonts exist on disk and are referenced by `style.css`.
4. Every internal `.html` link resolves to an existing built page.
5. Both light and dark themes are defined and switchable.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "docs" / "landing"
PAGES = ("index", "quickstart", "webui", "config", "integrations", "guide", "measured")
PAGE_FILES = tuple(f"{p}{s}.html" for p in PAGES for s in ("", ".zh"))


def test_all_fourteen_bilingual_pages_exist_and_have_no_placeholders():
    for name in PAGE_FILES:
        path = LANDING / name
        assert path.exists(), f"Missing built landing page: {name}"
        text = path.read_text(encoding="utf-8")
        assert "@@" not in text, f"Unresolved placeholder in {name}"
        assert 'rel="stylesheet" href="style.css"' in text, f"{name} missing style.css"
        assert "data-theme-toggle" in text, f"{name} missing theme toggle"


def test_committed_html_matches_fresh_build(tmp_path):
    before = {name: (LANDING / name).read_text(encoding="utf-8") for name in PAGE_FILES}
    res = subprocess.run([sys.executable, str(LANDING / "build.py")], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    after = {name: (LANDING / name).read_text(encoding="utf-8") for name in PAGE_FILES}
    assert before == after, "Run `python docs/landing/build.py` and commit updated HTML"


def test_no_third_party_network_requests_in_css_or_js():
    for asset in ("style.css", "site.js"):
        text = (LANDING / asset).read_text(encoding="utf-8")
        assert "https://" not in text and "http://" not in text, f"{asset} must not fetch third-party URLs"


def test_self_hosted_fonts_exist_and_are_wired():
    css = (LANDING / "style.css").read_text(encoding="utf-8")
    for font in ("assets/fonts/smiley-sans.woff2", "assets/fonts/inter-latin.woff2"):
        assert (LANDING / font).exists(), f"Missing self-hosted font: {font}"
        assert font in css, f"style.css does not reference {font}"


@pytest.mark.parametrize("name", PAGE_FILES)
def test_every_internal_html_link_exists(name):
    text = (LANDING / name).read_text(encoding="utf-8")
    for href in re.findall(r'href="([^"]+)"', text):
        if href.startswith(("http://", "https://", "#", "mailto:")):
            continue
        target = href.split("#")[0]
        if target.endswith(".html"):
            assert (LANDING / target).exists(), f"{name} links to missing page {target}"


def test_dark_theme_tokens_are_defined():
    css = (LANDING / "style.css").read_text(encoding="utf-8")
    assert ':root[data-theme="dark"]' in css
    assert "prefers-reduced-motion" in css
