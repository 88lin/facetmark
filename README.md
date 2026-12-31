<p align="center">
  <img src="docs/facetmark-cover.svg" width="100%" alt="facetmark — Local-first memory bookmark retrieval and MCP Agent knowledge base">
</p>

<h1 align="center">🔖 Facetmark</h1>

<p align="center">
  <strong>Remember what a page was about, not its title? Find it anyway — a local-first memory bookmark engine &amp; MCP Agent hub.</strong>
</p>

<p align="center">
  <b>English</b> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://88lin.github.io/facetmark/">🌐 Docs &amp; Website</a> ·
  <a href="https://github.com/88lin/facetmark/releases">📦 Releases</a> ·
  <a href="#-quick-start">🚀 Quick Start</a> ·
  <a href="#-mcp-agent-hub-13-tools--3-resources">🤖 MCP</a> ·
  <a href="#-measured-retrieval-w1w4">📊 Benchmarks</a>
</p>

<p align="center">
  <a href="https://github.com/88lin/facetmark/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI-passing-2563EB?style=for-the-badge&logo=githubactions&logoColor=white&labelColor=1D4ED8" alt="CI"></a>
  <a href="https://github.com/88lin/facetmark/releases/latest"><img src="https://img.shields.io/github/v/release/88lin/facetmark?style=for-the-badge&color=5B3FD1&labelColor=462CB8" alt="GitHub Release"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-0284C7?style=for-the-badge&logo=python&logoColor=white&labelColor=0369A1" alt="Python"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0D9488?style=for-the-badge&logo=opensourceinitiative&logoColor=white&labelColor=0F766E" alt="License"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/Tests-1700%2B-0284C7?style=for-the-badge&logoColor=white&labelColor=0369A1" alt="Tests"></a>
</p>

> [!NOTE]
> **100% local-first, read-only toward your browser, and never silently deletes bookmarks.** Everything lives in a single portable SQLite file; import, keyword search, taxonomy editing, and session clustering work with zero API keys.

![Facetmark workbench preview (synthetic demo library)](docs/landing/assets/workbench-en-light.png)

---

## ✨ Why Facetmark?

Browser bookmark search only matches **titles**. Eight months ago you saved a post about Postgres index types while debugging an outage—you remember what it explained and roughly when you saved it, just not the title.

Facetmark turns tens of thousands of bookmarks into a **local four-facet memory engine + relation graph + MCP Agent hub**:

| Subsystem | Capabilities |
| :--- | :--- |
| **🧠 Four-Facet Memory Retrieval** | Dual FTS5 (word segmentation + overlapping trigrams) + **Contextual v2 embeddings** (folder, domain, content type & utility preamble) + saving-session clustering + 5-type relation graph expansion + cold-link decay (never deletes rows). |
| **🤖 13-Tool MCP Agent Hub** | Speaks MCP over `stdio` and authenticated local HTTP for Claude Desktop, Cursor, and Codex — supporting memory search, cited synthesis, and **safe batch folder/tag curation** with zero silent deletion. |
| **🖥️ Unified Porcelain & Obsidian UX** | Tauri 2 Windows app + React 19 workbench + Manifest V3 browser extension + CLI; Porcelain Light & Obsidian Glass Dark themes, **Command Palette (`Ctrl+Shift+P`)**, **collapsible sidebar (`Ctrl+B`)**, seamless **`J / K` continuous preview**, an **interactive SVG Memory Relation Graph**, and local reading notes. |
| **🌐 Resilient Dual-Channel Fetch & AI** | Direct service fetch + browser-extension queue for login walls/SPAs; full **dual-stack Fake-IP proxy support (Clash/Mihomo/FlClash IPv4 + IPv6)** with DoH fallback; QuickSuite config noise filtering; OpenAI-compatible endpoints, optional local `sentence-transformers`, or keyless local **Codex / Claude Code / OpenCode** CLI agents with reasoning effort controls. |

---

## ⚙️ Architecture

```mermaid
flowchart LR
    A1["🌐 Browser Import (Read-only)"] --> B["📚 SQLite Library"]
    A2["🔗 Batch URLs / Site Crawl / Karakeep"] --> B
    A3["🧩 Chromium Extension One-Click Save"] --> B
    B --> C["📄 Dual-Channel Fetch → Body Extraction"]
    C --> D["🧠 AI Enrichment: Title · Summary · Key Points · Entities"]
    D --> E["🔢 Contextual v2 Vectors (sqlite-vec)"]
    B --> F["🗂️ Saving Sessions & 5-Type Relation Graph"]
    E --> G["🔍 Hybrid Retrieval + Graph Expansion + Rerank + Decay"]
    F --> G
    G --> H["🖥️ Desktop / Web Workbench & AI Chat"]
    G --> I["🤖 13-Tool MCP Server (Claude/Cursor/Codex)"]
```

> Every pipeline stage is **idempotent** and **fingerprinted**: `facetmark index` only re-runs records whose body hash or reconstructed embedding text actually changed, with resumable background jobs and exact per-item failure recovery.

---

## 🚀 Quick Start

### 1. Windows Desktop Installer (Recommended, zero dependencies)
Download the latest `facetmark-*-windows-x64-setup.exe` from [GitHub Releases](https://github.com/88lin/facetmark/releases). No Python, Node, or Rust required; dynamic public pages automatically fall back to system Edge/Chrome. Current Windows installer is ~412 MB because it bundles the offline WebView2 runtime for air-gapped installs. The installer is unsigned and may show SmartScreen.

### 2. Python CLI & Local Web Workbench
The Python wheel is distributed on [GitHub Releases](https://github.com/88lin/facetmark/releases) (not PyPI yet — `pip install facetmark` from PyPI fails). Download `facetmark-<version>-py3-none-any.whl` from the latest release and install that file:
```bash
pip install ./facetmark-<version>-py3-none-any.whl

# 1. Run an offline synthetic demo with zero network or API keys
facetmark demo

# 2. Import browser bookmarks (Chrome/Edge/Brave/Firefox/Safari HTML & JSON; read-only)
facetmark import bookmarks.html   # or omit the path to auto-discover local Chromium profiles

# 3. Build the full index (fetch → AI summarize → Contextual embed → sessions → graph edges)
facetmark index

# 4. Launch the local workbench (auto-pairs on loopback)
facetmark serve                   # Open http://127.0.0.1:8787/app
```

### 3. Docker Compose (loopback-only by default)
```bash
docker compose up -d              # Non-root (65532:65532), read-only rootfs, /data volume, bound to 127.0.0.1:8787
```

### 4. Browser Extension (Manifest V3)
Download `facetmark-extension-*.zip` from [GitHub Releases](https://github.com/88lin/facetmark/releases) and load unpacked in `chrome://extensions`:
- `Ctrl+Shift+K` two-stage popup search (`↑/↓` keyboard selection + `Enter` to open) and `fm <query>` omnibox search;
- Context-menu save, one-click **Save page text**, and optional background queue capture for login-gated SPAs.

---

## 🤖 Model Access & Configuration

Chat and embedding backends are completely decoupled (you can mix providers, or save multiple named, tested profiles in **Settings → AI Connections**):

```bash
export FACETMARK_API_KEY=sk-...
export FACETMARK_BASE_URL=https://api.openai.com/v1
export FACETMARK_CHAT_MODEL=gpt-4o-mini
export FACETMARK_EMBED_MODEL=text-embedding-3-small
export FACETMARK_EMBED_DIM=1536
```

- **Keyless Local Coding Agents**: Auto-detects signed-in **Codex / Claude Code / OpenCode** CLIs with configurable reasoning effort and concurrency — see [docs/local-agents.md](docs/local-agents.md).
- **OpenAI-Compatible & Local Services**: Works with DeepSeek, Kimi, Zhipu, SiliconFlow, DashScope, Ollama (`http://localhost:11434/v1`), vLLM, and LM Studio — see [docs/model-access.md](docs/model-access.md).
- **Local In-Process Embeddings**: install the Release wheel above, then `pip install "sentence-transformers>=3.0"`, with `FACETMARK_EMBED_BACKEND=local` and `FACETMARK_LOCAL_EMBED_PATH=BAAI/bge-m3`.

<details>
<summary>🔧 Key environment variables, proxy &amp; privacy settings</summary>

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `FACETMARK_DATA_DIR` | SQLite database and config directory | `%LOCALAPPDATA%/facetmark` (Win) / `~/.local/share/facetmark` |
| `FACETMARK_FETCH_FAKE_IP_DNS` | System HTTP proxy + dual-stack Fake-IP (Clash/Mihomo/FlClash IPv4+IPv6) + DoH fallback | `false` |
| `FACETMARK_PRIVACY_EXCLUDED_DOMAINS` | Domains excluded from fetching and model prompts | empty |
| `FACETMARK_SUMMARY_LANGUAGE` | Target summary language: `auto` / `zh` / `en` | `auto` |
| `FACETMARK_ENRICH_CONCURRENCY` | Concurrent summary model requests | `4` |
| `FACETMARK_FETCH_CONCURRENCY` | Global fetch concurrency (2 per host, 0.5s spacing) | `30` |
| `FACETMARK_RESPECT_ROBOTS` | Honor site `robots.txt` rules | `true` |

Inspect effective settings and provenance: `facetmark config show` · Config file path: `facetmark config path`.

</details>

---

## 🤖 MCP Agent Hub (13 Tools + 3 Resources)

Enable the authenticated local HTTP MCP bridge in **Settings → MCP**, or connect via `stdio` in Claude Desktop / Cursor:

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

| Category | Tool | What It Does |
| :--- | :--- | :--- |
| **Memory Search & QA** | `search_bookmarks` | Four-facet search (memory-shaped & structured syntax) with context-window-safe bounded payloads |
| | `get_bookmark` | Full bookmark record (enrichment, saving session, link health, optional body) |
| | `synthesize` | Grounded answer over the library with numbered bookmark citations per claim |
| | `suggest_from_context` | Zero-LLM lexical bookmark suggestions for any working text |
| | `check_link_health` | Report or two-layer probe link health (advisory only; never deletes) |
| | `save_bookmark` | Save a URL into the index |
| **Sessions & Graph** | `list_sessions` / `get_session` | Browse reconstructed saving episodes and their members |
| | `find_related` | Traverse `session`, `semantic`, `supersession`, `same_domain`, and `anchor_sibling` edges |
| **Agent Batch Curation** | `list_taxonomy` | List existing folders, tags, or domains with counts |
| | `update_bookmark` | Update title, folder, or tags on a single bookmark |
| | `organize_bookmarks` | Batch move folders or add/remove tags (up to 1,000 IDs; **never deletes bookmarks**) |
| | `manage_taxonomy` | Rename, merge, or clear folders/tags across the library (bookmarks remain intact) |

**MCP Resources**: `bookmark://{bookmark_id}` · `session://{session_id}` · `facetmark://stats`.

---

## 🔤 Query Language & Keyboard Flow

Works identically in the workbench search bar, `facetmark search`, extension popup, and MCP `search_bookmarks`:

| Syntax Example | Effect |
| :--- | :--- |
| `domain:github.com` / `domain:*.github.io` / `domain:(github.com\|gitlab.com)` | Exact, wildcard, or alternating domain filters |
| `folder:databases` / `tag:ai` / `topic:rag` / `lang:en` | Filter by folder, tag, topic, or language |
| `after:30d` / `before:2026-06-01` / `added:2026-01..2026-06` / `opened:10..` | Relative/absolute date windows and open-count ranges |
| `-pinterest` / `-"exact phrase"` / `sort:date` / `sort:-opened` | Negation, exact phrases, and sorting |

**Workbench Shortcuts**: `Ctrl+K` focus search · `Ctrl+Shift+P` Command Palette · `Ctrl+B` toggle sidebar · `J / K` step continuously through bookmark previews · `Esc` close overlays.

<details>
<summary>📋 All 22 CLI Commands</summary>

| Command | Description |
| :--- | :--- |
| `facetmark import [path]` / `browsers` | Import bookmark exports or discover local Chromium profiles |
| `facetmark index` / `reindex` | Incremental or full derived-index build (fetch → enrich → embed → sessions → edges) |
| `facetmark search <query>` / `show <id>` | Search (`--quick`/`--explain`/`--config`/`--json`) and inspect one record |
| `facetmark sessions` / `health [--check]` | List saving episodes and run two-layer link health checks (local + Wayback/Jina) |
| `facetmark serve` / `mcp` / `token [--rotate]` | Run local HTTP server, stdio MCP server, or inspect/rotate pairing token |
| `facetmark crawl <url>` / `export [--full]` | Polite site crawler and portable JSON export |
| `facetmark doctor` / `stats` / `migrate` | 13-point diagnostics, coverage stats, and SQLite schema migrations |
| `facetmark config path\|show` / `update` / `version` | Config provenance, release check, and version |
| `facetmark demo` / `eval` | Offline synthetic demo and A–E ablation evaluation harness |

</details>

---

## 📊 Measured Retrieval (W1–W4)

Every default ships from a pre-registered ablation protocol — and negative results are published openly:

| Mechanism / Rung | Measured Result | Default |
| :--- | :--- | :--- |
| **A · Content vectors only** | **0.643 Recall@5** on 479 real queries (W1 winner) | ✅ On |
| **One-hop graph expansion** | **+2.09pp** (10–0, p = 0.0019, 9 ms), returned in a separate lane | ✅ On |
| **Reranking** | **+4.80pp Recall@1** (CI95 [+1.46, +8.35]) | ✅ On |
| **Equal-weight 4-facet RRF** | **−5.4pp Recall@5** vs content-only and 3.5× slower | ⏸️ Off (`--config C`) |
| **Intent facet (W4)** | Human read found only 38% plausible; hallucinates on thin pages | ⏸️ Off |
| **Episodic gate (W2/W3)** | **−18.83pp** on adversarial false-trigger probes; reverted | ⏸️ Off |

Full protocols and data: [Measured Results](https://88lin.github.io/facetmark/measured.html) and [ROADMAP.md](ROADMAP.md).

---

## 🔗 Integrations, Sync, Troubleshooting & Development

- **Karakeep Search Bridge**: Plug Facetmark behind Karakeep's search box — see [docs/karakeep.md](docs/karakeep.md).
- **Shared-Folder Multi-Device Sync**: Metadata sync through any user-owned synced folder with diff preview, conflict choices, and pre-apply backup.
- **Troubleshooting**: Start with `facetmark doctor` (13 checks); behind Clash/Mihomo/FlClash proxies, enable **Fetch pages through the system proxy** (handles dual-stack Fake-IP + DoH fallback); pair the browser extension for login-gated SPAs.
- **Local Development**:
  ```bash
  git clone https://github.com/88lin/facetmark && cd facetmark
  python -m venv .venv && . .venv/bin/activate
  pip install -e ".[dev]"
  pytest -q && ruff check src tests scripts
  ```
- **Docs & Governance**: [DESIGN.md](DESIGN.md) · [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

---

## 📄 License & Star History

MIT License — see [LICENSE](LICENSE).

<p align="center">
  <a href="https://star-history.com/#88lin/facetmark&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date&theme=light" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=88lin/facetmark&type=Date" />
    </picture>
  </a>
</p>
