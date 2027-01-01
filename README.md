# Facetmark

**English** · [简体中文](README.zh-CN.md) · [Website and guides](https://88lin.github.io/facetmark/) · [Downloads](https://github.com/88lin/facetmark/releases/latest) · [Contributing](CONTRIBUTING.md)

**Find a page by the reason you saved it.** Facetmark is a local-first bookmark library. Capture a page in your browser and return to it in the Windows app or web workbench. Import, keyword search, reading notes and organization work without a model account.

[![CI](https://github.com/88lin/facetmark/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/88lin/facetmark/actions/workflows/ci.yml) · [MIT](LICENSE) · [Changelog](CHANGELOG.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/landing/assets/workbench-en-dark.png">
  <img src="docs/landing/assets/workbench-en-light.png" width="100%" alt="A synthetic library with folders, search results and an open reader">
</picture>

*The [screenshot](docs/landing/assets/workbench-provenance.md) uses a synthetic library. Use the [v2.6.0](https://github.com/88lin/facetmark/releases/tag/v2.6.0) workbench and matching extension for the steps below.*

## Find your first bookmark

1. Save an article from the extension or add its URL in the workbench. Enter **check this when the nightly backup stalls** under “Why save this?”. This goes into your personal reading note.
2. Search for **nightly backup** in keyword mode. If you remember saving it last week, add `added:<7d` to narrow the list to the last seven days.
3. Open the preview to see your note and any saved text. Follow a body match to its passage or open the title to visit the source. A link saved without text can be filled in later.
4. Select a passage in the saved source and choose **Quote in note** in the reading bar. Add your thoughts below the quote. The draft stays on this device until you save the note.

See the [workbench guide](https://88lin.github.io/facetmark/webui.html) and [query syntax](docs/query-language.md).

## Choose an installation

### Windows x64

Download the installer ending in `windows-x64-setup.exe` from [Releases](https://github.com/88lin/facetmark/releases/latest). It includes the offline WebView2 runtime. You can run it without Python or Node. Windows may warn about the unsigned publisher. Compare PowerShell’s `Get-FileHash` output with the same release’s `SHA256SUMS.txt`.

### Python 3.10+ and local web

Use a fresh virtual environment and the wheel from GitHub Releases. The demo runs an offline CLI search against a bundled sample.

```sh
python -m pip install https://github.com/88lin/facetmark/releases/download/v2.6.0/facetmark-2.6.0-py3-none-any.whl
facetmark demo
```

Export your bookmarks from the browser as HTML and substitute your filename below. Import reads the file without changing the browser. Start the service, then open the [local workbench](http://127.0.0.1:8787/app).

```sh
facetmark import bookmarks.html
facetmark serve
```

### Docker Compose

Run `docker compose up -d --build` from this repository and open the [local workbench](http://127.0.0.1:8787/app). The [Compose file](compose.yml) publishes the port on loopback and stores the library under `/data` in the `facetmark_data` volume. Run only one service per port.

## Save from your browser

Unzip the matching `facetmark-extension-*.zip` from Releases. Enable developer mode on the Chrome or Edge extensions page and choose **Load unpacked**. Start the service and enter its address and pairing token in extension settings.

- Save just the URL or include the page text. Check the contents first on pages that require a login.
- Type <kbd>fm</kbd> followed by a space in the address bar to search. In the popup, use ↑ / ↓ to select and Enter to open. The suggested shortcut is <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>K</kbd>. Check browser shortcuts if it is already assigned.
- For a queued save, check the connection, pairing and delivery status. Update both components if an older service cannot accept a save reason.

## Data, models and backups

| Task | How |
| --- | --- |
| Locate your data | Set `FACETMARK_DATA_DIR` to override `%LOCALAPPDATA%\facetmark` on Windows or `$XDG_DATA_HOME/facetmark` elsewhere (fallback `~/.local/share/facetmark`). Check `facetmark config path` for the configuration file. |
| Search offline | `facetmark search --quick "nightly backup"` uses local keyword matching. Importing links alone leaves their page text to be fetched later. |
| Summarize or enable semantic search | Configure [chat and embeddings](docs/model-access.md) independently. Test and save a connection, then start with a small selection. `facetmark index` can contact websites and model services. Rebuild the index when changing embedding models or dimensions. [Local agents](docs/local-agents.md) are also supported. |
| Move a library | `facetmark export library.json --full` can include saved text, notes, summaries and conversations within the export scope. Protect that file. Test `facetmark import library.json` in a separate data directory and rebuild vectors. Shared-folder sync only moves bookmark metadata. Keep a separate backup. |

Fetching contacts the original site. A remote model receives the relevant queries and page material. Facetmark keeps personal notes out of automatic summary prompts and shared-folder sync. Protect exports, backups and anything you paste into chat. See the [security policy](SECURITY.md).

## Connect an assistant

Install the CLI and make sure your MCP client can find it on its executable path. Add this stdio configuration.

```json
{
  "mcpServers": {
    "facetmark": { "command": "facetmark", "args": ["mcp"] }
  }
}
```

Tools can search, read and change bookmarks. Connect trusted clients and review their tool permissions. See [MCP and HTTP](https://88lin.github.io/facetmark/guide.html#mcp) and the [Karakeep integration](docs/karakeep.md).

## Evidence and contributions

The workbench starts with keyword search. Semantic search defaults to content vectors, cold-link demotion and a separate group of one-hop neighbors. In the [W1 evaluation](docs/gate-w1.md) on 479 queries from one library, content vectors scored 0.643 Recall@5 and four-way fusion scored 0.635. Results depend on the library and configuration.

[Report a problem](https://github.com/88lin/facetmark/issues) with a synthetic example, version, platform and steps to reproduce. Please [report vulnerabilities privately](https://github.com/88lin/facetmark/security/advisories/new). See [Contributing](CONTRIBUTING.md) for development and testing.
