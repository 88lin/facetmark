# Facetmark

<!-- impeccable:product-schema 1 -->

## Platform

A personal library on the user's machine. The Windows desktop app, Python
distribution and Docker image share the same web workbench. The Chromium
extension is a companion for saving and finding pages. CLI and MCP clients
talk to the same library. The public website is static.

## Stack

React, TypeScript and Vite with component-owned controls, Radix dialogs,
Motion and GSAP. A Python service owns SQLite, FTS5, optional sqlite-vec
indexes, background tasks and integrations. Tauri 2 hosts the Windows app.

## Users and Purpose

Readers who remember a phrase, a project or a reason for saving something
more easily than they remember a title. A large bilingual library, a short
window and an unavailable model should all leave basic retrieval usable.

## Main journeys

1. Add one link and a short reason, or import a browser export. Reading
   a browser export leaves the source file and original bookmarks untouched.
2. Start with keyword search, refine with a folder, tag, date or domain, and
   recognize a result by its matched passage. A saved link can lack page text.
3. Compare results with a saved article, open the original, and record a note.
   Preserve the query while moving between results and back to the collection.
4. Choose whether to retrieve page text, summarize or index. Make remote data
   use clear. Keep connection tests, saved settings and applied indexes distinct.
5. Show the difference between a queued action, an accepted operation and a
   failed one. Offer recovery next to the problem. Keep personal notes out of
   shared-folder metadata. Protect full exports as private data.

## Product Principles

- Original links keep browser semantics. Preview, selection and editing are
  separate actions.
- The result set owns batch actions. A stale page cannot become their target.
- Keep optional semantic neighbors separate from keyword hits and ranked pages.
- Preserve useful work when a provider, tab or background process goes away.
- Document measured results with the corpus, configuration and limitations.

## Accessibility & Inclusion

Chinese and English, light and dark, keyboard navigation, native form semantics,
visible focus, IME input, reduced motion, local fonts and usable narrow layouts.
Use synthetic records for screenshots, installation and recovery exercises.

## Evidence on Hand

See [design and review](DESIGN.md), [capture sources](docs/landing/assets/workbench-provenance.md),
[retrieval experiments](docs/gate-w1.md) and [the CI workflow](.github/workflows/ci.yml).
Past check results and recorded design decisions are specific to their revisions.
