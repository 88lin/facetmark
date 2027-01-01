# Contributing to Facetmark

A useful change starts with a short task someone can reproduce. For example,
“save an article, search for a phrase from its note, then return from the
reader” lets a reviewer check the whole path. Use synthetic records, including
in screenshots and issue reports. [Report vulnerabilities privately](SECURITY.md).

## Where to work

| Area | Code | Verification |
| --- | --- | --- |
| Library, import, search, models, jobs and MCP | [Python package](src/facetmark) | [Python tests](tests), [MCP subprocess check](scripts/mcp_e2e.py) |
| Shared web and desktop workbench | [React](frontend/src) | [Unit and Playwright tests](frontend/tests) |
| Browser save and delivery | [Extension](extension/src) | [Tests](extension/test), [Chromium scenarios](scripts/extension_review.py) |
| Windows shell | [Desktop](desktop) | [CI workflows](.github/workflows) |
| Bilingual site | [Content and renderer](docs/landing) | [Source checks](tests/test_landing.py), [browser journeys](frontend/site) |

## Development environment

Use Python 3.10 or newer and Node 22. From a checkout, activate an isolated
Python virtual environment. The shared interface must exist before testing
the packaged application. The [workbench action](.github/actions/workbench/action.yml)
records the same sequence used by CI.

```sh
python -m pip install -e ".[dev]"
python scripts/stage_native_ui.py
cd frontend
npm ci --ignore-scripts --no-audit --no-fund
npm run test:unit
npm run build
cd ..
ruff check src tests scripts
pytest -q
```

Use `facetmark demo` for an offline example. The mock provider is deterministic
and useful for checking wiring. Its vectors cannot establish ranking quality.
Run browser, installation and packaging checks in isolated environments with
disposable profiles and libraries. Keep real service credentials out of fixtures.

For the site, edit the language sources and shared templates. Regenerate with
`python docs/landing/build.py` in the isolated build environment and include
the resulting HTML. The site test serves the staged project under `/facetmark/`.
The [CI workflow](.github/workflows/ci.yml) collects rendered pages and screenshots.
Review the captures from the revision under test.

## Pull requests

- Describe the affected journey, failure, expected behavior and remaining limits.
  Include a regression test that would have exposed the original problem.
- Use [the design guide](DESIGN.md) for UI behavior. Check keyboard, long text,
  both languages and themes, narrow windows and reduced motion. Include loading,
  failure and retry states when relevant.
- Keep changelog entries under the unreleased heading. Update documentation
  in both languages when changing an installation command or default.
- For a new dependency, include license and distribution implications.

## Changing retrieval defaults

Introduce an experimental configuration in [the pipeline](src/facetmark/search/pipeline.py)
before proposing a default. Evaluate on held-out queries with a named corpus
and compare paired results, latency and failure cases. Report uncertainty and
which queries suggested the change. The [W1 report](docs/gate-w1.md) and
[query-set protocol](docs/v3-query-set-protocol.md) describe the reasoning.
W1 is useful for reproducing a baseline. A new hypothesis drawn from those
queries needs independent evidence.
