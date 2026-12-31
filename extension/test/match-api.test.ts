import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { api, ApiError } from "../src/api.ts";
import { install, reset } from "./stub.ts";

const stub = install();
beforeEach(() => reset(stub));

function hit(match?: unknown) {
  return {
    bookmark_id: 7,
    url: "https://example.test/story",
    title: "Lighthouse guide",
    score: 1,
    facets: ["lex_seg"],
    snippet: "Lighthouse",
    ...(match !== undefined ? { match } : {}),
    folder: "Research",
    domain: "example.test",
    date_added: 1700000000,
    cold: false,
    tags: ["sea"],
  };
}

function payload(match?: unknown) {
  return {
    query: "lighthouse",
    hits: [hit(match)],
    expanded: [],
    config: "fused",
    took_ms: {},
    limit: 10,
    offset: 0,
    depth: 20,
    total: 1,
    has_more: false,
    depth_capped: false,
    filters: null,
    understanding: null,
  };
}

const VALID_MATCH = {
  source: "body",
  before: "海边的",
  text: "蓝色灯塔",
  after: "建在礁石上",
  terms: ["蓝色灯塔", "蓝色"],
  start: 1200,
  end: 1204,
};

test("quick search requests with_match only when the caller opts in", async () => {
  stub.routes.set("/quick", () => ({ status: 200, json: payload(VALID_MATCH) }));
  const withMatch = await api.quick("蓝色灯塔", 10, 0, undefined, undefined, true);
  assert.match(stub.calls.at(-1)!.path, /with_match=true/);
  assert.equal(withMatch.hits[0]!.match?.text, "蓝色灯塔");
  assert.equal(withMatch.hits[0]!.match?.start, 1200);

  stub.routes.set("/quick", () => ({ status: 200, json: payload() }));
  const defaultQuick = await api.quick("蓝色灯塔", 6);
  assert.doesNotMatch(stub.calls.at(-1)!.path, /with_match/);
  assert.equal(defaultQuick.hits[0]!.match, undefined);
});

test("malformed match evidence is rejected instead of rendered", async () => {
  for (const bad of [
    { ...VALID_MATCH, source: "unknown-field" },
    { ...VALID_MATCH, text: "" },
    { ...VALID_MATCH, terms: ["ok", 5] },
    { source: "body", before: "a", after: "b" },
  ]) {
    stub.routes.set("/quick", () => ({ status: 200, json: payload(bad) }));
    await assert.rejects(api.quick("x", 5, 0, undefined, undefined, true), (err: unknown) => err instanceof ApiError);
  }
});

test("older servers without match still validate and return hits", async () => {
  stub.routes.set("/quick", () => ({ status: 200, json: payload() }));
  const res = await api.quick("lighthouse", 5, 0, undefined, undefined, true);
  assert.equal(res.hits.length, 1);
});
