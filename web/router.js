/**
 * Client-side Path Router for Shem MiShmuel
 * Powered by the modern Navigation API (`window.navigation`) and `URLPattern`,
 * with a transparent History API (`pushState`/`popstate`) + RegExp fallback.
 */

export const VALID_TOPIC_SUBTABS = new Set([
  "concepts",
  "primers",
  "questions",
  "bridges",
  "meshalim",
  "lineage",
  "dynasty",
  "expounders",
  "motifs",
  "graph",
  "river",
  "node",
]);
export const VALID_STUDY_MODES = new Set(["elucidated", "pure", "kinyan"]);
export const VALID_READING_LENSES = new Set([0, 1, 2, 3, 4]);
export const VALID_TOC_AXES = new Set(["parsha", "year", "occasions", "headers"]);

export const STATIC_ASSET_EXT_RE =
  /\.(?:js|mjs|css|json|svg|ico|png|jpe?g|webp|webmanifest|html?|txt|xml|map|woff2?)$/i;

const POSITIVE_INT_RE = /^[1-9]\d*$/;
const SIMPLE_QUERY_VAL_RE = /^[A-Za-z0-9_.:-]+$/;

function safeDecode(segment) {
  if (typeof segment !== "string") return "";
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function parsePositiveInt(raw) {
  const s = String(raw ?? "").trim();
  if (!POSITIVE_INT_RE.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) && n >= 1 ? n : null;
}

function parseReadingLens(raw, fallbackMode = "elucidated") {
  if (raw !== null && raw !== undefined) {
    const s = String(raw).trim();
    if (/^[0-4]$/.test(s)) {
      return Number(s);
    }
  }
  return fallbackMode === "pure" ? 0 : 3;
}

export function normalizeRevealedTokens(input) {
  if (!input) return [];
  const rawItems =
    typeof input === "string"
      ? input.split(",")
      : input instanceof Set || Array.isArray(input)
      ? Array.from(input)
      : [];

  let hasMavo = false;
  const segNums = new Set();
  for (const raw of rawItems) {
    const token = String(raw ?? "").trim();
    if (!token) continue;
    if (token === "mavo") {
      hasMavo = true;
      continue;
    }
    const numStr = token.startsWith("seg-") ? token.slice(4) : token;
    const n = parsePositiveInt(numStr);
    if (n !== null) {
      segNums.add(n);
    }
  }

  const out = [];
  if (hasMavo) out.push("mavo");
  for (const n of Array.from(segNums).sort((a, b) => a - b)) {
    out.push(String(n));
  }
  return out;
}

export function serializeRevealedSet(revealedInput) {
  return normalizeRevealedTokens(revealedInput).join(",");
}

export function parseRevealedParam(raw) {
  const out = new Set();
  for (const tok of normalizeRevealedTokens(raw)) {
    out.add(tok === "mavo" ? "mavo" : `seg-${tok}`);
  }
  return out;
}

function normalizeBasePath(basePath) {
  if (!basePath || basePath === "/") return "";
  const withLeading = basePath.startsWith("/") ? basePath : `/${basePath}`;
  return withLeading.replace(/\/+$/, "");
}

function normalizeRelPathname(pathname) {
  let clean = pathname || "/";
  if (!clean.startsWith("/")) clean = `/${clean}`;
  if (clean.length > 1) clean = clean.replace(/\/+$/, "");
  return clean || "/";
}

function buildRouteMatchers() {
  const defs = [
    { name: "home", pattern: "/", regex: /^\/$/ },
    {
      name: "maamar_sub",
      pattern: "/maamar/:maamarId/:seg/:sub",
      regex: /^\/maamar\/([^/]+)\/([^/]+)\/([^/]+)$/,
      groups: ["maamarId", "seg", "sub"],
    },
    {
      name: "maamar_seg",
      pattern: "/maamar/:maamarId/:seg",
      regex: /^\/maamar\/([^/]+)\/([^/]+)$/,
      groups: ["maamarId", "seg"],
    },
    {
      name: "maamar",
      pattern: "/maamar/:maamarId",
      regex: /^\/maamar\/([^/]+)$/,
      groups: ["maamarId"],
    },
    {
      name: "topics_subtab",
      pattern: "/topics/:subtab",
      regex: /^\/topics\/([^/]+)$/,
      groups: ["subtab"],
    },
    { name: "topics", pattern: "/topics", regex: /^\/topics$/ },
    {
      name: "sources_corpus",
      pattern: "/sources/:corpus",
      regex: /^\/sources\/([^/]+)$/,
      groups: ["corpus"],
    },
    { name: "sources", pattern: "/sources", regex: /^\/sources$/ },
    {
      name: "themes_item",
      pattern: "/themes/:themeId",
      regex: /^\/themes\/([^/]+)$/,
      groups: ["themeId"],
    },
    { name: "themes", pattern: "/themes", regex: /^\/themes$/ },
  ];

  const HasUrlPattern = typeof globalThis.URLPattern === "function";
  return defs.map((d) => {
    const up = HasUrlPattern ? new globalThis.URLPattern({ pathname: d.pattern }) : null;
    return {
      name: d.name,
      exec(pathname) {
        if (up) {
          const res = up.exec({ pathname });
          return res ? res.pathname.groups || {} : null;
        }
        const m = d.regex.exec(pathname);
        if (!m) return null;
        const groups = {};
        (d.groups || []).forEach((g, idx) => {
          groups[g] = m[idx + 1];
        });
        return groups;
      },
    };
  });
}

export function createRouter({ basePath = "" } = {}) {
  const normBase = normalizeBasePath(basePath);
  const matchers = buildRouteMatchers();

  let started = false;
  let routeHandler = null;
  let navigateListener = null;
  let popstateListener = null;
  let clickListener = null;
  let fallbackController = null;

  function supportsNavigationApi() {
    return (
      typeof window !== "undefined" &&
      typeof window.navigation?.navigate === "function" &&
      typeof window.navigation?.addEventListener === "function" &&
      window.location?.protocol !== "file:"
    );
  }

  function stripBase(pathname) {
    const full = pathname || "/";
    if (!normBase) return normalizeRelPathname(full);
    if (full === normBase || full === `${normBase}/`) return "/";
    if (full.startsWith(`${normBase}/`)) {
      return normalizeRelPathname(full.slice(normBase.length));
    }
    return null;
  }

  function isAppUrl(rawUrl, origin = typeof window !== "undefined" ? window.location.origin : "https://shem-mishmuel.slaks.net") {
    try {
      const url = new URL(rawUrl, origin);
      if (url.origin !== origin) return false;
      const rel = stripBase(url.pathname);
      if (rel === null) return false;
      if (rel === "/data" || rel.startsWith("/data/")) return false;
      if (STATIC_ASSET_EXT_RE.test(rel)) return false;
      return true;
    } catch {
      return false;
    }
  }

  function parse(urlOrPath, origin = typeof window !== "undefined" ? window.location.origin : "https://shem-mishmuel.slaks.net") {
    const url = urlOrPath instanceof URL ? urlOrPath : new URL(String(urlOrPath || "/"), origin);
    const params = url.searchParams;
    const relPath = stripBase(url.pathname);

    const modalParam = params.get("modal");
    const modal = modalParam === "provenance" ? "provenance" : null;
    const rawQ = params.get("q");
    const q = rawQ && rawQ.trim() !== "" ? rawQ : "";

    const baseRoute = {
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
      modal,
      isUnknownPath: false,
    };

    if (relPath === null) {
      return { ...baseRoute, isUnknownPath: true };
    }

    let matchedName = null;
    let matchedGroups = null;
    for (const m of matchers) {
      const g = m.exec(relPath);
      if (!g) continue;
      if (m.name === "maamar_sub") {
        const s = parsePositiveInt(safeDecode(g.seg));
        const sub = parsePositiveInt(safeDecode(g.sub));
        if (s === null || sub === null) continue;
      } else if (m.name === "maamar_seg") {
        const s = parsePositiveInt(safeDecode(g.seg));
        if (s === null) continue;
      } else if (m.name === "topics_subtab") {
        const st = safeDecode(g.subtab);
        if (!VALID_TOPIC_SUBTABS.has(st)) continue;
      }
      matchedName = m.name;
      matchedGroups = g;
      break;
    }

    if (!matchedName) {
      return { ...baseRoute, isUnknownPath: true };
    }

    if (matchedName === "topics" || matchedName === "topics_subtab") {
      const subtab = matchedName === "topics_subtab" ? safeDecode(matchedGroups.subtab) : "concepts";
      const rawNodeId = params.get("id")?.trim() || "";
      const rawFrom = params.get("from")?.trim() || "";
      return {
        ...baseRoute,
        view: "topics",
        subtab,
        nodeId: subtab === "node" && rawNodeId ? rawNodeId : null,
        fromMaamarId: subtab === "node" && rawFrom ? rawFrom : null,
        q,
      };
    }

    if (matchedName === "sources" || matchedName === "sources_corpus") {
      const corpus =
        matchedName === "sources_corpus" ? safeDecode(matchedGroups.corpus) || "all" : "all";
      return {
        ...baseRoute,
        view: "sources",
        corpus,
        q,
      };
    }

    if (matchedName === "themes" || matchedName === "themes_item") {
      const themeId =
        matchedName === "themes_item" ? safeDecode(matchedGroups.themeId) || null : null;
      return {
        ...baseRoute,
        view: "themes",
        themeId,
      };
    }

    // Reader routes ("home", "maamar", "maamar_seg", "maamar_sub")
    const maamarId = matchedGroups?.maamarId ? safeDecode(matchedGroups.maamarId) : null;
    const seg = matchedGroups?.seg ? parsePositiveInt(safeDecode(matchedGroups.seg)) : null;
    const sub = matchedGroups?.sub ? parsePositiveInt(safeDecode(matchedGroups.sub)) : null;

    const rawFootnote = params.get("footnote")?.trim() || "";
    const rawAudit = params.get("audit")?.trim() || "";
    const rawParallel = params.get("parallel")?.trim() || "";
    const rawSelfref = params.get("selfref")?.trim() || "";
    const footnote = rawFootnote || null;
    const anchor = footnote ? parsePositiveInt(params.get("anchor")) : null;
    const audit = footnote ? null : rawAudit || null;
    const parallel = footnote || audit ? null : rawParallel || null;
    const selfref = footnote || audit || parallel ? null : rawSelfref || null;
    const kushya = params.get("kushya")?.trim() || null;

    const rawMode = params.get("mode")?.trim() || "elucidated";
    const mode = VALID_STUDY_MODES.has(rawMode) ? rawMode : "elucidated";
    const lens = parseReadingLens(params.get("lens"), mode);

    const revealed = normalizeRevealedTokens(params.get("revealed") || "");

    const rawAxis = params.get("axis")?.trim() || "parsha";
    const axis = VALID_TOC_AXES.has(rawAxis) ? rawAxis : "parsha";

    return {
      ...baseRoute,
      view: "reader",
      maamarId,
      seg,
      sub,
      footnote,
      anchor,
      audit,
      parallel,
      selfref,
      kushya,
      mode,
      lens,
      revealed,
      axis,
      q,
    };
  }

  function hasNonEmptyRevealed(revealed) {
    if (!revealed) return false;
    if (typeof revealed === "string") return revealed.trim() !== "";
    if (Array.isArray(revealed)) return revealed.length > 0;
    if (revealed instanceof Set) return revealed.size > 0;
    return true;
  }

  function buildUrl(route = {}) {
    const view =
      route.view === "topics" || route.view === "sources" || route.view === "themes"
        ? route.view
        : "reader";

    let pathname = "/";
    const hasQ = typeof route.q === "string" && route.q.trim() !== "";
    const hasModal = route.modal === "provenance";

    if (view === "topics") {
      const subtab = VALID_TOPIC_SUBTABS.has(route.subtab) ? route.subtab : "concepts";
      pathname = subtab === "concepts" ? "/topics" : `/topics/${encodeURIComponent(subtab)}`;
      const hasNodeId = subtab === "node" && typeof route.nodeId === "string" && route.nodeId.trim() !== "";
      const hasFrom = subtab === "node" && typeof route.fromMaamarId === "string" && route.fromMaamarId.trim() !== "";
      if (!hasQ && !hasModal && !hasNodeId && !hasFrom) {
        return `${normBase}${pathname}` || "/";
      }
      const params = new URLSearchParams();
      if (hasNodeId) params.set("id", route.nodeId.trim());
      if (hasFrom) params.set("from", route.fromMaamarId.trim());
      if (hasQ) params.set("q", route.q);
      if (hasModal) params.set("modal", "provenance");
      const search = params.toString();
      const fullPath = `${normBase}${pathname}` || "/";
      return search ? `${fullPath}?${search}` : fullPath;
    }

    if (view === "sources") {
      const corpus = route.corpus && route.corpus !== "all" ? String(route.corpus) : "all";
      pathname = corpus === "all" ? "/sources" : `/sources/${encodeURIComponent(corpus)}`;
      if (!hasQ && !hasModal) {
        return `${normBase}${pathname}` || "/";
      }
      const params = new URLSearchParams();
      if (hasQ) params.set("q", route.q);
      if (hasModal) params.set("modal", "provenance");
      const search = params.toString();
      const fullPath = `${normBase}${pathname}` || "/";
      return search ? `${fullPath}?${search}` : fullPath;
    }

    if (view === "themes") {
      pathname = route.themeId ? `/themes/${encodeURIComponent(route.themeId)}` : "/themes";
      const fullPath = `${normBase}${pathname}` || "/";
      return hasModal ? `${fullPath}?modal=provenance` : fullPath;
    }

    const maamarId = route.maamarId ? String(route.maamarId) : null;
    const seg = parsePositiveInt(route.seg);
    const sub = seg !== null ? parsePositiveInt(route.sub) : null;

    if (maamarId) {
      pathname = `/maamar/${encodeURIComponent(maamarId)}`;
      if (seg !== null) {
        pathname += `/${seg}`;
        if (sub !== null) {
          pathname += `/${sub}`;
        }
      }
    }

    const effectiveMode =
      route.mode && VALID_STUDY_MODES.has(route.mode) ? route.mode : "elucidated";
    const hasMode = effectiveMode !== "elucidated";
    const parsedLens =
      route.lens !== undefined && route.lens !== null
        ? parseReadingLens(route.lens, effectiveMode)
        : effectiveMode === "pure"
        ? 0
        : 3;
    const defaultLensForMode = effectiveMode === "pure" ? 0 : 3;
    const hasLens =
      VALID_READING_LENSES.has(parsedLens) && parsedLens !== defaultLensForMode;
    const hasAxis = Boolean(route.axis && route.axis !== "parsha" && VALID_TOC_AXES.has(route.axis));
    const mayHaveRevealed = hasNonEmptyRevealed(route.revealed);

    if (
      !route.footnote &&
      !route.audit &&
      !route.parallel &&
      !route.selfref &&
      !route.kushya &&
      !hasMode &&
      !hasLens &&
      !mayHaveRevealed &&
      !hasAxis &&
      !hasQ &&
      !hasModal
    ) {
      return `${normBase}${pathname}` || "/";
    }

    if (
      !route.kushya &&
      !hasMode &&
      !hasLens &&
      !mayHaveRevealed &&
      !hasAxis &&
      !hasQ &&
      !hasModal
    ) {
      const baseFull = `${normBase}${pathname}` || "/";
      if (route.footnote) {
        const fn = String(route.footnote);
        if (SIMPLE_QUERY_VAL_RE.test(fn)) {
          const anchorIdx = parsePositiveInt(route.anchor);
          return anchorIdx !== null
            ? `${baseFull}?footnote=${fn}&anchor=${anchorIdx}`
            : `${baseFull}?footnote=${fn}`;
        }
      } else if (route.audit) {
        const audit = String(route.audit);
        if (SIMPLE_QUERY_VAL_RE.test(audit)) {
          return `${baseFull}?audit=${audit}`;
        }
      } else if (route.parallel) {
        const parallel = String(route.parallel);
        if (SIMPLE_QUERY_VAL_RE.test(parallel)) {
          return `${baseFull}?parallel=${parallel}`;
        }
      } else if (route.selfref) {
        const selfref = String(route.selfref);
        if (SIMPLE_QUERY_VAL_RE.test(selfref)) {
          return `${baseFull}?selfref=${selfref}`;
        }
      }
    }

    const params = new URLSearchParams();
    if (route.footnote) {
      params.set("footnote", String(route.footnote));
      const anchorIdx = parsePositiveInt(route.anchor);
      if (anchorIdx !== null) {
        params.set("anchor", String(anchorIdx));
      }
    } else if (route.audit) {
      params.set("audit", String(route.audit));
    } else if (route.parallel) {
      params.set("parallel", String(route.parallel));
    } else if (route.selfref) {
      params.set("selfref", String(route.selfref));
    }
    if (route.kushya) {
      params.set("kushya", String(route.kushya));
    }
    if (hasMode) {
      params.set("mode", effectiveMode);
    }
    if (hasLens) {
      params.set("lens", String(parsedLens));
    }
    if (mayHaveRevealed) {
      const revStr = serializeRevealedSet(route.revealed);
      if (revStr) {
        params.set("revealed", revStr);
      }
    }
    if (hasAxis) {
      params.set("axis", route.axis);
    }
    if (hasQ) {
      params.set("q", route.q);
    }
    if (hasModal) {
      params.set("modal", "provenance");
    }

    const search = params.toString();
    const fullPath = `${normBase}${pathname}` || "/";
    return search ? `${fullPath}?${search}` : fullPath;
  }

  function invokeFallbackRoute(urlStr, navigationType, info = null) {
    if (!routeHandler) return;
    if (fallbackController) {
      fallbackController.abort();
    }
    fallbackController = new AbortController();
    const parsed = parse(urlStr);
    return routeHandler(parsed, {
      navigationType,
      info,
      signal: fallbackController.signal,
      url: urlStr,
    });
  }

  /**
   * Run the fallback route handler and always settle: synchronous throws and async
   * rejections are both swallowed (the executor runs synchronously, so ordering is
   * unchanged). Without this, a rejecting handler during `popstate` surfaced as an
   * unhandled promise rejection.
   */
  function runFallbackRoute(urlStr, navigationType, info = null) {
    return new Promise((resolve) => {
      resolve(invokeFallbackRoute(urlStr, navigationType, info));
    }).catch(() => {});
  }

  function start(onRoute) {
    stop();
    routeHandler = onRoute;
    started = true;

    if (supportsNavigationApi()) {
      navigateListener = (event) => {
        if (
          !event.canIntercept ||
          event.hashChange ||
          event.downloadRequest !== null ||
          event.formData !== null
        ) {
          return;
        }
        if (!isAppUrl(event.destination.url)) return;

        const parsed = parse(event.destination.url);
        const info = event.info || null;
        const preserveFocus = Boolean(
          info?.preserveFocus ||
            info?.source === "scroll-sync" ||
            info?.source === "search-input" ||
            info?.source === "reveal"
        );

        event.intercept({
          scroll: "manual",
          focusReset: preserveFocus ? "manual" : "after-transition",
          handler: () =>
            onRoute(parsed, {
              navigationType: event.navigationType,
              info,
              signal: event.signal,
              url: event.destination.url,
            }),
        });
      };
      window.navigation.addEventListener("navigate", navigateListener);
      return;
    }

    // History API + RegExp fallback for browsers without window.navigation
    if (typeof window !== "undefined") {
      popstateListener = () => {
        void runFallbackRoute(window.location.href, "traverse", null);
      };
      window.addEventListener("popstate", popstateListener);
    }
    if (typeof document !== "undefined") {
      clickListener = (e) => {
        if (
          e.defaultPrevented ||
          e.button !== 0 ||
          e.ctrlKey ||
          e.metaKey ||
          e.shiftKey ||
          e.altKey
        ) {
          return;
        }
        const anchor = e.target?.closest?.("a[href]");
        if (!anchor) return;
        if (anchor.hasAttribute("download")) return;
        const tgt = anchor.getAttribute("target");
        if (tgt && tgt !== "_self") return;
        if (!isAppUrl(anchor.href)) return;
        e.preventDefault();
        navigate(anchor.href, { replace: false });
      };
      document.addEventListener("click", clickListener);
    }
  }

  function stop() {
    if (navigateListener && typeof window !== "undefined" && window.navigation?.removeEventListener) {
      window.navigation.removeEventListener("navigate", navigateListener);
    }
    if (popstateListener && typeof window !== "undefined") {
      window.removeEventListener("popstate", popstateListener);
    }
    if (clickListener && typeof document !== "undefined") {
      document.removeEventListener("click", clickListener);
    }
    if (fallbackController) {
      fallbackController.abort();
      fallbackController = null;
    }
    navigateListener = null;
    popstateListener = null;
    clickListener = null;
    routeHandler = null;
    started = false;
  }

  function navigate(routeOrUrl, { replace = false, info = null } = {}) {
    const href = typeof routeOrUrl === "string" ? routeOrUrl : buildUrl(routeOrUrl);
    if (typeof window === "undefined") {
      return Promise.resolve();
    }
    const targetUrl = new URL(href, window.location.origin);

    if (
      (info?.source === "scroll-sync" || info?.source === "search-input") &&
      targetUrl.href === window.location.href
    ) {
      return Promise.resolve();
    }

    const navTarget = targetUrl.pathname + targetUrl.search;

    if (supportsNavigationApi() && started) {
      try {
        const res = window.navigation.navigate(navTarget, {
          history: replace ? "replace" : "push",
          info,
        });
        res.committed?.catch(() => {});
        const safeFinished = res.finished ? res.finished.catch(() => {}) : Promise.resolve();
        return safeFinished;
      } catch {
        // Fall through to History API if navigate() throws in restricted contexts
      }
    }

    if (window.history) {
      window.history[replace ? "replaceState" : "pushState"](null, "", navTarget);
    }
    // Wrap in a promise executor so a handler that throws synchronously is swallowed exactly
    // like an async rejection (matching the Navigation API path, where `finished` rejects).
    return runFallbackRoute(targetUrl.href, replace ? "replace" : "push", info);
  }

  function getCurrentRoute() {
    if (typeof window === "undefined") return parse("/");
    return parse(window.location.href);
  }

  return {
    parse,
    buildUrl,
    isAppUrl,
    supportsNavigationApi,
    start,
    stop,
    navigate,
    getCurrentRoute,
  };
}
