import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import {
  createRouter,
  normalizeRevealedTokens,
  parseRevealedParam,
  serializeRevealedSet,
  STATIC_ASSET_EXT_RE,
  VALID_STUDY_MODES,
  VALID_READING_LENSES,
  VALID_TOC_AXES,
  VALID_TOPIC_SUBTABS,
} from "../../web/router.js";
import type { ParsedRoute, RouteContext, RouteInput, Router } from "../../web/router.js";

const ORIGIN = "https://shem-mishmuel.slaks.net";

/* --------------------------------------------------------------------------
   Minimal browser fakes (the tsconfig has no DOM lib, so everything is structural)
   -------------------------------------------------------------------------- */

type Listener = (event: unknown) => void;

class FakeEventTarget {
  readonly listeners = new Map<string, Set<Listener>>();

  addEventListener(type: string, fn: Listener): void {
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(fn);
  }

  removeEventListener(type: string, fn: Listener): void {
    this.listeners.get(type)?.delete(fn);
  }

  count(type: string): number {
    return this.listeners.get(type)?.size ?? 0;
  }

  dispatch(type: string, event: unknown): void {
    for (const fn of [...(this.listeners.get(type) ?? [])]) fn(event);
  }
}

interface HistoryCall {
  method: "pushState" | "replaceState";
  url: string;
}

class FakeLocation {
  href: string;
  readonly origin: string;
  readonly protocol: string;

  constructor(href: string) {
    const u = new URL(href);
    this.href = u.href;
    this.origin = u.origin;
    this.protocol = u.protocol;
  }
}

interface NavigateCall {
  url: string;
  options: { history: string; info: unknown };
}

interface FakeNavigateResult {
  committed?: Promise<unknown>;
  finished?: Promise<unknown>;
}

class FakeNavigation extends FakeEventTarget {
  readonly calls: NavigateCall[] = [];
  impl: (url: string) => FakeNavigateResult = () => ({
    committed: Promise.resolve(),
    finished: Promise.resolve(),
  });

  navigate(url: string, options: { history: string; info: unknown }): FakeNavigateResult {
    this.calls.push({ url, options });
    return this.impl(url);
  }
}

class FakeWindow extends FakeEventTarget {
  readonly location: FakeLocation;
  readonly historyCalls: HistoryCall[] = [];
  readonly history: {
    pushState: (s: unknown, t: string, url: string) => void;
    replaceState: (s: unknown, t: string, url: string) => void;
  };
  navigation?: FakeNavigation;

  constructor(href = `${ORIGIN}/`) {
    super();
    this.location = new FakeLocation(href);
    const record = (method: HistoryCall["method"]) => (_s: unknown, _t: string, url: string) => {
      this.historyCalls.push({ method, url });
      this.location.href = new URL(url, this.location.origin).href;
    };
    this.history = { pushState: record("pushState"), replaceState: record("replaceState") };
  }
}

interface FakeAnchor {
  href: string;
  attrs: Record<string, string>;
  hasAttribute(name: string): boolean;
  getAttribute(name: string): string | null;
}

function makeAnchor(href: string, attrs: Record<string, string> = {}): FakeAnchor {
  return {
    href: new URL(href, ORIGIN).href,
    attrs,
    hasAttribute: (name) => Object.hasOwn(attrs, name),
    getAttribute: (name) => attrs[name] ?? null,
  };
}

interface FakeClick {
  defaultPrevented: boolean;
  button: number;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
  target: { closest: (sel: string) => FakeAnchor | null } | null;
  preventDefault: () => void;
}

function makeClick(anchor: FakeAnchor | null, overrides: Partial<FakeClick> = {}): FakeClick {
  const ev: FakeClick = {
    defaultPrevented: false,
    button: 0,
    ctrlKey: false,
    metaKey: false,
    shiftKey: false,
    altKey: false,
    target: { closest: () => anchor },
    preventDefault() {
      ev.defaultPrevented = true;
    },
    ...overrides,
  };
  return ev;
}

const globals = globalThis as unknown as Record<string, unknown>;

function installGlobal(name: string, value: unknown): void {
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
}

function removeGlobal(name: string): void {
  Reflect.deleteProperty(globalThis, name);
}

interface Recorded {
  route: ParsedRoute;
  ctx: RouteContext;
}

function recorder(impl?: (route: ParsedRoute, ctx: RouteContext) => unknown) {
  const calls: Recorded[] = [];
  const handler = (route: ParsedRoute, ctx: RouteContext): unknown => {
    calls.push({ route, ctx });
    return impl?.(route, ctx);
  };
  return { calls, handler };
}

function deferred(): { promise: Promise<void>; resolve: () => void } {
  let resolve!: () => void;
  const promise = new Promise<void>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

/* --------------------------------------------------------------------------
   Revealed-token helpers
   -------------------------------------------------------------------------- */

describe("normalizeRevealedTokens / serializeRevealedSet / parseRevealedParam", () => {
  it("accepts comma strings, arrays, and Sets and emits mavo first then ascending unique numbers", () => {
    assert.deepEqual(normalizeRevealedTokens("10,2,mavo,seg-3,2"), ["mavo", "2", "3", "10"]);
    assert.deepEqual(normalizeRevealedTokens(["seg-5", 1, "mavo"]), ["mavo", "1", "5"]);
    assert.deepEqual(normalizeRevealedTokens(new Set(["seg-2", "seg-1"])), ["1", "2"]);
  });

  it("drops blanks, zero, negatives, decimals, leading zeros, junk, and unsafe integers", () => {
    assert.deepEqual(
      normalizeRevealedTokens(" , 0, -1, 1.5, abc, seg-, seg-0, 007, 9007199254740993, 4 "),
      ["4"],
    );
    assert.deepEqual(normalizeRevealedTokens(null), []);
    assert.deepEqual(normalizeRevealedTokens(""), []);
    assert.deepEqual(normalizeRevealedTokens([null, undefined, ""]), []);
  });

  it("round-trips through serialize and parse with seg- prefixes", () => {
    assert.equal(serializeRevealedSet(new Set(["seg-3", "mavo", "seg-1"])), "mavo,1,3");
    assert.equal(serializeRevealedSet(undefined), "");
    assert.deepEqual([...parseRevealedParam("3,mavo,1")], ["mavo", "seg-1", "seg-3"]);
    assert.deepEqual([...parseRevealedParam(serializeRevealedSet(parseRevealedParam("2,1")))], ["seg-1", "seg-2"]);
  });
});

describe("exported validation constants", () => {
  it("expose the allowed subtabs, study modes, reading lenses, and ToC axes", () => {
    assert.equal(VALID_TOPIC_SUBTABS.size, 12);
    assert.ok(VALID_TOPIC_SUBTABS.has("primers"));
    assert.ok(VALID_TOPIC_SUBTABS.has("dynasty"));
    assert.ok(VALID_TOPIC_SUBTABS.has("river"));
    assert.ok(VALID_TOPIC_SUBTABS.has("node"));
    assert.ok(VALID_STUDY_MODES.has("kinyan"));
    assert.deepEqual([...VALID_READING_LENSES], [0, 1, 2, 3, 4]);
    assert.ok(VALID_TOC_AXES.has("occasions"));
    assert.ok(STATIC_ASSET_EXT_RE.test("/assets/app.JS"));
    assert.ok(!STATIC_ASSET_EXT_RE.test("/maamar/x.y"));
  });

  it("parses and builds /topics/node URLs preserving special characters in node IDs", () => {
    const router = createRouter();
    const specialId = "angle:Amos 5:13#ang-7b5270dc";
    const built = router.buildUrl({
      view: "topics",
      subtab: "node",
      nodeId: specialId,
      fromMaamarId: "chanukah-5671-01",
    });
    assert.ok(built.startsWith("/topics/node?"));
    const parsed = router.parse(`${ORIGIN}${built}`);
    assert.equal(parsed.view, "topics");
    assert.equal(parsed.subtab, "node");
    assert.equal(parsed.nodeId, specialId);
    assert.equal(parsed.fromMaamarId, "chanukah-5671-01");
  });
});

/* --------------------------------------------------------------------------
   parse / buildUrl / isAppUrl — run once with URLPattern and once with the RegExp fallback
   -------------------------------------------------------------------------- */

const savedUrlPattern = globals["URLPattern"];
const matcherModes: readonly { name: string; hasUrlPattern: boolean }[] = [
  ...(typeof savedUrlPattern === "function" ? [{ name: "URLPattern", hasUrlPattern: true }] : []),
  { name: "RegExp fallback", hasUrlPattern: false },
];

for (const mode of matcherModes) {
  describe(`router.parse (${mode.name})`, () => {
    let router: Router;
    let based: Router;

    beforeEach(() => {
      if (!mode.hasUrlPattern) removeGlobal("URLPattern");
      router = createRouter();
      based = createRouter({ basePath: "sm/" });
      if (!mode.hasUrlPattern) installGlobal("URLPattern", savedUrlPattern);
    });

    it("parses the home route with full defaults", () => {
      const r = router.parse("/", ORIGIN);
      assert.deepEqual(r, {
        view: "reader",
        maamarId: null,
        seg: null,
        sub: null,
        footnote: null,
        anchor: null,
        audit: null,
        parallel: null,
        selfref: null,
        kushya: null,
        mode: "elucidated",
        lens: 3,
        revealed: [],
        axis: "parsha",
        q: "",
        subtab: "concepts",
        nodeId: null,
        fromMaamarId: null,
        corpus: "all",
        themeId: null,
        modal: null,
        isUnknownPath: false,
      });
      assert.equal(router.parse(null, ORIGIN).isUnknownPath, false);
      assert.equal(router.parse(new URL(`${ORIGIN}/topics`)).view, "topics");
    });

    it("parses maamar, segment, and sub-segment paths, tolerating a trailing slash", () => {
      assert.equal(router.parse("/maamar/vayeshev-5671-01", ORIGIN).maamarId, "vayeshev-5671-01");
      const seg = router.parse("/maamar/vayeshev-5671-01/3/", ORIGIN);
      assert.equal(seg.seg, 3);
      assert.equal(seg.sub, null);
      const sub = router.parse("/maamar/vayeshev-5671-01/3/2", ORIGIN);
      assert.deepEqual([sub.maamarId, sub.seg, sub.sub, sub.isUnknownPath], ["vayeshev-5671-01", 3, 2, false]);
    });

    it("rejects zero, non-numeric, leading-zero, and extra path segments as unknown", () => {
      for (const p of [
        "/maamar/x/0",
        "/maamar/x/abc",
        "/maamar/x/01",
        "/maamar/x/2/0",
        "/maamar/x/2/abc",
        "/maamar/x/1/2/3",
        "/maamar",
        "/nope",
        "/topics/bogus",
        "/topics/a/b",
      ]) {
        assert.equal(router.parse(p, ORIGIN).isUnknownPath, true, `expected unknown: ${p}`);
      }
    });

    it("decodes percent-encoded Hebrew ids and survives malformed escapes", () => {
      const he = router.parse(`/maamar/${encodeURIComponent("חנוכה-תרע״א")}/1`, ORIGIN);
      assert.equal(he.maamarId, "חנוכה-תרע״א");
      const bad = router.parse("/maamar/%E0%A4%A", ORIGIN);
      assert.equal(bad.isUnknownPath, false);
      assert.equal(bad.maamarId, "%E0%A4%A");
    });

    it("parses topics, sources, and themes views with their sub-paths and q", () => {
      const topics = router.parse("/topics/questions?q=%D7%90", ORIGIN);
      assert.deepEqual([topics.view, topics.subtab, topics.q], ["topics", "questions", "א"]);
      assert.equal(router.parse("/topics?q=%20%20", ORIGIN).q, "");
      assert.equal(router.parse("/topics", ORIGIN).subtab, "concepts");

      const sources = router.parse("/sources/bavli?q=shabbos", ORIGIN);
      assert.deepEqual([sources.view, sources.corpus, sources.q], ["sources", "bavli", "shabbos"]);
      assert.equal(router.parse("/sources", ORIGIN).corpus, "all");

      const theme = router.parse("/themes/light-and-darkness", ORIGIN);
      assert.deepEqual([theme.view, theme.themeId], ["themes", "light-and-darkness"]);
      assert.equal(router.parse("/themes", ORIGIN).themeId, null);
    });

    it("applies drawer precedence footnote > audit > parallel > selfref and scopes anchor to footnote", () => {
      const all = "?footnote=3&anchor=2&audit=a1&parallel=p1&selfref=s1&kushya=k1";
      const r1 = router.parse(`/maamar/x/1${all}`, ORIGIN);
      assert.deepEqual([r1.footnote, r1.anchor, r1.audit, r1.parallel, r1.selfref, r1.kushya], [
        "3",
        2,
        null,
        null,
        null,
        "k1",
      ]);
      const r2 = router.parse("/maamar/x?anchor=2&audit=a1&parallel=p1&selfref=s1", ORIGIN);
      assert.deepEqual([r2.anchor, r2.audit, r2.parallel, r2.selfref], [null, "a1", null, null]);
      const r3 = router.parse("/maamar/x?parallel=p1&selfref=s1", ORIGIN);
      assert.deepEqual([r3.parallel, r3.selfref], ["p1", null]);
      const r4 = router.parse("/maamar/x?selfref=s1&footnote=%20", ORIGIN);
      assert.deepEqual([r4.footnote, r4.selfref], [null, "s1"]);
      assert.equal(router.parse("/maamar/x?footnote=1&anchor=0", ORIGIN).anchor, null);
      assert.equal(router.parse("/maamar/x?footnote=1&anchor=abc", ORIGIN).anchor, null);
    });

    it("validates mode, lens, axis, modal, and revealed query params", () => {
      const ok = router.parse("/maamar/x?mode=kinyan&lens=4&axis=year&modal=provenance&revealed=3,mavo,junk", ORIGIN);
      assert.deepEqual([ok.mode, ok.lens, ok.axis, ok.modal, ok.revealed], ["kinyan", 4, "year", "provenance", ["mavo", "3"]]);
      const pureLegacy = router.parse("/maamar/x?mode=pure", ORIGIN);
      assert.deepEqual([pureLegacy.mode, pureLegacy.lens], ["pure", 0]);
      const lensZero = router.parse("/maamar/x?lens=0", ORIGIN);
      assert.deepEqual([lensZero.mode, lensZero.lens], ["elucidated", 0]);
      const bad = router.parse("/maamar/x?mode=hacker&lens=99&axis=nope&modal=search", ORIGIN);
      assert.deepEqual([bad.mode, bad.lens, bad.axis, bad.modal], ["elucidated", 3, "parsha", null]);
    });

    it("keeps the provenance modal on unknown paths but resets everything else", () => {
      const r = router.parse("/does/not/exist?modal=provenance&footnote=1", ORIGIN);
      assert.equal(r.isUnknownPath, true);
      assert.equal(r.modal, "provenance");
      assert.equal(r.footnote, null);
    });

    it("strips a base path on segment boundaries only", () => {
      assert.equal(based.parse("/sm", ORIGIN).isUnknownPath, false);
      assert.equal(based.parse("/sm/", ORIGIN).isUnknownPath, false);
      assert.equal(based.parse("/sm/maamar/x/2", ORIGIN).seg, 2);
      assert.equal(based.parse("/smx/maamar/x", ORIGIN).isUnknownPath, true);
      assert.equal(based.parse("/maamar/x", ORIGIN).isUnknownPath, true);
    });
  });
}

describe("router.buildUrl", () => {
  const router = createRouter();
  const based = createRouter({ basePath: "/sm///" });

  it("builds the root URL for empty / unknown-view input", () => {
    assert.equal(router.buildUrl(), "/");
    assert.equal(router.buildUrl({ view: "bogus" }), "/");
    assert.equal(based.buildUrl({}), "/sm/");
  });

  it("builds reader paths, dropping sub without a valid seg and invalid indices", () => {
    assert.equal(router.buildUrl({ maamarId: "x", seg: 3, sub: 2 }), "/maamar/x/3/2");
    assert.equal(router.buildUrl({ maamarId: "x", seg: "4" }), "/maamar/x/4");
    assert.equal(router.buildUrl({ maamarId: "x", seg: 0, sub: 2 }), "/maamar/x");
    assert.equal(router.buildUrl({ maamarId: "x", seg: null, sub: 2 }), "/maamar/x");
    assert.equal(router.buildUrl({ maamarId: "x", seg: 2, sub: -1 }), "/maamar/x/2");
    assert.equal(router.buildUrl({ seg: 2 }), "/");
  });

  it("percent-encodes ids containing slashes, spaces, and Hebrew", () => {
    const url = router.buildUrl({ maamarId: "a/b c", seg: 1 });
    assert.equal(url, "/maamar/a%2Fb%20c/1");
    assert.equal(router.parse(url, ORIGIN).maamarId, "a/b c");
    assert.equal(router.buildUrl({ view: "themes", themeId: "אור" }), `/themes/${encodeURIComponent("אור")}`);
  });

  it("serializes only the highest-precedence drawer param and anchor only with a footnote", () => {
    assert.equal(
      router.buildUrl({ maamarId: "x", footnote: 3, anchor: 2, audit: "a", parallel: "p", selfref: "s" }),
      "/maamar/x?footnote=3&anchor=2",
    );
    assert.equal(router.buildUrl({ maamarId: "x", footnote: "3", anchor: 0 }), "/maamar/x?footnote=3");
    assert.equal(router.buildUrl({ maamarId: "x", audit: "a", anchor: 2 }), "/maamar/x?audit=a");
    assert.equal(router.buildUrl({ maamarId: "x", parallel: "p", selfref: "s" }), "/maamar/x?parallel=p");
    assert.equal(router.buildUrl({ maamarId: "x", selfref: "s" }), "/maamar/x?selfref=s");
  });

  it("omits default / invalid mode, axis, blank q, and empty revealed", () => {
    assert.equal(
      router.buildUrl({ maamarId: "x", mode: "elucidated", axis: "parsha", q: "  ", revealed: [] }),
      "/maamar/x",
    );
    assert.equal(router.buildUrl({ maamarId: "x", mode: "bad", axis: "bad" }), "/maamar/x");
    assert.equal(
      router.buildUrl({ maamarId: "x", kushya: "k", mode: "pure", axis: "year", q: "ש", revealed: new Set(["seg-2", "mavo"]) }),
      `/maamar/x?kushya=k&mode=pure&revealed=${encodeURIComponent("mavo,2")}&axis=year&q=${encodeURIComponent("ש")}`,
    );
  });

  it("builds topics / sources / themes URLs and the provenance modal for every view", () => {
    assert.equal(router.buildUrl({ view: "topics" }), "/topics");
    assert.equal(router.buildUrl({ view: "topics", subtab: "concepts", q: "x" }), "/topics?q=x");
    assert.equal(router.buildUrl({ view: "topics", subtab: "lineage" }), "/topics/lineage");
    assert.equal(router.buildUrl({ view: "topics", subtab: "evil" }), "/topics");
    assert.equal(router.buildUrl({ view: "sources", corpus: "all" }), "/sources");
    assert.equal(router.buildUrl({ view: "sources", corpus: "bavli", q: "a b" }), "/sources/bavli?q=a+b");
    assert.equal(router.buildUrl({ view: "themes" }), "/themes");
    for (const view of ["reader", "topics", "sources", "themes"]) {
      assert.match(router.buildUrl({ view, modal: "provenance" }), /[?&]modal=provenance$/);
    }
    assert.equal(router.buildUrl({ view: "topics", modal: "other" }), "/topics");
    assert.equal(based.buildUrl({ view: "topics", subtab: "motifs" }), "/sm/topics/motifs");
  });

  it("round-trips parse(buildUrl(route)) for representative routes", () => {
    const routes: RouteInput[] = [
      { maamarId: "vayeshev-5671-01", seg: 4, sub: 2, footnote: "7", anchor: 3, kushya: "k2", mode: "kinyan", revealed: ["mavo", "4"], axis: "headers", q: "אור" },
      { maamarId: "x", audit: "aud-cit-x-5671-01", modal: "provenance" },
      { view: "topics", subtab: "bridges", q: "גלות" },
      { view: "sources", corpus: "zohar_kabbalah", q: 'זוה"ק' },
      { view: "themes", themeId: "t-1" },
    ];
    for (const route of routes) {
      const parsed = based.parse(based.buildUrl(route), ORIGIN);
      for (const [key, value] of Object.entries(route)) {
        const actual = (parsed as unknown as Record<string, unknown>)[key];
        if (key === "view" || value === undefined) continue;
        assert.deepEqual(actual, key === "seg" || key === "sub" || key === "anchor" ? Number(value) : value, `${key} mismatch`);
      }
      assert.equal(parsed.isUnknownPath, false);
    }
  });
});

describe("router.isAppUrl", () => {
  const router = createRouter();
  const based = createRouter({ basePath: "/sm" });

  it("accepts same-origin app routes and rejects cross-origin, data, and static assets", () => {
    assert.equal(router.isAppUrl("/maamar/x", ORIGIN), true);
    assert.equal(router.isAppUrl(`${ORIGIN}/topics?q=1`, ORIGIN), true);
    assert.equal(router.isAppUrl("/database", ORIGIN), true);
    assert.equal(router.isAppUrl("https://evil.example/maamar/x", ORIGIN), false);
    assert.equal(router.isAppUrl("http://shem-mishmuel.slaks.net/maamar/x", ORIGIN), false);
    assert.equal(router.isAppUrl("/data", ORIGIN), false);
    assert.equal(router.isAppUrl("/data/maamarim/x.json", ORIGIN), false);
    for (const asset of ["/app.js", "/style.CSS", "/favicon.ico", "/font.woff2", "/demos.html", "/x.map"]) {
      assert.equal(router.isAppUrl(asset, ORIGIN), false, asset);
    }
  });

  it("rejects URLs outside the base path and unparseable URLs", () => {
    assert.equal(based.isAppUrl("/sm/maamar/x", ORIGIN), true);
    assert.equal(based.isAppUrl("/maamar/x", ORIGIN), false);
    assert.equal(based.isAppUrl("/sm/data/x", ORIGIN), false);
    assert.equal(router.isAppUrl("http://[::1", ORIGIN), false);
  });
});

/* --------------------------------------------------------------------------
   Runtime navigation — History API fallback
   -------------------------------------------------------------------------- */

describe("router runtime (History API fallback)", () => {
  let win: FakeWindow;
  let doc: FakeEventTarget;

  beforeEach(() => {
    win = new FakeWindow(`${ORIGIN}/maamar/x`);
    doc = new FakeEventTarget();
    installGlobal("window", win);
    installGlobal("document", doc);
  });

  afterEach(() => {
    removeGlobal("window");
    removeGlobal("document");
  });

  it("reports no Navigation API support and reads the current route from location", () => {
    const router = createRouter();
    assert.equal(router.supportsNavigationApi(), false);
    assert.equal(router.getCurrentRoute().maamarId, "x");
  });

  it("pushes / replaces history and invokes the handler with the matching navigation type", async () => {
    const router = createRouter();
    const rec = recorder();
    router.start(rec.handler);

    await router.navigate({ maamarId: "y", seg: 2 });
    await router.navigate("/topics/questions", { replace: true, info: { source: "tab" } });

    assert.deepEqual(win.historyCalls, [
      { method: "pushState", url: "/maamar/y/2" },
      { method: "replaceState", url: "/topics/questions" },
    ]);
    assert.equal(rec.calls.length, 2);
    assert.equal(rec.calls[0]?.ctx.navigationType, "push");
    assert.equal(rec.calls[0].route.seg, 2);
    assert.equal(rec.calls[1]?.ctx.navigationType, "replace");
    assert.deepEqual(rec.calls[1].ctx.info, { source: "tab" });
    assert.equal(rec.calls[1].ctx.url, `${ORIGIN}/topics/questions`);
    assert.equal(win.location.href, `${ORIGIN}/topics/questions`);
    router.stop();
  });

  it("aborts the previous handler's signal when a newer navigation starts (last navigation wins)", async () => {
    const router = createRouter();
    const gates = [deferred(), deferred()];
    const finished: string[] = [];
    let i = 0;
    router.start(async (route, ctx) => {
      const gate = gates[i++];
      await gate?.promise;
      if (!ctx.signal.aborted) finished.push(route.maamarId ?? "");
    });

    const p1 = router.navigate("/maamar/first");
    const p2 = router.navigate("/maamar/second");
    // Resolve out of order: the stale first handler completes last.
    gates[1]?.resolve();
    await p2;
    gates[0]?.resolve();
    await p1;

    assert.deepEqual(finished, ["second"]);
    router.stop();
  });

  it("aborts the in-flight signal on stop() and stops dispatching afterwards", async () => {
    const router = createRouter();
    const signals: AbortSignal[] = [];
    router.start((_route, ctx) => {
      signals.push(ctx.signal);
    });
    await router.navigate("/maamar/a");
    assert.equal(signals[0]?.aborted, false);
    router.stop();
    assert.equal(signals[0].aborted, true);
    assert.equal(win.count("popstate"), 0);
    assert.equal(doc.count("click"), 0);

    await router.navigate("/maamar/b");
    assert.equal(signals.length, 1, "handler must not run after stop()");
    assert.equal(win.location.href, `${ORIGIN}/maamar/b`, "history still updates after stop()");
  });

  it("swallows synchronous throws and async rejections from the handler", async () => {
    const router = createRouter();
    router.start((route) => {
      if (route.maamarId === "sync") throw new Error("sync boom");
      return Promise.reject(new Error("async boom"));
    });
    await assert.doesNotReject(router.navigate("/maamar/sync"));
    await assert.doesNotReject(router.navigate("/maamar/async"));
    router.stop();
  });

  it("dispatches popstate as a traverse of the current location without leaking rejections", async () => {
    const router = createRouter();
    const rec = recorder(() => Promise.reject(new Error("traverse failure")));
    router.start(rec.handler);
    win.location.href = `${ORIGIN}/themes/t1`;
    win.dispatch("popstate", {});
    await new Promise((r) => setImmediate(r));
    assert.equal(rec.calls.length, 1);
    assert.equal(rec.calls[0]?.ctx.navigationType, "traverse");
    assert.equal(rec.calls[0].route.themeId, "t1");
    router.stop();
  });

  it("does not duplicate listeners when start() is called twice and only the latest handler runs", async () => {
    const router = createRouter();
    const first = recorder();
    const second = recorder();
    router.start(first.handler);
    router.start(second.handler);
    assert.equal(win.count("popstate"), 1);
    assert.equal(doc.count("click"), 1);
    await router.navigate("/maamar/z");
    assert.equal(first.calls.length, 0);
    assert.equal(second.calls.length, 1);
    router.stop();
  });

  it("intercepts plain left-clicks on same-origin app links only", async () => {
    const router = createRouter();
    const rec = recorder();
    router.start(rec.handler);

    const appClick = makeClick(makeAnchor("/maamar/clicked/2"));
    doc.dispatch("click", appClick);
    await new Promise((r) => setImmediate(r));
    assert.equal(appClick.defaultPrevented, true);
    assert.equal(rec.calls.at(-1)?.route.maamarId, "clicked");

    const selfClick = makeClick(makeAnchor("/topics", { target: "_self" }));
    doc.dispatch("click", selfClick);
    assert.equal(selfClick.defaultPrevented, true);
    assert.equal(rec.calls.length, 2);
    assert.equal(rec.calls.at(-1)?.route.view, "topics");

    const ignored: FakeClick[] = [
      makeClick(makeAnchor("/maamar/a"), { defaultPrevented: true }),
      makeClick(makeAnchor("/maamar/a"), { button: 1 }),
      makeClick(makeAnchor("/maamar/a"), { ctrlKey: true }),
      makeClick(makeAnchor("/maamar/a"), { metaKey: true }),
      makeClick(makeAnchor("/maamar/a"), { shiftKey: true }),
      makeClick(makeAnchor("/maamar/a"), { altKey: true }),
      makeClick(makeAnchor("/maamar/a", { target: "_blank" })),
      makeClick(makeAnchor("/maamar/a", { download: "" })),
      makeClick(makeAnchor("https://www.sefaria.org/Genesis.1")),
      makeClick(makeAnchor("/data/maamarim/a.json")),
      makeClick(null),
      makeClick(null, { target: null }),
    ];
    const before = rec.calls.length;
    for (const ev of ignored) {
      const wasPrevented = ev.defaultPrevented;
      doc.dispatch("click", ev);
      assert.equal(ev.defaultPrevented, wasPrevented);
    }
    await new Promise((r) => setImmediate(r));
    assert.equal(rec.calls.length, before, "ignored clicks must not navigate");
    router.stop();
  });

  it("skips scroll-sync and search-input navigations that target the current URL", async () => {
    const router = createRouter();
    const rec = recorder();
    router.start(rec.handler);
    await router.navigate("/maamar/x", { info: { source: "scroll-sync" } });
    await router.navigate("/maamar/x", { info: { source: "search-input" } });
    assert.equal(rec.calls.length, 0);
    assert.equal(win.historyCalls.length, 0);
    await router.navigate("/maamar/x", { info: { source: "reveal" } });
    assert.equal(rec.calls.length, 1);
    await router.navigate("/maamar/x/2", { info: { source: "scroll-sync" } });
    assert.equal(rec.calls.length, 2);
    router.stop();
  });

  it("treats file: pages as lacking Navigation API support", () => {
    installGlobal("window", Object.assign(new FakeWindow("file:///C:/index.html"), { navigation: new FakeNavigation() }));
    assert.equal(createRouter().supportsNavigationApi(), false);
  });
});

describe("router runtime without a window (SSR / Node)", () => {
  it("navigate() resolves and getCurrentRoute() returns home", async () => {
    assert.equal(globals["window"], undefined);
    const router = createRouter();
    router.start(() => undefined);
    await assert.doesNotReject(router.navigate("/maamar/x"));
    assert.equal(router.getCurrentRoute().maamarId, null);
    assert.equal(router.supportsNavigationApi(), false);
    router.stop();
  });
});

/* --------------------------------------------------------------------------
   Runtime navigation — Navigation API
   -------------------------------------------------------------------------- */

interface InterceptOptions {
  scroll: string;
  focusReset: string;
  handler: () => unknown;
}

interface FakeNavigateEvent {
  canIntercept: boolean;
  hashChange: boolean;
  downloadRequest: string | null;
  formData: object | null;
  destination: { url: string };
  info: unknown;
  navigationType: string;
  signal: AbortSignal;
  intercepted: InterceptOptions | null;
  intercept: (opts: InterceptOptions) => void;
}

function makeNavigateEvent(path: string, overrides: Partial<FakeNavigateEvent> = {}): FakeNavigateEvent {
  const ev: FakeNavigateEvent = {
    canIntercept: true,
    hashChange: false,
    downloadRequest: null,
    formData: null,
    destination: { url: new URL(path, ORIGIN).href },
    info: undefined,
    navigationType: "push",
    signal: new AbortController().signal,
    intercepted: null,
    intercept(opts) {
      ev.intercepted = opts;
    },
    ...overrides,
  };
  return ev;
}

describe("router runtime (Navigation API)", () => {
  let win: FakeWindow;
  let nav: FakeNavigation;

  beforeEach(() => {
    win = new FakeWindow(`${ORIGIN}/`);
    nav = new FakeNavigation();
    win.navigation = nav;
    installGlobal("window", win);
    installGlobal("document", new FakeEventTarget());
  });

  afterEach(() => {
    removeGlobal("window");
    removeGlobal("document");
  });

  it("intercepts app navigations with manual scroll and runs the handler with the event signal", async () => {
    const router = createRouter();
    const rec = recorder();
    router.start(rec.handler);
    assert.equal(router.supportsNavigationApi(), true);
    assert.equal(nav.count("navigate"), 1);

    const ev = makeNavigateEvent("/maamar/x/5", { navigationType: "traverse", info: { source: "tab" } });
    nav.dispatch("navigate", ev);
    assert.ok(ev.intercepted);
    assert.equal(ev.intercepted.scroll, "manual");
    assert.equal(ev.intercepted.focusReset, "after-transition");
    assert.equal(rec.calls.length, 0, "handler runs lazily inside intercept()");
    await ev.intercepted.handler();
    assert.equal(rec.calls[0]?.route.seg, 5);
    assert.equal(rec.calls[0].ctx.navigationType, "traverse");
    assert.equal(rec.calls[0].ctx.signal, ev.signal);
    router.stop();
    assert.equal(nav.count("navigate"), 0);
  });

  it("preserves focus for scroll-sync, search-input, reveal, and explicit preserveFocus", () => {
    const router = createRouter();
    router.start(() => undefined);
    for (const info of [{ source: "scroll-sync" }, { source: "search-input" }, { source: "reveal" }, { preserveFocus: true }]) {
      const ev = makeNavigateEvent("/maamar/x", { info });
      nav.dispatch("navigate", ev);
      assert.equal(ev.intercepted?.focusReset, "manual", JSON.stringify(info));
    }
    const plain = makeNavigateEvent("/maamar/x", { info: null });
    nav.dispatch("navigate", plain);
    assert.equal(plain.intercepted?.focusReset, "after-transition");
    router.stop();
  });

  it("ignores non-interceptable, hash, download, form, and non-app navigations", () => {
    const router = createRouter();
    router.start(() => undefined);
    const ignored = [
      makeNavigateEvent("/maamar/x", { canIntercept: false }),
      makeNavigateEvent("/maamar/x#seg-2", { hashChange: true }),
      makeNavigateEvent("/maamar/x", { downloadRequest: "file.txt" }),
      makeNavigateEvent("/maamar/x", { formData: {} }),
      makeNavigateEvent("/data/maamarim/x.json"),
      makeNavigateEvent("https://www.sefaria.org/Genesis.1"),
    ];
    for (const ev of ignored) {
      nav.dispatch("navigate", ev);
      assert.equal(ev.intercepted, null, ev.destination.url);
    }
    router.stop();
  });

  it("delegates navigate() to navigation.navigate with push/replace and info", async () => {
    const router = createRouter();
    router.start(() => undefined);
    await router.navigate({ view: "topics", subtab: "motifs" }, { info: { source: "tab" } });
    await router.navigate("/maamar/x?footnote=2#ignored", { replace: true });
    assert.deepEqual(nav.calls, [
      { url: "/topics/motifs", options: { history: "push", info: { source: "tab" } } },
      { url: "/maamar/x?footnote=2", options: { history: "replace", info: null } },
    ]);
    assert.equal(win.historyCalls.length, 0);
    router.stop();
  });

  it("swallows committed / finished rejections from superseded navigations (no unhandled rejections)", async () => {
    const router = createRouter();
    router.start(() => undefined);
    nav.impl = () => ({
      committed: Promise.reject(new Error("AbortError: superseded")),
      finished: Promise.reject(new Error("AbortError: superseded")),
    });
    await assert.doesNotReject(router.navigate("/maamar/a"));
    nav.impl = () => ({});
    await assert.doesNotReject(router.navigate("/maamar/b"));
    router.stop();
  });

  it("falls back to the History API when navigation.navigate throws", async () => {
    const router = createRouter();
    const rec = recorder();
    router.start(rec.handler);
    nav.impl = () => {
      throw new Error("SecurityError");
    };
    await router.navigate("/maamar/fallback/3");
    assert.deepEqual(win.historyCalls, [{ method: "pushState", url: "/maamar/fallback/3" }]);
    assert.equal(rec.calls.length, 1, "the registered handler still renders the fallback navigation");
    assert.equal(rec.calls[0]?.ctx.navigationType, "push");
    assert.equal(rec.calls[0].route.seg, 3);
    router.stop();
  });

  it("uses the History API before start() even when the Navigation API exists", async () => {
    const router = createRouter();
    await router.navigate("/topics");
    assert.equal(nav.calls.length, 0);
    assert.deepEqual(win.historyCalls, [{ method: "pushState", url: "/topics" }]);
  });
});
