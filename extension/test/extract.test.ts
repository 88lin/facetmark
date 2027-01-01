import assert from "node:assert/strict";
import { before, describe, test } from "node:test";

import { install } from "./stub.ts";

// extractFromPage runs inside the page via chrome.scripting.executeScript, so it
// touches only `document` and `location`. A detached clone is not rendered, so
// per the HTML spec its innerText returns the same string as textContent; the
// separators extractFromPage inserts are text nodes and must survive.
class FakeNode {
  tag: string;
  data: string;
  attrs: Record<string, string>;
  kids: FakeNode[];
  parent: FakeNode | null;

  constructor(tag: string, kids: FakeNode[] = [], attrs: Record<string, string> = {}, data = "") {
    this.tag = tag;
    this.data = data;
    this.attrs = attrs;
    this.kids = kids;
    this.parent = null;
    for (const kid of kids) kid.parent = this;
  }

  get textContent(): string {
    return this.tag === "#text" ? this.data : this.kids.map((kid) => kid.textContent).join("");
  }

  get innerText(): string {
    return this.textContent;
  }

  remove(): void {
    if (!this.parent) return;
    const i = this.parent.kids.indexOf(this);
    if (i >= 0) this.parent.kids.splice(i, 1);
    this.parent = null;
  }

  after(text: string): void {
    if (!this.parent) return;
    const i = this.parent.kids.indexOf(this);
    const tn = new FakeNode("#text", [], {}, text);
    tn.parent = this.parent;
    this.parent.kids.splice(i + 1, 0, tn);
  }

  cloneNode(deep: boolean): FakeNode {
    return new FakeNode(this.tag, deep ? this.kids.map((kid) => kid.cloneNode(true)) : [], { ...this.attrs }, this.data);
  }

  querySelectorAll(selector: string): FakeNode[] {
    const out: FakeNode[] = [];
    const walk = (node: FakeNode) => {
      for (const kid of node.kids) {
        if (kid.tag === "#text") continue;
        if (matchesSelector(kid, selector)) out.push(kid);
        walk(kid);
      }
    };
    walk(this);
    return out;
  }

  querySelector(selector: string): FakeNode | null {
    return this.querySelectorAll(selector)[0] ?? null;
  }
}

function matchesOne(el: FakeNode, part: string): boolean {
  if (!part) return false;
  if (part.startsWith("#")) return el.attrs.id === part.slice(1);
  if (part.startsWith("[") && part.endsWith("]")) {
    const body = part.slice(1, -1);
    const eq = body.indexOf("=");
    if (eq < 0) return body in el.attrs;
    const name = body.slice(0, eq).trim();
    const val = body.slice(eq + 1).trim().replace(/^"|"$/g, "");
    return el.attrs[name] === val;
  }
  return el.tag === part.toLowerCase();
}

function matchesSelector(el: FakeNode, selector: string): boolean {
  return selector.split(",").some((part) => matchesOne(el, part.trim()));
}

function el(tag: string, kids: Array<FakeNode | string> = [], attrs: Record<string, string> = {}): FakeNode {
  return new FakeNode(tag, kids.map((kid) => typeof kid === "string" ? new FakeNode("#text", [], {}, kid) : kid), attrs);
}

type Extracted = { text: string; title: string; url: string; verification?: boolean };
let extractFromPage: () => Extracted;

const g = globalThis as unknown as Record<string, unknown>;
install();

before(async () => {
  ({ extractFromPage } = await import("../src/background.ts"));
});

function runPage(bodyKids: FakeNode[], title = "Example page", href = "https://example.test/page"): Extracted {
  const body = el("body", bodyKids);
  const docRoot = el("#document", [el("html", [body])]);
  const prevDoc = g.document;
  const prevLoc = g.location;
  g.document = {
    title,
    body,
    querySelector: (selector: string) => docRoot.querySelector(selector),
  };
  g.location = { href };
  try {
    return extractFromPage();
  } finally {
    if (prevDoc === undefined) delete g.document;
    else g.document = prevDoc;
    if (prevLoc === undefined) delete g.location;
    else g.location = prevLoc;
  }
}

describe("extractFromPage readable source text", () => {
  test("div-structured layouts do not glue adjacent blocks together", () => {
    const page = runPage([
      el("main", [
        el("div", ["Status: offline"]),
        el("div", ["Recovery complete"]),
        el("section", [el("div", ["Nested line one"]), el("div", ["Nested line two"])]),
      ]),
    ]);
    assert.ok(page.text.includes("Status: offline\n\nRecovery complete"), JSON.stringify(page.text));
    assert.ok(page.text.includes("Nested line one\n\nNested line two"), JSON.stringify(page.text));
    assert.ok(!page.text.includes("offlineRecovery"), page.text);
    assert.ok(!page.text.includes("oneNested"), page.text);
  });

  test("table cells are separated within a row and rows stay on separate lines", () => {
    const page = runPage([
      el("main", [
        el("table", [
          el("tr", [el("td", ["Plan"]), el("td", ["Price"])]),
          el("tr", [el("th", ["Basic"]), el("td", ["$10"])]),
        ]),
      ]),
    ]);
    assert.ok(page.text.includes("Plan\tPrice"), JSON.stringify(page.text));
    assert.ok(page.text.includes("Basic\t$10"), JSON.stringify(page.text));
    assert.ok(!page.text.includes("PlanPrice"), page.text);
    assert.ok(!page.text.includes("Basic$10"), page.text);
  });

  test("drops non-content subtrees, keeps inline phrasing and caps length", () => {
    const longBlock = "word ".repeat(50_000);
    const page = runPage([
      el("main", [
        el("script", ["secretScript()"]),
        el("nav", ["MenuLink"]),
        el("div", ["HiddenText"], { hidden: "" }),
        el("p", [el("span", ["Hello "]), el("strong", ["brave"]), el("span", [" world"])]),
        el("p", [longBlock]),
      ]),
    ]);
    assert.ok(!page.text.includes("secretScript"), "script text leaked");
    assert.ok(!page.text.includes("MenuLink"), "nav text leaked");
    assert.ok(!page.text.includes("HiddenText"), "hidden text leaked");
    assert.ok(page.text.startsWith("Hello brave world"), JSON.stringify(page.text.slice(0, 60)));
    assert.equal(page.text.length, 200_000);
  });

  test("flags verification pages and prefers article root over surrounding chrome", () => {
    const blocked = runPage([el("main", ["Checking…"])], "Just a moment...");
    assert.equal(blocked.verification, true);
    assert.equal(blocked.text, "");

    const page = runPage([
      el("div", ["Outside before"]),
      el("article", [el("p", ["Inside article"])]),
      el("div", ["Outside after"]),
    ]);
    assert.equal(page.text, "Inside article");
    assert.equal(page.title, "Example page");
    assert.equal(page.url, "https://example.test/page");
  });
});
