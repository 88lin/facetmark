import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../../src/highlight.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { highlightSegments } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

test("highlights every query term with original casing preserved", () => {
  const text = "Python 与 SQLite 协作，再次提到 python";
  const segs = highlightSegments(text, ["python", "sqlite"]);
  assert.equal(segs.map((s) => s.text).join(""), text);
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), ["Python", "SQLite", "python"]);
});

test("prefers longest overlapping phrase and escapes regex metacharacters", () => {
  const text = "Lighthouse navigation and c++ (guide)";
  const segs = highlightSegments(text, ["navigation", "lighthouse navigation", "c++", "(guide)"]);
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), ["Lighthouse navigation", "c++", "(guide)"]);
  assert.equal(segs.map((s) => s.text).join(""), text);
});

test("empty input or empty terms produce plain segments", () => {
  assert.deepEqual(highlightSegments("", ["x"]), []);
  assert.deepEqual(highlightSegments("plain", [" ", ""]), [{ text: "plain", mark: false }]);
});
