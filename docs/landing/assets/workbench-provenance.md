# Workbench screenshots

The four images below come from the shared React workbench at `/app` on a
disposable GitHub Actions runner. They show a synthetic library with an article
and a personal note open in the reader. No personal browser profile is used.

- [Source revision f15a1b9](https://github.com/88lin/facetmark/commit/f15a1b94b3a0eb5626d3acabf52e1c0b83dad890)
- [Capture run 53112832321](https://github.com/88lin/facetmark/actions/runs/53112832321)
- [Public site review artifact](https://github.com/88lin/facetmark/actions/runs/53112832321/artifacts/18390258304) (short retention)

[The capture tests](../../../frontend/site/public.spec.ts) set each language and
theme, open the travel article from [the demo library](../../../scripts/experience_server.py)
and wait for its note and body before taking a 1440 × 960 screenshot. Each file
is copied unchanged from the artifact's `artifacts/review/` directory.

| File | SHA-256 |
| --- | --- |
| workbench-en-dark.png | `19fcc2f2c67b73f9ad9c99690e05c195b4f2e1de9b06ca0f093a572342e5ee29`
| workbench-en-light.png | `f564385d8bf981c1eaeb259b5bb92904626583a733b601fdf4a9982862eae7be`
| workbench-zh-dark.png | `eae4fbbbb096d85d3eac3c332b87216db5c44d5638f5e4e3f97f087bba1b25f4`
| workbench-zh-light.png | `bbecb08f96f174edba9d17ce101b76fd1cc7092789d78e9ca33e102694ab38af`

These development screenshots document the reader preview only. The public
site capture step succeeded before the full suite reported failures in
collection title size and generated HTML consistency. Refer to the pull
request checks for validation of subsequent changes. The Windows release
can differ from these images.
