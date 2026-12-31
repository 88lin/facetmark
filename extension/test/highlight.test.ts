import assert from "node:assert/strict";
import { test } from "node:test";
import { highlightSegments } from "../src/highlight.ts";

test("highlights all query terms case-insensitively and preserves exact original text", () => {
  const text = "Python 与 SQLite 协作，再次提到 python";
  const segs = highlightSegments(text, ["python", "sqlite"]);
  assert.equal(segs.map((s) => s.text).join(""), text);
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), ["Python", "SQLite", "python"]);
});

test("longer overlapping terms win and regex metacharacters are treated literally", () => {
  const text = "Lighthouse navigation and c++ (guide)";
  const segs = highlightSegments(text, ["navigation", "lighthouse navigation", "c++", "(guide)"]);
  assert.equal(segs.map((s) => s.text).join(""), text);
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), [
    "Lighthouse navigation", "c++", "(guide)",
  ]);
});

test("empty terms leave text unmarked", () => {
  assert.deepEqual(highlightSegments("plain", ["", "  "]), [{ text: "plain", mark: false }]);
  assert.deepEqual(highlightSegments("", ["x"]), []);
});
