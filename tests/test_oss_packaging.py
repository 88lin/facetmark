"""License, extension package and release/Pages truth checks (pure stdlib)."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXTENSION_FONTS = {
    "plus-jakarta-sans-latin.woff2",
    "plus-jakarta-sans-latin-ext.woff2",
    "geist-mono-latin.woff2",
    "geist-mono-latin-ext.woff2",
}
SPLASH_FONTS = {
    "plus-jakarta-sans-latin.woff2",
    "plus-jakarta-sans-latin-ext.woff2",
}


def _safe_license_name(name: str) -> str:
    return name.replace("@", "at-").replace("/", "_") + ".txt"


def _load_stage_pages():
    spec = importlib.util.spec_from_file_location("stage_pages", ROOT / "scripts/stage_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_declared_js_dependencies_have_matching_versioned_license_records():
    pkg = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    deps = pkg["dependencies"]
    manifest_path = ROOT / "frontend/public/licenses/npm/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert set(manifest) == set(deps)
    for name, version in deps.items():
        entry = manifest[name]
        assert entry["file"].endswith(_safe_license_name(name))
        assert entry["version"] == version
        body = (ROOT / "frontend/public/licenses" / entry["file"].split("licenses/", 1)[1]).read_text(encoding="utf-8")
        assert len(body) > 120
        assert "Commons Clause" not in body


def test_notices_are_in_sync_and_free_of_commons_clause():
    root_notice = (ROOT / "THIRD_PARTY_NOTICES.md").read_bytes()
    public_notice = (ROOT / "frontend/public/third-party-notices.txt").read_bytes()
    assert root_notice == public_notice
    text = root_notice.decode("utf-8")
    assert "Commons Clause" not in text
    assert "rareui" not in text.lower()


def test_reader_chrome_is_first_party_without_rare_ui_adaptation():
    for rel in (
        "frontend/src/components/ui/scroll-progress.tsx",
        "frontend/src/components/ui/reader-outline.tsx",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "Commons Clause" not in text
        assert "Rare UI" not in text and "rareui.com" not in text
        assert "Swami Malode" not in text
    settings = (ROOT / "frontend/src/SettingsWorkspace.tsx").read_text(encoding="utf-8")
    assert "rareui.com" not in settings
    css = (ROOT / "frontend/src/styles.css").read_text(encoding="utf-8")
    assert ".credits" not in css


def test_bundled_web_fonts_all_have_ofl_license_text():
    css = (ROOT / "frontend/src/styles.css").read_text(encoding="utf-8")
    font_urls = set(re.findall(r'url\("\./assets/fonts/([^"]+\.woff2)"\)', css))
    assert "plus-jakarta-sans-latin.woff2" in font_urls
    expected = {
        "PlusJakartaSans-OFL.txt": "Open Font License",
        "NotoSansSC-OFL.txt": "Open Font License",
        "GeistMono-OFL.txt": "Open Font License",
        "SmileySans-OFL.txt": "Open Font License",
    }
    for name, marker in expected.items():
        p = ROOT / "frontend/public/licenses" / name
        assert p.is_file(), name
        assert marker in p.read_text(encoding="utf-8"), name


def test_extension_manifest_drops_unused_bookmarks_permission():
    manifest = json.loads((ROOT / "extension/src/manifest.json").read_text(encoding="utf-8"))
    assert "bookmarks" not in manifest["permissions"]


def test_font_whitelists_match_stylesheets_and_source_files():
    ext_css = (ROOT / "extension/src/popup.css").read_text(encoding="utf-8")
    ext_urls = set(re.findall(r'url\("fonts/([^"]+\.woff2)"\)', ext_css))
    assert ext_urls == EXTENSION_FONTS
    assert "noto-sans-sc" not in ext_css

    splash_css = (ROOT / "desktop/splash/native-ui.css").read_text(encoding="utf-8")
    splash_urls = set(re.findall(r'url\("fonts/([^"]+\.woff2)"\)', splash_css))
    assert splash_urls == SPLASH_FONTS
    assert "noto-sans-sc" not in splash_css and "inter-latin" not in splash_css

    build_mjs = (ROOT / "extension/build.mjs").read_text(encoding="utf-8")
    for name in EXTENSION_FONTS:
        assert name in build_mjs
        assert (ROOT / "frontend/src/assets/fonts" / name).is_file()
    for name in ("PlusJakartaSans-OFL.txt", "GeistMono-OFL.txt"):
        assert name in build_mjs
        assert (ROOT / "frontend/public/licenses" / name).is_file()
    assert "MAX_DIST_BYTES" in build_mjs

    stage_py = (ROOT / "scripts/stage_native_ui.py").read_text(encoding="utf-8")
    for name in SPLASH_FONTS:
        assert name in stage_py
        assert (ROOT / "frontend/src/assets/fonts" / name).is_file()
    assert "noto-sans-sc" not in stage_py and "inter-latin" not in stage_py
    assert "PlusJakartaSans-OFL.txt" in stage_py


def test_release_and_pages_workflows_have_provenance_and_whitelist_gates():
    release_yml = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    ci_yml = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "name: Product quality gate" in ci_yml
    assert 'map(select(.name == "Product quality gate"))' in release_yml
    assert "workflow_dispatch" not in release_yml
    pages_yml = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
    assert "scripts/stage_pages.py" in pages_yml
    assert "path: docs/landing\n" not in pages_yml
    assert not (ROOT / "scripts/publish_pages.py").exists()


def test_pages_staging_excludes_generators_and_resolves_local_links(tmp_path):
    mod = _load_stage_pages()
    out = tmp_path / "site"
    files = mod.stage(ROOT / "docs/landing", out)
    assert "index.html" in files and "index.zh.html" in files
    assert "style.css" in files and "site.js" in files
    assert not any(name.endswith(".py") or name.endswith(".md") for name in files)
    assert not (out / "tools").exists()
    assert "build.py" not in files
    assert (out / "assets/fonts/OFL-PlusJakartaSans.txt").is_file()



def test_pages_rejects_links_that_escape_the_project_prefix(tmp_path):
    import pytest

    src = tmp_path / "source"
    src.mkdir()
    (src / "index.html").write_text('<a href="/guide.html">Guide</a>', encoding="utf-8")
    (src / "guide.html").touch()
    with pytest.raises(SystemExit, match="guide.html"):
        _load_stage_pages().stage(src, tmp_path / "site")
