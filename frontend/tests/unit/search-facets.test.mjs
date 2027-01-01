import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../../src/search-facets.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { facetLabel, facetLabels } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

const tZh = (zh) => zh;
const tEn = (_zh, en) => en;

test("known retrieval facets render readable Chinese and English labels", () => {
  assert.equal(facetLabel("lex_seg", tZh), "分词关键词");
  assert.equal(facetLabel("lex_tri", tEn), "Substring match");
  assert.equal(facetLabel("content", tZh), "正文语义向量");
  assert.equal(facetLabel("url", tEn), "URL match");
});

test("unknown facet names fall back verbatim and lists join without mutating input", () => {
  assert.equal(facetLabel("custom_signal", tZh), "custom_signal");
  const names = ["lex_seg", "url"];
  assert.equal(facetLabels(names, tZh), "分词关键词 · 网址匹配");
  assert.deepEqual(names, ["lex_seg", "url"]);
});
