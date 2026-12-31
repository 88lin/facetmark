# Third-party notices

## JavaScript dependencies declared in package.json

Per-package license texts for exact versions declared in `frontend/package.json`
are distributed under `licenses/npm/` and indexed by `licenses/npm/manifest.json`
(where an npm tarball ships no LICENSE file, the exact upstream repository license
or registry license metadata is recorded with its source):

- `@gsap/react` 2.1.2 — `SEE LICENSE AT https://gsap.com/standard-license` — `licenses/npm/at-gsap_react.txt`
- `@heroui/react` 3.2.6 — `MIT` — `licenses/npm/at-heroui_react.txt`
- `@heroui/styles` 3.2.6 — `MIT` — `licenses/npm/at-heroui_styles.txt`
- `@internationalized/date` 3.12.4 — `Apache-2.0` — `licenses/npm/at-internationalized_date.txt`
- `@radix-ui/react-dialog` 1.1.6 — `MIT` — `licenses/npm/at-radix-ui_react-dialog.txt`
- `@react-aria/ssr` 3.10.1 — `Apache-2.0` — `licenses/npm/at-react-aria_ssr.txt`
- `@react-aria/utils` 3.34.1 — `Apache-2.0` — `licenses/npm/at-react-aria_utils.txt`
- `cmdk` 1.1.1 — `MIT` — `licenses/npm/cmdk.txt`
- `gsap` 3.13.0 — `Standard 'no charge' license: https://gsap.com/standard-license.` — `licenses/npm/gsap.txt`
- `lucide-react` 0.468.0 — `ISC` — `licenses/npm/lucide-react.txt`
- `motion` 12.23.24 — `MIT` — `licenses/npm/motion.txt`
- `react` 19.1.1 — `MIT` — `licenses/npm/react.txt`
- `react-aria` 3.52.1 — `Apache-2.0` — `licenses/npm/react-aria.txt`
- `react-aria-components` 1.21.1 — `Apache-2.0` — `licenses/npm/react-aria-components.txt`
- `react-dom` 19.1.1 — `MIT` — `licenses/npm/react-dom.txt`

## Bundled font faces

The shared web application (`frontend/src/styles.css`) bundles these local WOFF2
fonts under the SIL Open Font License 1.1. Complete copyright and license notices
ship alongside them:

- Plus Jakarta Sans — Copyright 2020 The Plus Jakarta Sans Project Authors (https://github.com/tokotype/PlusJakartaSans) — `licenses/PlusJakartaSans-OFL.txt`
- Noto Sans SC — Copyright 2014-2021 Adobe (http://www.adobe.com/), with Reserved Font Name 'Source' — `licenses/NotoSansSC-OFL.txt`
- Geist Mono — Copyright 2026 The Geist Project Authors (https://github.com/vercel/geist-font) — `licenses/GeistMono-OFL.txt`
- Smiley Sans (得意黑) — Copyright (c) 2022--2024, atelierAnchor <https://atelier-anchor.com>, with Reserved Font Name <Smiley> and <得意黑> — `licenses/SmileySans-OFL.txt`

Native startup/tray windows and the browser extension use system CJK fonts and
bundle only Plus Jakarta Sans (and Geist Mono in the extension), with their OFL
notices included in the packaged directories.
