import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../../src/query-fragment.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { querySuggestionContext } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

test("plain and field fragments keep existing slice replacement behavior", () => {
  assert.deepEqual(querySuggestionContext("dom"), { fragment: "dom", prefix: "" });
  assert.deepEqual(querySuggestionContext("SQLite folder:"), { fragment: "folder:", prefix: "SQLite " });
  assert.deepEqual(querySuggestionContext("SQLite -folder:Re"), { fragment: "-folder:Re", prefix: "SQLite " });
  assert.deepEqual(querySuggestionContext(""), { fragment: "", prefix: "" });
});

test("complete trailing quoted phrase appends instead of slicing inside quote", () => {
  const phrase = querySuggestionContext('SQLite "Reading Notes"');
  assert.equal(phrase.fragment, "");
  assert.equal(phrase.prefix + "domain:", 'SQLite "Reading Notes" domain:');

  const single = querySuggestionContext('SQLite "foo"');
  assert.equal(single.fragment, "");
  assert.equal(single.prefix + "folder:", 'SQLite "foo" folder:');

  const spaced = querySuggestionContext('"foo bar" ');
  assert.equal(spaced.fragment, "");
  assert.equal(spaced.prefix + "tag:", '"foo bar" tag:');
});

test("complete field:quoted filter stays in field branch", () => {
  const ctx = querySuggestionContext('domain:"Reading Notes"');
  assert.equal(ctx.fragment, 'domain:"Reading Notes"');
  assert.equal(ctx.prefix, "");
});
