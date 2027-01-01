#!/usr/bin/env python3
"""Stage only public site files for GitHub Pages and verify local links resolve.

Never uploads generator sources (`build.py`, `content_*.py`), `tools/` or `.md`
review notes to the public Pages artifact.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LANDING = ROOT / "docs/landing"
ASSET_SUFFIXES = {".woff2", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico", ".txt"}
REF_RE = re.compile(r"""(?:href|src)=["']([^"']+)["']""")
CSS_URL_RE = re.compile(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)""")


def _is_external(ref: str) -> bool:
    return (
        not ref
        or ref.startswith(("#", "http://", "https://", "mailto:", "tel:", "data:", "javascript:"))
    )


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def stage(source: Path = LANDING, dest: Path | None = None) -> list[str]:
    if dest is None:
        raise ValueError("dest directory is required")
    src = source.resolve()
    out = dest.resolve()
    if out == src or src in out.parents or out in src.parents:
        raise ValueError("dest must be an independent directory outside docs/landing")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    for pattern in ("*.html", "*.css"):
        for p in sorted(src.glob(pattern)):
            if p.is_file():
                _copy(p, out / p.name)
    for name in ("site.js", "robots.txt", "favicon.svg", "favicon.ico"):
        p = src / name
        if p.is_file():
            _copy(p, out / name)

    assets = src / "assets"
    if assets.is_dir():
        for p in sorted(assets.rglob("*")):
            if p.is_file() and p.suffix.lower() in ASSET_SUFFIXES:
                _copy(p, out / "assets" / p.relative_to(assets))

    refs: list[str] = []
    for html_file in sorted(out.rglob("*.html")):
        text = html_file.read_text(encoding="utf-8")
        for ref in REF_RE.findall(text):
            if not _is_external(ref):
                refs.append(ref)
    for css_file in sorted(out.rglob("*.css")):
        text = css_file.read_text(encoding="utf-8")
        for ref in CSS_URL_RE.findall(text):
            if not _is_external(ref):
                refs.append(ref)

    missing = []
    for ref in refs:
        clean = unquote(ref.split("#", 1)[0].split("?", 1)[0])
        if not clean:
            continue
        target = (out / clean).resolve()
        if clean.startswith("/") or out not in target.parents or not target.is_file():
            missing.append(ref)
    if missing:
        raise SystemExit(f"staged site has unresolved local references: {sorted(set(missing))[:20]}")

    return sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python scripts/stage_pages.py <output-dir>")
    files = stage(LANDING, Path(sys.argv[1]))
    print(f"staged {len(files)} public site files -> {sys.argv[1]}")
