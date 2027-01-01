import { afterEach, mock, test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

// Import the shipping client without a bundle or browser. Runtime cases use
// real Response/Headers/AbortController objects rather than unchecked casts.
const source = await readFile(new URL("../../src/api.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { api, ApiError, setToken } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));
const moduleUrl = "data:text/javascript;base64," + Buffer.from(js).toString("base64");
afterEach(() => { mock.restoreAll(); setToken(""); });

test("HTTP error pages retain their status and give a recoverable message", async () => {
  mock.method(globalThis, "fetch", async () => new Response("<html>proxy failed</html>", { status: 502 }));
  await assert.rejects(api("/stats"), error => error instanceof ApiError && error.status === 502 && !error.message.includes("<html>"));
});

test("structured collection conflicts keep their concrete message and recovery record ID", async () => {
  mock.method(globalThis, "fetch", async () => Response.json({ detail: { message: "This URL is already saved", bookmark_id: 37 } }, { status: 409 }));
  await assert.rejects(api("/admin/library/bookmarks", { method: "POST", body: "{}" }), error =>
    error instanceof ApiError && error.status === 409 && error.message === "This URL is already saved" && error.details.bookmark_id === 37);
});

test("Headers instances survive with the pairing token and JSON content type", async () => {
  setToken("synthetic-token");
  mock.method(globalThis, "fetch", async (_path, init) => {
    const headers = new Headers(init.headers);
    assert.equal(headers.get("x-custom"), "retained");
    assert.equal(headers.get("authorization"), "Bearer synthetic-token");
    assert.equal(headers.get("content-type"), "application/json");
    return Response.json({ saved: true });
  });
  assert.deepEqual(await api("/admin/settings", { method: "PUT", body: "{}", headers: new Headers({ "X-Custom": "retained" }) }), { saved: true });
});

test("empty successful responses do not produce JSON parsing errors", async () => {
  mock.method(globalThis, "fetch", async () => new Response(null, { status: 204 }));
  assert.equal(await api("/resource", { method: "DELETE" }), undefined);
});

test("unreachable service failures have a stable error type", async () => {
  mock.method(globalThis, "fetch", async () => { throw new TypeError("fetch failed"); });
  await assert.rejects(api("/stats"), error => error instanceof ApiError && error.status === 0);
});

test("malformed success responses identify a service response failure", async () => {
  mock.method(globalThis, "fetch", async () => new Response("<!doctype html>", { status: 200 }));
  await assert.rejects(api("/stats"), error => error instanceof ApiError && error.status === 200);
});

test("read requests stop waiting on an unresponsive service", { timeout: 1000 }, async () => {
  mock.method(globalThis, "fetch", (_path, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener("abort", () => reject(init.signal.reason), { once: true });
  }));
  await assert.rejects(api("/stats", { timeoutMs: 15 }), error => error instanceof ApiError && error.status === 0);
});

test("caller cancellation remains distinguishable from service failure", async () => {
  const abort = new AbortController();
  mock.method(globalThis, "fetch", async (_path, init) => {
    abort.abort();
    throw init.signal.reason;
  });
  await assert.rejects(api("/stats", { signal: abort.signal }), { name: "AbortError" });
});

test("validation messages do not lose the actual field error", async () => {
  mock.method(globalThis, "fetch", async () => Response.json({ detail: [{ msg: "URL is invalid" }] }, { status: 422 }));
  await assert.rejects(api("/bookmark", { method: "POST", body: "{}" }), error => error instanceof ApiError && error.status === 422 && error.message.includes("URL is invalid"));
});

test("session token survives module reload via sessionStorage and clears cleanly", async () => {
  const values = new Map();
  const previous = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  } });
  try {
    setToken("");
    setToken("persisted-session-token");
    const reloaded = await import(moduleUrl + "#reload-1");
    assert.equal(reloaded.getToken(), "persisted-session-token");
    reloaded.setToken("");
    const cleared = await import(moduleUrl + "#reload-2");
    assert.equal(cleared.getToken(), "");
  } finally {
    if (previous) Object.defineProperty(globalThis, "sessionStorage", previous);
    else delete globalThis.sessionStorage;
  }
});
