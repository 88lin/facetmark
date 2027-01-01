import assert from "node:assert/strict";
import { test } from "node:test";
import { omniboxTargetUrl } from "../src/omnibox.ts";

test("URL input opens directly regardless of scheme case", () => {
  assert.equal(omniboxTargetUrl("  HTTPS://Example.com/path ", "http://127.0.0.1:8787/"), "HTTPS://Example.com/path");
});

test("text query opens the full workbench search instead of a 420px popup tab", () => {
  const url = omniboxTargetUrl("蓝色 灯塔", "http://127.0.0.1:8791/");
  assert.equal(url, `http://127.0.0.1:8791/app?q=${encodeURIComponent("蓝色 灯塔")}`);
  assert.ok(!url.includes("popup.html"));
});

test("empty query opens plain workbench home", () => {
  assert.equal(omniboxTargetUrl("   ", "http://127.0.0.1:8787"), "http://127.0.0.1:8787/app");
});
