import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./site",
  workers: 1,
  timeout: 60_000,
  use: { baseURL: "http://127.0.0.1:8792/facetmark/", contextOptions: { reducedMotion: "reduce" } },
  webServer: [
    { command: "python -m http.server 8792 --bind 127.0.0.1 --directory ../artifacts/pages", url: "http://127.0.0.1:8792/facetmark/" },
    { command: "python ../scripts/experience_server.py", env: { FACETMARK_GUIDE: "1" },
      url: "http://127.0.0.1:8791/health", timeout: 120_000 },
  ],
});
