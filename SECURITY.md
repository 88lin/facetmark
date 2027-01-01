# Security Policy

## Reporting a vulnerability

[Report a vulnerability privately](https://github.com/88lin/facetmark/security/advisories/new).
Include the affected version, operating system, installation method and a
reproduction using synthetic data. Keep tokens, saved pages, notes, browser
profiles and raw databases out of reports and public issues.

Expect an acknowledgement within a week. This is a single-maintainer project;
there is no on-call rotation and no service to page.

## What this software touches

Worth knowing before you assess risk, because the trust boundaries are not
where they are in a typical web application:

**Your library lives on the machine running facetmark.** Bookmarks and derived
indexes are stored in SQLite. Importing through the web UI sends the selected
file to that instance; online model calls send the relevant text and queries
to the provider you configure. There is no facetmark-hosted storage service.

`facetmark serve` binds `127.0.0.1` by default. Protected API routes require a
pairing token in `Authorization: Bearer …` or `x-facetmark-token`. Automatic
pairing (`/app/boot`) requires a loopback peer, a loopback request hostname,
`Sec-Fetch-Site: same-origin` whenever browser Fetch Metadata headers are present
(Chrome strips `Origin` on host-permissioned extension fetches), and a matching
`Origin` when present. Admin routes require the Bearer token plus a loopback peer,
or an explicitly enabled `admin_allow_bridge` (set only by `compose.yml`, whose
host port mapping is pinned to `127.0.0.1`) with loopback `Host` and same-origin
browser metadata; they can be disabled with `FACETMARK_ADMIN_API=false`.
If you expose an instance, protect its transport and pairing token; it is a
single-user service, not a multi-user account system.

**Requests to saved websites.** Crawling and requesting a summary can cause
Facetmark to retrieve pages. Direct HTTP fetching goes through
`PublicFetchTransport`, which checks
resolved IP addresses and rejects non-public destinations (loopback, private
ranges, link-local/cloud metadata addresses) on initial requests and redirects,
and enforces `robots.txt`, response size caps and timeouts when enabled. Optional
browser-channel rendering and user-configured external proxies have their own
trust boundaries and are disabled or permission-gated by default. Still avoid
importing bookmark lists from untrusted sources.

**Page bodies are untrusted input that gets sent to a model.** Extracted text
goes into prompts for summarisation and intent extraction. A crafted page can
attempt prompt injection against those calls. The blast radius is bounded by
what those prompts can do — they produce summaries, topic labels and candidate
queries that land in your local database and can therefore influence your own
search results. They cannot execute code, and no tool calling is exposed to the
model in that path. Treat enriched fields as untrusted display data.

**Notes and backups.** Save reasons become searchable reading notes.
They are excluded from shared-folder sync and automatic summary prompts.
Full JSON exports and database backups can include notes, captured text
and conversations. Pending saves can retain a local copy until resolved.
Treat these files and the device running the extension as private.

**API keys.** Read from the environment, a `.env` file or `config.toml`.
The settings UI stores changes in `config.toml` and returns masked keys.
Keep configuration backups private. Keys are sent to the base URL you configured, which
may be a local `llama.cpp` server — the whole pipeline was evaluated against one.

**The browser extension** connects to your configured Facetmark instance by
default (`http://127.0.0.1:8787` and `http://localhost:8787` in `host_permissions`).
It also declares broad `optional_host_permissions` (`http://*/*`, `https://*/*`)
that are requested only when you enable Channel B page-text fetching for remote
pages. It requests no `bookmarks` permission.

## Out of scope

- Denial of service achieved by feeding it a deliberately enormous local file.
- Anything requiring an attacker who already has read access to your home
  directory, which is where the database and the key live.

## Supported versions

The latest tagged release. This project does not backport.
