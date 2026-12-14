<p align="center">
  <img src="docs/facetmark-cover.svg" width="100%" alt="facetmark — Local-first memory bookmark retrieval and MCP Agent knowledge base">
</p>

<h1 align="center">Facetmark</h1>

<p align="center">
  <strong>Remember what a page was about, not its title? Find it anyway — a local-first memory bookmark engine &amp; MCP Agent hub.</strong>
</p>

<p align="center">
  <b>English</b> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://88lin.github.io/facetmark/">🌐 Documentation Site</a> ·
  <a href="https://github.com/88lin/facetmark/releases">📦 Releases</a>
</p>

<p align="center">
  <a href="https://github.com/88lin/facetmark/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI-passing-2563EB?style=for-the-badge&logo=githubactions&logoColor=white&labelColor=1D4ED8" alt="CI"></a>
  <a href="https://pypi.org/project/facetmark/"><img src="https://img.shields.io/pypi/v/facetmark?style=for-the-badge&color=5B3FD1&labelColor=462CB8" alt="PyPI"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-0284C7?style=for-the-badge&logo=python&logoColor=white&labelColor=0369A1" alt="Python"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0D9488?style=for-the-badge&logo=opensourceinitiative&logoColor=white&labelColor=0F766E" alt="License"></a>
</p>

> [!NOTE]
> **100% local-first, read-only toward your browser, and never silently deletes bookmarks.** Your entire library lives in one portable SQLite file; keyword search and session organization work without any API key.

---

## ✨ Highlights

| Subsystem | Capabilities |
| :--- | :--- |
| **🧠 Four-Facet Memory Retrieval** | Dual FTS5 (word segmentation + overlapping trigrams) + **Contextual v2 embeddings** (folder, domain, content type & utility preamble) + saving-session clustering + 5-type relation graph expansion + cold-link decay. |
| **🤖 13-Tool MCP Agent Hub** | Speaks MCP over `stdio` and authenticated local HTTP for Claude Desktop, Cursor, and Codex — supporting memory search, cited synthesis, and **safe batch folder/tag curation** with zero silent deletion. |
| **🖥️ Unified Porcelain & Obsidian UX** | Tauri 2 Windows app + React 19 workbench + Manifest V3 browser extension + CLI; Porcelain Light & Obsidian Glass Dark themes, **Command Palette (`Ctrl+Shift+P`)**, **collapsible sidebar (`Ctrl+B`)**, seamless **`J/K` continuous preview**, and an **interactive SVG Memory Relation Graph**. |
| **🌐 Resilient Dual-Channel Fetch & AI** | Direct fetch + browser-extension queue for login walls/SPAs; full dual-stack Fake-IP proxy support (Clash/Mihomo/FlClash IPv4 + IPv6) with DoH fallback; QuickSuite noise filtering; OpenAI-compatible APIs or keyless local **Codex / Claude Code / OpenCode** CLI agents. |

---

## 🏗️ Architecture

```mermaid
flowchart LR
    A["🌐 Browser Import / URLs / Site Crawl / Extension"] --> B["📚 SQLite Library"]
    B --> C["📄 Dual-Channel Fetch → Body Extraction"]
    C --> D["🧠 AI Enrichment: Title · Summary · Key Points · Entities"]
    D --> E["🔢 Contextual v2 Vectors (sqlite-vec)"]
    B --> F["🗂️ Saving Sessions & 5-Type Relation Graph"]
    E --> G["🔍 Hybrid Retrieval + Graph Expansion + Rerank"]
    F --> G
    G --> H["🖥️ Desktop & Web Workbench"]
    G --> I["🤖 13-Tool MCP Server (Agents)"]
```

---

## 📦 Quick Start

### 1. Windows Desktop App (Recommended)
Download the latest `facetmark-*-windows-x64-setup.exe` from [GitHub Releases](https://github.com/88lin/facetmark/releases). No Python, Node, or Rust required; dynamic page reading falls back to system Edge/Chrome (~124 MB leaner installer).

### 2. Python / CLI / Local Web Workbench
```bash
pip install facetmark             # or: uv pip install facetmark
facetmark demo                    # Offline synthetic library demo — no network or key needed

facetmark import bookmarks.html   # Chrome / Edge / Firefox / Safari export (read-only)
facetmark index                   # Fetch → AI summarize → Contextual embed → Sessions & Graph
facetmark serve                   # Launch local workbench at http://127.0.0.1:8787/app
```

### 3. Docker Compose
```bash
docker compose up -d              # Hardened non-root container bound to 127.0.0.1:8787 (/data volume)
```

### 4. Browser Extension (Manifest V3)
Download `facetmark-extension-*.zip` from [GitHub Releases](https://github.com/88lin/facetmark/releases): `Ctrl+Shift+K` two-stage popup search with `↑/↓` keyboard navigation, `fm` omnibox search, one-click save, and background queue capture.

---

## 🤖 MCP Server (13 Tools + 3 Resources)

Enable the local HTTP MCP bridge in **Settings → MCP** or configure `stdio` in Claude Desktop / Cursor:

```json
{
  "mcpServers": {
    "facetmark": {
      "command": "facetmark",
      "args": ["mcp"]
    }
  }
}
```

| Category | MCP Tools | What They Do |
| :--- | :--- | :--- |
| **Memory Search & QA** | `search_bookmarks`, `get_bookmark`, `synthesize`, `suggest_from_context`, `check_link_health`, `save_bookmark` | Memory-shaped & structured queries, cited answers, zero-LLM context suggestions, link health checks, saving URLs. |
| **Sessions & Graph** | `list_sessions`, `get_session`, `find_related` | Browse saving episodes and traverse `session`, `semantic`, `supersession`, `same_domain`, and `anchor_sibling` edges. |
| **Agent Batch Curation** | `list_taxonomy`, `update_bookmark`, `organize_bookmarks`, `manage_taxonomy` | Inspect folders/tags, batch move folders, add/remove tags, and rename/merge taxonomy — **never deletes bookmarks**. |

---

## ⌨️ Keyboard Flow & Query Language

- **Shortcuts**: `Ctrl+K` search · `Ctrl+Shift+P` Command Palette · `Ctrl+B` collapse/expand sidebar · `J / K` step continuously through bookmark previews · `Esc` close overlays.
- **Query Syntax**: Combine natural memory cues with `domain:github.com`, `folder:databases`, `tag:ai`, `after:30d`, `added:2026-01..2026-06`, `-pinterest`, `"exact phrase"`, and `sort:date`.

---

## 📊 Measured Retrieval (W1–W4)

Facetmark ships a reproducible ablation harness (`facetmark eval`) where defaults are governed by pre-registered experiments — and negative results are published openly:
- Single content embeddings (0.643 Recall@5) outperformed equal-weight 4-facet RRF (−5.4pp) on 479 real queries;
- One-hop graph expansion (+2.09pp, 10–0) and reranking (Recall@1 +4.80pp) earned their default-on slots;
- Full protocols and tables: [Measured Results](https://88lin.github.io/facetmark/measured.html) and [ROADMAP.md](ROADMAP.md).

---

## 📚 Documentation

- [Documentation Website](https://88lin.github.io/facetmark/) · [Design System (DESIGN.md)](DESIGN.md) · [Changelog](CHANGELOG.md)
- [Model Access](docs/model-access.md) · [Local Coding Agents](docs/local-agents.md) · [Karakeep Bridge](docs/karakeep.md)

---

## 📄 License & Star History

MIT License — see [LICENSE](LICENSE).

<p align="center">
  <a href="https://star-history.com/#88lin/facetmark&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
    </picture>
  </a>
</p>
