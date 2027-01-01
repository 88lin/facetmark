import assert from "node:assert/strict";
import { before, beforeEach, mock, test } from "node:test";

import { ownerKey, putDelivery, readDeliveries } from "../src/delivery.ts";
import { readSaves, savePage } from "../src/save-delivery.ts";
import { install, reset, within, type Stub } from "./stub.ts";

const stub: Stub = install();
let drainQueue: (manual?: boolean) => Promise<{ stored: number; failed: number }>;

before(async () => {
  ({ drainQueue } = await import("../src/background.ts"));
});
beforeEach(() => reset(stub));

const BASE_SETTINGS = { endpoint: "http://127.0.0.1:8787", token: "t", channelB: true, paused: false };

test("one rejected or foreign-owner pending delivery does not wedge channel-B reading", async () => {
  const owner = await ownerKey(BASE_SETTINGS);
  await putDelivery({
    version: 1, owner, savedAt: Date.now(), rejected: true, error: "Synthetic rejected delivery",
    body: { bookmark_id: 99, lease_id: "old-lease", source_url: "https://example.com/old",
      request_id: "rejected-lease-req", body: "Old rejected text" },
  });
  await putDelivery({
    version: 1, owner: "previous-connection-owner", savedAt: Date.now(),
    body: { bookmark_id: 98, lease_id: "foreign-lease", source_url: "https://example.com/foreign",
      request_id: "foreign-lease-req", body: "Foreign connection text" },
  });
  const item = { bookmark_id: 7, url: "https://example.com/next", title: "Next page", reason: "wall", attempt: 1, lease_id: "next-lease" };
  stub.routes.set("/queue/next", () => ({
    status: 200, json: { items: [item], queue: { pending: 0 }, waiting: 0 },
  }));
  stub.routes.set("/queue/complete", () => ({
    status: 200, json: { bookmark_id: 7, stored: true, changed: true, queue: {} },
  }));
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));

  const counts = await within(5000, drainQueue(true));
  assert.deepEqual(counts, { stored: 1, failed: 1 });
  const completions = stub.calls.filter(call => call.path === "/queue/complete");
  assert.equal(completions.length, 1);
  assert.equal((completions[0].body as Record<string, unknown>).bookmark_id, 7);
  const remaining = await readDeliveries();
  assert.deepEqual(remaining.map(entry => entry.body.request_id).sort(), ["foreign-lease-req", "rejected-lease-req"]);
});

test("savePage sends fresh snapshot instead of stale pending payload when content changed", async () => {
  const v1 = { url: "https://example.com/original", title: "Original title", source_text: "v1 body text", tags: ["a"] };
  stub.routes.set("/bookmark/source", () => ({ status: 503, json: { detail: "Synthetic response lost" } }));
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));
  await assert.rejects(savePage(v1), /Synthetic response lost/);

  stub.routes.set("/bookmark/source", () => ({ status: 200, json: { bookmark_id: 8, created: true, source_saved: true } }));
  const v2 = { ...v1, title: "Updated title", source_text: "v2 updated body text" };
  const result = await savePage(v2);
  assert.equal(result.bookmark_id, 8);
  const writes = stub.calls.filter(call => call.path === "/bookmark/source");
  const lastBody = writes[writes.length - 1].body as Record<string, unknown>;
  assert.equal(lastBody.source_text, "v2 updated body text");
  assert.equal(lastBody.title, "Updated title");
  assert.notEqual(lastBody.request_id, (await readSaves())[0]?.body.request_id);
  const remaining = await readSaves();
  assert.equal(remaining.length, 1);
  assert.equal(remaining[0].body.source_text, "v1 body text");
});

test("savePage still reuses request id when retrying an identical payload", async () => {
  const page = { url: "https://example.com/original", title: "Original title", tags: ["original"] };
  stub.routes.set("/bookmark", () => ({ status: 503, json: { detail: "Synthetic response lost" } }));
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));
  await assert.rejects(savePage(page), /Synthetic response lost/);
  const [stored] = await readSaves();

  stub.routes.set("/bookmark", () => ({ status: 200, json: { bookmark_id: 8, created: true } }));
  await savePage(structuredClone(page));
  const writes = stub.calls.filter(call => call.path === "/bookmark").map(call => call.body as Record<string, unknown>);
  assert.equal(writes.length, 2);
  assert.equal(writes[0].request_id, stored.body.request_id);
  assert.equal(writes[1].request_id, stored.body.request_id);
  assert.deepEqual(await readSaves(), []);
});

test("stale badge timer does not wipe a newer error badge or its title early", async () => {
  let detail = "first error";
  stub.routes.set("/bookmark", () => ({ status: 503, json: { detail } }));
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const fireSave = async () => {
      for (const fn of stub.menuClicks) {
        await fn({ menuItemId: "facetmark-save", linkUrl: "https://example.com/ctx" }, { id: 1, url: "https://example.com/ctx", title: "ctx" });
      }
    };
    await fireSave();
    const firstTitle = stub.titles.at(-1)!;
    assert.ok(firstTitle.includes("first error"), firstTitle);

    mock.timers.tick(1000);
    detail = "second error";
    await fireSave();
    const secondTitle = stub.titles.at(-1)!;
    assert.ok(secondTitle.includes("second error"), secondTitle);

    mock.timers.tick(1600);
    assert.equal(stub.titles.at(-1), secondTitle, "old timer wiped newer badge title before its 2.5s lifetime");

    mock.timers.tick(1000);
    assert.equal(stub.titles.at(-1), "Facetmark", "new badge title should clear after its own 2.5s lifetime");
  } finally {
    mock.timers.reset();
  }
});

test("a saved link is insufficient evidence for a note, including on receipt recovery", async () => {
  const page = { url: "https://example.com/travel", title: "Trip", reason: "night train" };
  stub.routes.set("/bookmark/annotated", () => ({ status: 200, json: { bookmark_id: 9 } }));
  await assert.rejects(savePage(page));
  assert.equal((await readSaves()).length, 1);
  stub.routes.set("/client/operations/", () => ({ status: 200, json: { action: "save", result: { bookmark_id: 9 } } }));
  await assert.rejects(savePage(page));
  assert.equal((await readSaves()).length, 1);
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));
  stub.routes.set("/bookmark/annotated", () => ({ status: 200, json: { bookmark_id: 9, reason_saved: true } }));
  await savePage(page);
  assert.deepEqual(await readSaves(), []);
});

test("successful context save replaces an earlier failure title immediately", async () => {
  stub.routes.set("/bookmark", () => ({ status: 503, json: { detail: "offline" } }));
  stub.routes.set("/client/operations/", () => ({ status: 404, json: {} }));
  const save = async (url: string) => {
    for (const fn of stub.menuClicks) await fn({ menuItemId: "facetmark-save", linkUrl: url }, { id: 1, url });
  };
  await save("https://example.com/one");
  assert.match(stub.titles.at(-1)!, /offline/);
  stub.routes.set("/bookmark", () => ({ status: 200, json: { bookmark_id: 3 } }));
  await save("https://example.com/two");
  assert.equal(stub.badges.at(-1), "+1");
  assert.equal(stub.titles.at(-1), "Facetmark");
});

test("a pending annotated save keeps its failure type so settings can translate it", async () => {
  const page = { url: "https://example.com/guide", title: "Guide", reason: "Check tides" };
  stub.routes.set("/bookmark/annotated", () => ({ status: 404, json: {} }));
  await assert.rejects(savePage(page), /Update Facetmark/);
  const [pending] = await readSaves();
  assert.equal(pending.errorCode, "reason-unsupported");
  assert.equal(pending.errorStatus, 404);
  assert.equal(pending.body.reason, page.reason);
});
