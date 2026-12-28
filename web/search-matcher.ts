/**
 * Unified Hebrew/Aramaic Sefer, Topic, and Citation Search Matcher for Frontend UI.
 *
 * Consumes the exact shared `web/matching-lexicon.json` source of truth used by Python
 * `scripts/smlib/`, providing identical nikud/maqaf normalization, final-letter folding,
 * plene/defective (vav/yod) skeleton matching, Aramaic-Hebrew equivalence, Piotrkow/acronym
 * expansion, Sefer alias expansion, and topic synonym matching across:
 *   - Table of Contents filter
 *   - Topics Explorer (all 5 subtabs + merged `aliases_he`)
 *   - Sources Index filter
 *   - Full-Text Search modal (with exact raw-offset `<mark>` spans)
 */

import lexicon from "./matching-lexicon.json" with { type: "json" };

export type SearchDomain = "all" | "sefer" | "sources" | "toc" | "topic";

export interface NormSearchOptions {
  readonly expandAbbr?: boolean;
  readonly normalizeDivine?: boolean;
  readonly foldFinalsOpt?: boolean;
}

export interface DomainOptions {
  readonly domain?: SearchDomain;
}

export interface ExpandedQuery {
  rawLower: string;
  rawQuotesNorm: string;
  normPhrase: string;
  altPhrases: string[];
  /** One equivalence set of normalized surface forms per content token. */
  tokenGroups: Set<string>[];
}

export interface ClientQueryToken {
  readonly raw: string;
  readonly is_acronym: boolean;
  readonly cons: string;
  readonly skel: string;
  readonly expanded_cons: string;
}

export interface FullTextMatch {
  score: number;
  /** Raw (diacritic-bearing) start offset into the source text. */
  matchStart: number;
  /** Raw (diacritic-bearing) exclusive end offset into the source text. */
  matchEnd: number;
}

const NIKUD_CANT_RE = /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/g;
const SEARCH_SEP_RE = /[\u05BE\u05C0\u05C3\u05C6]/g;
const HTML_TAG_RE = /<[^>]+>/g;
const NON_WORD_RE = /[^0-9A-Za-z\u05D0-\u05EA\s"]/g;
const INTERNAL_VAV_YOD_RE = /(?<=[\u05D0-\u05EA])[וי]+(?=[\u05D0-\u05EA])/g;
const WS_RE = /\s+/g;

const FINAL_MAP: Readonly<Record<string, string>> = lexicon.final_letters;
const DIVINE_MAP: Readonly<Record<string, string>> = lexicon.divine_name_tokens;
const PIOTRKOW_MAP: Readonly<Record<string, string>> = lexicon.piotrkow_contractions;
const ABBR_MAP: Readonly<Record<string, string>> = lexicon.search_abbreviations;
const ARAM_MAP: Readonly<Record<string, string>> = lexicon.aramaic_hebrew_equivalents;

const SINGLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.single);
const DOUBLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.double);
const TRIPLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.triple);

function isValidProcliticPrefix(prefix: string): boolean {
  if (prefix.length === 0) return true;
  if (prefix.length === 1) return SINGLE_PROCLITICS.has(prefix);
  if (prefix.length === 2) return DOUBLE_PROCLITICS.has(prefix);
  if (prefix.length === 3) return TRIPLE_PROCLITICS.has(prefix);
  return false;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normQuotes(str: string | null | undefined): string {
  return (str || "").replace(/\u05F4/g, '"').replace(/\u05F3/g, "'");
}

function foldFinals(str: string | null | undefined): string {
  return (str || "").replace(/[ךםןףץ]/g, (ch) => FINAL_MAP[ch] ?? ch);
}

/**
 * Strip Hebrew nikud & cantillation only, keeping maqaf (`\u05BE`), quotes, and raw offsets intact.
 */
export function stripDiacriticsOnly(str: string | null | undefined): string {
  return (str || "").replace(NIKUD_CANT_RE, "");
}

function normBasicChars(str: string | null | undefined): string {
  let s = (str || "")
    .replace(HTML_TAG_RE, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&thinsp;/g, " ");
  s = normQuotes(s);
  s = s.replace(SEARCH_SEP_RE, " ");
  s = s.replace(NIKUD_CANT_RE, "");
  return s;
}

const STOPWORDS: ReadonlySet<string> = new Set(lexicon.stopwords_he.map((w) => normBasicChars(w)));

// Precompile Piotrkow, abbreviation, and divine-name patterns once
const ALL_ABBR_ENTRIES: readonly (readonly [string, string])[] = Object.entries({
  ...PIOTRKOW_MAP,
  ...ABBR_MAP,
}).sort((a, b) => b[0].length - a[0].length);

const ABBR_RE =
  ALL_ABBR_ENTRIES.length > 0
    ? new RegExp(
        `(?:^|(?<=\\s))(${ALL_ABBR_ENTRIES.map(([k]) => escapeRegExp(normQuotes(k))).join("|")})(?=$|[\\s.,;:?!()\\[\\]])`,
        "g",
      )
    : null;
const ABBR_LOOKUP = new Map<string, string>(ALL_ABBR_ENTRIES.map(([k, v]) => [normQuotes(k), v]));

// Bidirectional expansion map (phrase/clean-acronym -> canonical expansion(s))
const REVERSE_ABBR_MAP = new Map<string, Set<string>>();
for (const [abbrRaw, expRaw] of ALL_ABBR_ENTRIES) {
  const cleanA = normQuotes(abbrRaw).replace(/["']/g, "").trim();
  const expNorm = foldFinals(normBasicChars(expRaw).replace(/["']/g, "").trim());
  if (cleanA.length >= 3) {
    let setA = REVERSE_ABBR_MAP.get(cleanA);
    if (!setA) {
      setA = new Set<string>();
      REVERSE_ABBR_MAP.set(cleanA, setA);
    }
    setA.add(expNorm);
  }
  if (expNorm.length >= 4) {
    let setExp = REVERSE_ABBR_MAP.get(expNorm);
    if (!setExp) {
      setExp = new Set<string>();
      REVERSE_ABBR_MAP.set(expNorm, setExp);
    }
    setExp.add(foldFinals(cleanA));
    setExp.add(normQuotes(abbrRaw));
  }
}

const DIVINE_ENTRIES: readonly (readonly [string, string])[] = Object.entries(DIVINE_MAP).sort(
  (a, b) => b[0].length - a[0].length,
);
const DIVINE_RE =
  DIVINE_ENTRIES.length > 0
    ? new RegExp(
        `(?:^|(?<=\\s))(${DIVINE_ENTRIES.map(([k]) => escapeRegExp(normQuotes(k))).join("|")})(?=$|[\\s.,;:?!()\\[\\]])`,
        "g",
      )
    : null;
const DIVINE_LOOKUP = new Map<string, string>(DIVINE_ENTRIES.map(([k, v]) => [normQuotes(k), v]));

/**
 * Normalize Hebrew/English text identically to Python `smlib.hebrew_norm.norm_search_text`:
 * strips nikud, turns maqaf/sof-pasuq into spaces, expands acronyms & Divine-Name tokens,
 * and optionally folds final letters.
 */
export function normSearchHebrew(str: string | null | undefined, opts: NormSearchOptions = {}): string {
  const { expandAbbr = true, normalizeDivine = true, foldFinalsOpt = false } = opts;
  let s = normBasicChars(str);
  if (!s) return "";
  if (expandAbbr && ABBR_RE !== null) {
    s = s.replace(ABBR_RE, (m) => ABBR_LOOKUP.get(m) ?? m);
  }
  if (normalizeDivine && DIVINE_RE !== null) {
    s = s.replace(DIVINE_RE, (m) => DIVINE_LOOKUP.get(m) ?? m);
  }
  s = s.replace(/["']/g, "").replace(NON_WORD_RE, " ").replace(WS_RE, " ").trim().toLowerCase();
  if (foldFinalsOpt) {
    s = foldFinals(s);
  }
  return s;
}

/**
 * Strip internal vav/yod on Hebrew words >= 3 chars while preserving spaces/short words.
 */
export function skeletonVavYod(text: string): string {
  const cons = normSearchHebrew(text, { expandAbbr: false, foldFinalsOpt: true });
  return cons
    .split(" ")
    .map((w) => (w.length >= 3 && /[\u05D0-\u05EA]/.test(w) ? w.replace(INTERNAL_VAV_YOD_RE, "") : w))
    .filter(Boolean)
    .join(" ");
}

interface SeferAliasGroup {
  readonly workKey: string;
  readonly canonicalHe: string;
  readonly shortQuoted: readonly string[];
  readonly normForms: readonly string[];
  readonly skelForms: readonly string[];
}

// Compile Sefer alias groups & Topic synonym groups from shared lexicon
const SEFER_GROUPS: readonly SeferAliasGroup[] = lexicon.sefer_aliases.map((item) => {
  const shortQuoted: string[] = [];
  const normForms = new Set<string>();
  const skelForms = new Set<string>();
  const allTargets = [item.canonical_he, ...item.aliases].filter(Boolean);
  for (const al of allTargets) {
    const qNorm = normQuotes(normBasicChars(al)).toLowerCase().trim();
    const noQ = qNorm.replace(/["'.,;:!?()[\]]+/g, " ").replace(WS_RE, " ").trim();
    const noQJoined = qNorm
      .replace(/["']/g, "")
      .replace(/[.,;:!?()[\]-]+/g, " ")
      .replace(WS_RE, " ")
      .trim();
    if (noQJoined && (noQJoined.length <= 2 || (qNorm.includes('"') && noQJoined.length <= 3))) {
      shortQuoted.push(qNorm);
    }
    if (noQJoined) {
      normForms.add(foldFinals(noQJoined));
      if (/[\u05D0-\u05EA]/.test(noQJoined)) {
        const sk = skeletonVavYod(noQJoined);
        if (sk.length >= 3) skelForms.add(foldFinals(sk));
      }
    }
    if (noQ && noQ !== noQJoined) {
      normForms.add(foldFinals(noQ));
    }
  }
  return {
    workKey: item.work_key,
    canonicalHe: item.canonical_he,
    shortQuoted,
    normForms: Array.from(normForms),
    skelForms: Array.from(skelForms),
  };
});

interface TopicSynonymGroup {
  readonly key: string;
  readonly normTerms: readonly string[];
  readonly skelTerms: readonly string[];
}

const TOPIC_GROUPS: readonly TopicSynonymGroup[] = lexicon.topic_synonym_groups.map((g) => {
  const normTerms = new Set<string>();
  const skelTerms = new Set<string>();
  for (const t of g.terms) {
    const nt = normSearchHebrew(t, { expandAbbr: true, foldFinalsOpt: true });
    if (nt) {
      normTerms.add(nt);
      const sk = skeletonVavYod(nt);
      if (sk.length >= 3) skelTerms.add(sk);
    }
  }
  return {
    key: g.canonical_key,
    normTerms: Array.from(normTerms),
    skelTerms: Array.from(skelTerms),
  };
});

const ARAM_NORM_MAP = new Map<string, string>();
for (const [k, v] of Object.entries(ARAM_MAP)) {
  const nk = foldFinals(normBasicChars(k).replace(/["']/g, "").trim());
  const nv = foldFinals(normBasicChars(v).replace(/["']/g, "").trim());
  if (nk && nv) ARAM_NORM_MAP.set(nk, nv);
}

function skeletonVavYodUnfolded(consText: string): string {
  return (consText || "")
    .split(" ")
    .map((w) => (w.length >= 3 && /[\u05D0-\u05EA]/.test(w) ? w.replace(INTERNAL_VAV_YOD_RE, "") : w))
    .filter(Boolean)
    .join(" ");
}

const CLIENT_TOK_STRIP_RE = /^[.,;:?!()[\]\u2013\u2014-\s]+|[.,;:?!()[\]\u2013\u2014-\s]+$/g;
const CLIENT_DIVINE_STANDALONE_RE =
  /(?<![\u05D0-\u05EA"'])((?:ו[בכלמש]?|[בכלמש])?)ה'(?![\u05D0-\u05EA"'])/g;

function normHebrewConsUnfolded(str: string): string {
  let s = normBasicChars(str).replace(/''/g, '"');
  if (!s) return "";
  s = s.replace(CLIENT_DIVINE_STANDALONE_RE, "$1יהוה");
  if (DIVINE_RE !== null) {
    s = s.replace(DIVINE_RE, (m) => DIVINE_LOOKUP.get(m) ?? m);
  }
  s = s.replace(/[^\u05D0-\u05EA\s]/g, " ").replace(WS_RE, " ").trim();
  return s;
}

/**
 * Tokenize a client search query preserving acronym identity (`רש"י`) alongside expanded forms.
 * Mirrors Python `smlib.hebrew_norm.norm_client_query` 1-for-1 without mutating `normSearchHebrew` defaults.
 */
export function tokenizeClientQuery(rawText: string | null | undefined): ClientQueryToken[] {
  if (!rawText) return [];
  const cleaned = normBasicChars(rawText).replace(/''/g, '"');
  if (!cleaned.trim()) return [];
  const tokens: ClientQueryToken[] = [];
  for (const rawTok of cleaned.trim().split(WS_RE)) {
    const tok = rawTok.replace(CLIENT_TOK_STRIP_RE, "");
    if (!tok) continue;
    const hasQuote = tok.includes('"') || tok.includes("'");
    const cons = normHebrewConsUnfolded(tok.replace(/["']/g, ""));
    if (!cons) continue;
    const skel = skeletonVavYodUnfolded(cons);
    let expandedCons = "";
    if (hasQuote) {
      let exp = ABBR_LOOKUP.get(tok);
      if (exp === undefined) {
        for (const k of [1, 2, 3] as const) {
          if (tok.length - k >= 3 && isValidProcliticPrefix(tok.slice(0, k))) {
            const subExp = ABBR_LOOKUP.get(tok.slice(k));
            if (subExp !== undefined) {
              exp = `${tok.slice(0, k)}${subExp}`;
              break;
            }
          }
        }
      }
      if (exp !== undefined) {
        expandedCons = normHebrewConsUnfolded(exp);
      }
    }
    tokens.push({
      raw: tok,
      is_acronym: tok.includes('"') && cons.length >= 2,
      cons,
      skel,
      expanded_cons: expandedCons && expandedCons !== cons ? expandedCons : "",
    });
  }
  return tokens;
}

const TOKEN_EQUIV_CACHE_MAX = 4096;
const TOKEN_EQUIV_CACHE = new Map<string, Set<string>>();

function cacheTokenEquiv(key: string, val: Set<string>): Set<string> {
  if (TOKEN_EQUIV_CACHE.size >= TOKEN_EQUIV_CACHE_MAX) {
    const oldest = TOKEN_EQUIV_CACHE.keys().next().value;
    if (oldest !== undefined) {
      TOKEN_EQUIV_CACHE.delete(oldest);
    }
  }
  TOKEN_EQUIV_CACHE.set(key, val);
  return val;
}

function tokenEquivForms(rawTok: string): Set<string> {
  const cached = TOKEN_EQUIV_CACHE.get(rawTok);
  if (cached !== undefined) return cached;

  const out = new Set<string>();
  const n = foldFinals(normSearchHebrew(rawTok, { expandAbbr: false, foldFinalsOpt: true }));
  if (!n) {
    return cacheTokenEquiv(rawTok, out);
  }
  out.add(n);
  if (/^[a-z0-9]+$/.test(n)) {
    return cacheTokenEquiv(rawTok, out);
  }

  const addHebVariants = (w: string): void => {
    if (!w) return;
    out.add(w);
    if (w.length >= 3) {
      out.add(w.replace(INTERNAL_VAV_YOD_RE, ""));
    }
    const ar = ARAM_NORM_MAP.get(w);
    if (ar !== undefined) {
      out.add(ar);
      if (ar.length >= 3) out.add(ar.replace(INTERNAL_VAV_YOD_RE, ""));
    }
  };

  addHebVariants(n);
  let stem = n;
  const firstChar = stem[0];
  if (stem.length >= 5 && TRIPLE_PROCLITICS.has(stem.slice(0, 3))) {
    stem = stem.slice(3);
    addHebVariants(stem);
  } else if (stem.length >= 4 && DOUBLE_PROCLITICS.has(stem.slice(0, 2))) {
    stem = stem.slice(2);
    addHebVariants(stem);
  } else if (stem.length >= 3 && firstChar !== undefined && SINGLE_PROCLITICS.has(firstChar)) {
    stem = stem.slice(1);
    addHebVariants(stem);
  }
  for (const suf of ["יות", "יים", "ות", "ים", "ין", "תא", "ה", "ת"]) {
    const baseLen = suf === "ה" || suf === "ת" ? 4 : 3;
    const fSuf = foldFinals(suf);
    if (stem.length - fSuf.length >= baseLen && stem.endsWith(fSuf)) {
      addHebVariants(stem.slice(0, -fSuf.length));
      break;
    }
  }
  return cacheTokenEquiv(rawTok, out);
}

function tokenBoundaryHit(needle: string, haystack: string): boolean {
  if (!needle || !haystack) return false;
  if (needle === haystack) return true;
  return ` ${haystack} `.includes(` ${needle} `);
}

const EXPAND_QUERY_CACHE_MAX = 64;
const EXPAND_QUERY_CACHE = new Map<string, ExpandedQuery>();

/**
 * Expand a search query using lexicon abbreviations, Sefer aliases, topic synonyms,
 * Aramaic equivalents, and plene/defective skeletons.
 */
export function expandQueryTerms(rawQuery: string, options: DomainOptions = {}): ExpandedQuery {
  const { domain = "all" } = options;
  const raw = (rawQuery || "").trim();
  const cacheKey = `${domain}\0${raw}`;
  const cached = EXPAND_QUERY_CACHE.get(cacheKey);
  if (cached !== undefined) return cached;

  const rawQuotesNorm = normQuotes(normBasicChars(raw)).toLowerCase().trim();
  const normPhrase = normSearchHebrew(raw, { expandAbbr: true, foldFinalsOpt: true });
  const rawNoAbbr = normSearchHebrew(raw, { expandAbbr: false, foldFinalsOpt: true });

  const altPhrases = new Set<string>();
  if (rawNoAbbr && rawNoAbbr !== normPhrase) altPhrases.add(rawNoAbbr);

  // Bidirectional acronym expansions (without quotes, e.g., searching "מהרל" finds "מהר\"ל")
  for (const [k, vals] of REVERSE_ABBR_MAP.entries()) {
    if (tokenBoundaryHit(k, rawNoAbbr) || tokenBoundaryHit(k, normPhrase)) {
      for (const v of vals) {
        if (v) altPhrases.add(v);
      }
    }
  }

  // Sefer alias expansion
  if (domain === "all" || domain === "sefer" || domain === "sources" || domain === "toc") {
    const qSkel = skeletonVavYod(normPhrase);
    for (const grp of SEFER_GROUPS) {
      const hitShort = grp.shortQuoted.some((sq) => tokenBoundaryHit(sq, rawQuotesNorm));
      const hitNorm = grp.normForms.some((nf) => nf.length >= 3 && tokenBoundaryHit(nf, normPhrase));
      const hitSkel = grp.skelForms.some((sf) => sf.length >= 3 && tokenBoundaryHit(sf, qSkel));
      if (hitShort || hitNorm || hitSkel) {
        for (const nf of grp.normForms) altPhrases.add(nf);
        for (const sq of grp.shortQuoted) altPhrases.add(sq);
      }
    }
  }

  // Topic synonym expansion
  if (domain === "all" || domain === "topic" || domain === "toc") {
    const qSkel = skeletonVavYod(normPhrase);
    for (const grp of TOPIC_GROUPS) {
      const hit =
        grp.normTerms.some((nt) => tokenBoundaryHit(nt, normPhrase)) ||
        grp.skelTerms.some((st) => st.length >= 4 && tokenBoundaryHit(st, qSkel));
      if (hit) {
        for (const nt of grp.normTerms) altPhrases.add(nt);
      }
    }
  }

  // Build conjunctive token-equivalence groups for multi-word / cross-inflection queries
  const qTokens = (normPhrase || "").split(" ").filter((w) => w.length >= 2);
  const contentQTokens = qTokens.filter((w) => !STOPWORDS.has(w));
  const effTokens = contentQTokens.length > 0 ? contentQTokens : qTokens;
  const tokenGroups = effTokens.map((tok) => tokenEquivForms(tok));

  const result: ExpandedQuery = {
    rawLower: raw.toLowerCase(),
    rawQuotesNorm,
    normPhrase,
    altPhrases: Array.from(altPhrases).filter(Boolean),
    tokenGroups,
  };
  if (EXPAND_QUERY_CACHE.size >= EXPAND_QUERY_CACHE_MAX) {
    const oldest = EXPAND_QUERY_CACHE.keys().next().value;
    if (oldest !== undefined) {
      EXPAND_QUERY_CACHE.delete(oldest);
    }
  }
  EXPAND_QUERY_CACHE.set(cacheKey, result);
  return result;
}

/**
 * Unified multi-field query matcher across ToC, Topics, and Sources.
 */
export function matchesQuery(
  fields: string | readonly (string | null | undefined)[],
  query: string,
  options: DomainOptions = {},
): boolean {
  const { domain = "all" } = options;
  const qStr = (query || "").trim();
  if (!qStr) return true;
  const fieldList = typeof fields === "string" ? [fields] : fields;
  const joinedRaw = fieldList.filter((f): f is string => Boolean(f)).join(" ");
  if (!joinedRaw) return false;

  const qExp = expandQueryTerms(qStr, { domain });
  const rawHayLower = joinedRaw.toLowerCase();
  if (qExp.rawLower && rawHayLower.includes(qExp.rawLower)) return true;

  const hayQuotesNorm = normQuotes(normBasicChars(joinedRaw)).toLowerCase();
  if (qExp.rawQuotesNorm && hayQuotesNorm.includes(qExp.rawQuotesNorm)) return true;

  const hayNorm = normSearchHebrew(joinedRaw, { expandAbbr: true, foldFinalsOpt: true });
  const hayNoAbbr = normSearchHebrew(joinedRaw, { expandAbbr: false, foldFinalsOpt: true });
  if (qExp.normPhrase && (hayNorm.includes(qExp.normPhrase) || hayNoAbbr.includes(qExp.normPhrase))) {
    return true;
  }

  for (const ap of qExp.altPhrases) {
    if (ap.includes('"') || ap.includes("'") || ap.length <= 3) {
      if (tokenBoundaryHit(ap, hayQuotesNorm) || tokenBoundaryHit(ap, hayNorm)) return true;
    } else if (hayNorm.includes(ap) || hayNoAbbr.includes(ap)) {
      return true;
    }
  }

  // Fallback: all query content token groups appear somewhere across the fields (handles proclitics,
  // final letters, plene/defective vav/yod, construct -ת/-ה, and Aramaic equivalents)
  if (qExp.tokenGroups.length >= 1) {
    const hayFormSet = new Set<string>();
    for (const w of hayNorm.split(" ")) {
      if (!w) continue;
      for (const form of tokenEquivForms(w)) hayFormSet.add(form);
    }
    for (const w of hayNoAbbr.split(" ")) {
      if (!w) continue;
      for (const form of tokenEquivForms(w)) hayFormSet.add(form);
    }
    const allHit = qExp.tokenGroups.every((grp) => {
      for (const f of grp) {
        if (hayFormSet.has(f)) return true;
      }
      return false;
    });
    if (allHit) return true;
  }

  return false;
}

/**
 * Compute a deterministic relevance score (`> 0` on match, `0` on non-match) across ordered
 * priority fields (e.g. `[bookTitleHe, displayRefHe, sefariaRef, snippetHe]`), boosting exact
 * acronym/title/word-boundary matches (such as `רש"י`, `שבת`, `זוהר`) above incidental body hits.
 */
export function scoreQueryMatch(
  fields: string | readonly (string | null | undefined)[],
  query: string,
  options: DomainOptions = {},
): number {
  const { domain = "all" } = options;
  const qStr = (query || "").trim();
  if (!qStr) return 1;
  const rawFields = typeof fields === "string" ? [fields] : fields;
  const fieldList = rawFields.map((f) => f || "");
  if (!matchesQuery(fieldList, qStr, { domain })) return 0;

  const qExp = expandQueryTerms(qStr, { domain });
  const qNoAbbr = normSearchHebrew(qStr, { expandAbbr: false, foldFinalsOpt: true });
  let best = 10;

  for (let i = 0; i < fieldList.length; i++) {
    const rawField = fieldList[i];
    if (!rawField) continue;
    const fieldWeight = Math.max(1, 4 - i); // Primary title/ref fields carry 4x..2x weight
    const fQuotes = normQuotes(normBasicChars(rawField)).toLowerCase().trim();
    const fNoAbbr = normSearchHebrew(rawField, { expandAbbr: false, foldFinalsOpt: true });
    const fNorm = normSearchHebrew(rawField, { expandAbbr: true, foldFinalsOpt: true });

    let fieldScore = 0;
    if (qExp.rawQuotesNorm && fQuotes === qExp.rawQuotesNorm) {
      fieldScore = 100;
    } else if (qNoAbbr && fNoAbbr === qNoAbbr) {
      fieldScore = 95;
    } else if (qExp.rawQuotesNorm && tokenBoundaryHit(qExp.rawQuotesNorm, fQuotes)) {
      fieldScore = fQuotes.startsWith(qExp.rawQuotesNorm) ? 88 : 80;
    } else if (qNoAbbr && tokenBoundaryHit(qNoAbbr, fNoAbbr)) {
      fieldScore = fNoAbbr.startsWith(qNoAbbr) ? 84 : 74;
    } else if (qExp.normPhrase && tokenBoundaryHit(qExp.normPhrase, fNorm)) {
      fieldScore = fNorm.startsWith(qExp.normPhrase) ? 72 : 64;
    } else if (
      qExp.altPhrases.some((ap) => tokenBoundaryHit(ap, fNorm) || tokenBoundaryHit(ap, fQuotes))
    ) {
      fieldScore = 54;
    } else if (
      Boolean(qNoAbbr && fNoAbbr.includes(qNoAbbr)) ||
      Boolean(qExp.normPhrase && fNorm.includes(qExp.normPhrase))
    ) {
      fieldScore = 30;
    }
    if (fieldScore > 0) {
      best = Math.max(best, 10 + fieldScore * fieldWeight);
    }
  }
  return best;
}

/**
 * Normalize raw text while keeping an exact character-index mapping back into `rawStr`
 * so Full-Text Search results highlight the exact matched substring in pointed/maqaf text.
 */
function buildMappedNormText(
  rawStr: string,
  { foldFinalsOpt = true }: { readonly foldFinalsOpt?: boolean } = {},
): { norm: string; toRawIdx: number[] } {
  const raw = rawStr || "";
  const outChars: string[] = [];
  const toRawIdx: number[] = [];
  let prevSpace = true;

  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (ch === undefined) continue;
    // Skip nikud/cantillation marks
    if (
      (ch >= "\u0591" && ch <= "\u05BD") ||
      ch === "\u05BF" ||
      ch === "\u05C1" ||
      ch === "\u05C2" ||
      ch === "\u05C4" ||
      ch === "\u05C5" ||
      ch === "\u05C7"
    ) {
      continue;
    }
    // Skip quotes (`"`, `'`, gershayim `\u05F4`, geresh `\u05F3`) inside acronyms (`מהר"ל` -> `מהרל`)
    if (ch === '"' || ch === "'" || ch === "\u05F4" || ch === "\u05F3") {
      continue;
    }
    // Map maqaf/paseq/sof-pasuq/punctuation to collapsed single space
    const isWordChar =
      (ch >= "\u05D0" && ch <= "\u05EA") ||
      (ch >= "0" && ch <= "9") ||
      (ch >= "A" && ch <= "Z") ||
      (ch >= "a" && ch <= "z");
    if (!isWordChar) {
      if (!prevSpace && outChars.length > 0) {
        outChars.push(" ");
        toRawIdx.push(i);
        prevSpace = true;
      }
      continue;
    }
    prevSpace = false;
    let mapped = ch.toLowerCase();
    if (foldFinalsOpt) {
      mapped = FINAL_MAP[mapped] ?? mapped;
    }
    outChars.push(mapped);
    toRawIdx.push(i);
  }
  while (outChars.length > 0 && outChars[outChars.length - 1] === " ") {
    outChars.pop();
    toRawIdx.pop();
  }
  return { norm: outChars.join(""), toRawIdx };
}

function extendEndOverMarks(raw: string, rawIdx: number): number {
  let end = rawIdx + 1;
  while (end < raw.length) {
    const c = raw[end];
    if (
      c !== undefined &&
      ((c >= "\u0591" && c <= "\u05BD") ||
        c === "\u05BF" ||
        c === "\u05C1" ||
        c === "\u05C2" ||
        c === "\u05C4" ||
        c === "\u05C5" ||
        c === "\u05C7" ||
        c === "\u05F3" ||
        c === "\u05F4" ||
        c === '"' ||
        c === "'")
    ) {
      end++;
    } else {
      break;
    }
  }
  return end;
}

interface NormPhraseHit {
  readonly idx: number;
  readonly exactWord: boolean;
  readonly procliticSpan: boolean;
}

/**
 * Full-Text Search scorer & raw-offset span finder for segment bodies.
 * Returns `{ score, matchStart, matchEnd }` or `null`.
 */
export function findFullTextMatch(sourceRaw: string, rawQuery: string): FullTextMatch | null {
  const raw = sourceRaw || "";
  const qStr = (rawQuery || "").trim();
  if (!raw || qStr.length < 2) return null;

  const qExp = expandQueryTerms(qStr, { domain: "all" });
  const { norm, toRawIdx } = buildMappedNormText(raw, { foldFinalsOpt: true });
  if (!norm) return null;

  // 1. Exact or normalized phrase match (ignoring nikud, maqaf, acronym quotes, final-letter shifts)
  const cleanPhrase = normSearchHebrew(qStr, { expandAbbr: false, foldFinalsOpt: true });
  const directCandidates = [
    cleanPhrase,
    qExp.normPhrase,
    ...qExp.altPhrases.map((a) => normSearchHebrew(a, { expandAbbr: false, foldFinalsOpt: true })),
  ].filter((p) => p.length >= 2);

  const findBestNormPhraseIdx = (hay: string, needle: string): NormPhraseHit | null => {
    const isShort = !needle.includes(" ") && needle.length <= 3;
    let fallbackSubIdx = -1;
    let procliticIdx = -1;
    let searchFrom = 0;
    while (searchFrom <= hay.length - needle.length) {
      const idx = hay.indexOf(needle, searchFrom);
      if (idx < 0) break;
      const endIdx = idx + needle.length;
      const leftBoundary = idx === 0 || hay[idx - 1] === " ";
      const rightBoundary = endIdx === hay.length || hay[endIdx] === " ";
      if (leftBoundary && rightBoundary) {
        return { idx, exactWord: true, procliticSpan: false };
      }
      // Valid 1- or 2-letter Hebrew proclitic prefix before a word-ending hit (e.g. `הנר`, `ובנר` for `נר`)
      if (!leftBoundary && rightBoundary) {
        const wordStart = hay.lastIndexOf(" ", idx - 1) + 1;
        const prefix = hay.slice(wordStart, idx);
        if (
          (prefix.length === 1 && SINGLE_PROCLITICS.has(prefix)) ||
          (prefix.length === 2 && DOUBLE_PROCLITICS.has(prefix))
        ) {
          if (procliticIdx < 0) procliticIdx = wordStart;
        }
      }
      if (!isShort && fallbackSubIdx < 0) {
        fallbackSubIdx = idx;
      }
      searchFrom = idx + 1;
    }
    if (procliticIdx >= 0) return { idx: procliticIdx, exactWord: false, procliticSpan: true };
    if (fallbackSubIdx >= 0) return { idx: fallbackSubIdx, exactWord: false, procliticSpan: false };
    return null;
  };

  for (let i = 0; i < directCandidates.length; i++) {
    const needle = directCandidates[i];
    if (needle === undefined) continue;
    const found = findBestNormPhraseIdx(norm, needle);
    if (found !== null) {
      const idx = found.idx;
      const spanEndNorm = found.procliticSpan
        ? (() => {
            const nextSpace = norm.indexOf(" ", idx);
            return nextSpace < 0 ? norm.length - 1 : nextSpace - 1;
          })()
        : Math.min(toRawIdx.length - 1, idx + needle.length - 1);
      const startRaw = toRawIdx[idx] ?? 0;
      const endRaw = extendEndOverMarks(raw, toRawIdx[spanEndNorm] ?? startRaw);
      const baseScore = i === 0 ? 1.0 : 0.94;
      const score = found.exactWord ? baseScore : Number((baseScore - 0.03).toFixed(2));
      return { score, matchStart: startRaw, matchEnd: endRaw };
    }
  }

  // 2. Token-window alignment using skeleton, proclitics, acronyms, Divine names, and Aramaic equivalents
  if (qExp.tokenGroups.length === 0) return null;
  const tokMatches: { start: number; end: number; matchedGroups: number[] }[] = [];
  const rawWordRe = /\S+/g;
  let wm: RegExpExecArray | null;
  while ((wm = rawWordRe.exec(raw)) !== null) {
    const wRaw = wm[0];
    const wNormExpanded = normSearchHebrew(wRaw, { expandAbbr: true, foldFinalsOpt: true });
    const wNormBare = normSearchHebrew(wRaw, { expandAbbr: false, foldFinalsOpt: true });
    const forms = new Set<string>();
    for (const part of `${wNormExpanded} ${wNormBare}`.split(" ")) {
      if (!part) continue;
      for (const f of tokenEquivForms(part)) forms.add(f);
    }
    const matchedGroups: number[] = [];
    for (let gi = 0; gi < qExp.tokenGroups.length; gi++) {
      const grp = qExp.tokenGroups[gi];
      if (!grp) continue;
      for (const f of grp) {
        if (forms.has(f)) {
          matchedGroups.push(gi);
          break;
        }
      }
    }
    tokMatches.push({
      start: wm.index,
      end: wm.index + wRaw.length,
      matchedGroups,
    });
  }

  const nGroups = qExp.tokenGroups.length;
  // Special case: single-token query -> first matching word
  if (nGroups === 1) {
    const first = tokMatches.find((t) => t.matchedGroups.includes(0));
    if (!first) return null;
    return { score: 0.86, matchStart: first.start, matchEnd: first.end };
  }

  // Multi-word query: find tightest sliding window covering all query groups
  const maxWindowToks = Math.max(12, nGroups * 5);
  const counts = new Int32Array(nGroups);
  let covered = 0;
  let left = 0;
  let bestSpan: { left: number; right: number; spanLen: number } | null = null;

  for (let right = 0; right < tokMatches.length; right++) {
    const rightTok = tokMatches[right];
    if (!rightTok) continue;
    for (const gi of rightTok.matchedGroups) {
      if ((counts[gi] ?? 0) === 0) covered++;
      counts[gi] = (counts[gi] ?? 0) + 1;
    }
    while (covered === nGroups && left <= right) {
      const spanLen = right - left + 1;
      if (spanLen <= maxWindowToks && (!bestSpan || spanLen < bestSpan.spanLen)) {
        bestSpan = { left, right, spanLen };
      }
      const leftTok = tokMatches[left];
      if (leftTok) {
        for (const gi of leftTok.matchedGroups) {
          const nextCount = (counts[gi] ?? 1) - 1;
          counts[gi] = nextCount;
          if (nextCount === 0) covered--;
        }
      }
      left++;
    }
  }

  if (!bestSpan) return null;
  const startRaw = tokMatches[bestSpan.left]?.start ?? 0;
  // If compact contiguous/near-contiguous span, highlight entire span; else highlight anchor window
  const endRaw =
    bestSpan.spanLen <= nGroups + 4
      ? (tokMatches[bestSpan.right]?.end ?? startRaw)
      : (tokMatches[bestSpan.left]?.end ?? startRaw);
  const gapPenalty = Math.max(0, bestSpan.spanLen - nGroups) * 0.01;
  return {
    score: Math.max(0.7, Number((0.89 - gapPenalty).toFixed(3))),
    matchStart: startRaw,
    matchEnd: endRaw,
  };
}
