/**
 * Client-side Mistake Reporting & Collection Store
 * Persisted in localStorage with AI-ready Markdown prompt and JSON export/import.
 * Zero-DOM ES module so it can be unit-tested directly under Node.js.
 */

const STORAGE_KEY = "sm_mistakes_v1";

export const MISTAKE_CATEGORIES = [
  { id: "nikud", labelHe: "ניקוד", labelEn: "Nikud (Vocalization)" },
  { id: "rashei_tevos", labelHe: "ראשי תיבות", labelEn: "Abbreviation (Rashei Tevos)" },
  { id: "citation", labelHe: "מראה מקום / ציטוט", labelEn: "Citation / Source" },
  { id: "typo", labelHe: "טעות דפוס / צ״ל", labelEn: "Typo / Source Text" },
  { id: "gloss", labelHe: "ביאור / כותרת צד", labelEn: "Gloss / Margin Note" },
  { id: "parallel", labelHe: "עיון / הקבלה / מק״א", labelEn: "Parallel / Self-Reference" },
  { id: "punctuation", labelHe: "פיסוק / חלוקה", labelEn: "Punctuation / Split" },
  { id: "other", labelHe: "ממשק / אחר", labelEn: "UI / Other" },
];

export const VALID_MISTAKE_CATEGORY_IDS = new Set(MISTAKE_CATEGORIES.map((c) => c.id));

export function getMistakeCategoryLabel(id, lang = "he") {
  const found = MISTAKE_CATEGORIES.find((c) => c.id === id) || MISTAKE_CATEGORIES[MISTAKE_CATEGORIES.length - 1];
  return lang === "en" ? found.labelEn : found.labelHe;
}

function resolveStorage(storage) {
  if (storage) return storage;
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function readMistakesRaw(storage) {
  const store = resolveStorage(storage);
  if (!store) return [];
  try {
    const raw = store.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeMistakesRaw(list, storage) {
  const store = resolveStorage(storage);
  if (!store) return;
  try {
    store.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // ignore quota / private-mode errors
  }
}

function generateMistakeId() {
  try {
    if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
      return `err-${globalThis.crypto.randomUUID()}`;
    }
  } catch {
    // fall back below
  }
  return `err-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function optTrimmedStr(val) {
  if (val === null || val === undefined) return "";
  return String(val).trim();
}

function optNullableStr(val) {
  const s = optTrimmedStr(val);
  return s || null;
}

function optPositiveInt(val) {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isInteger(n) && n >= 1 ? n : null;
}

function optNonNegInt(val) {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isInteger(n) && n >= 0 ? n : null;
}

function normalizeLocation(loc) {
  const src = loc && typeof loc === "object" && !Array.isArray(loc) ? loc : {};
  return {
    view: optNullableStr(src.view) || "reader",
    urlPath: optNullableStr(src.urlPath),
    maamarId: optNullableStr(src.maamarId),
    maamarHeaderHe: optNullableStr(src.maamarHeaderHe),
    segIndex: optPositiveInt(src.segIndex),
    subIndex: optPositiveInt(src.subIndex),
    targetType: optNullableStr(src.targetType),
    targetId: optNullableStr(src.targetId),
    targetRef: optNullableStr(src.targetRef),
    targetSnippet: optNullableStr(src.targetSnippet),
    containerType: optNullableStr(src.containerType),
    charStart: optNonNegInt(src.charStart),
    charEnd: optNonNegInt(src.charEnd),
    rawCharStart: optNonNegInt(src.rawCharStart),
    rawCharEnd: optNonNegInt(src.rawCharEnd),
    occurrenceIndex: optPositiveInt(src.occurrenceIndex),
    occurrenceTotal: optPositiveInt(src.occurrenceTotal),
    prefix: optNullableStr(src.prefix),
    suffix: optNullableStr(src.suffix),
  };
}

const HEB_DIACRITICS_NO_MAQAF_RE = /[\u0591-\u05BD\u05BF-\u05C7]/;
const WORD_CHAR_RE = /[\u05D0-\u05EAA-Za-z0-9]/;
const SPACE_LIKE_RE = /[\s\u05BE\-\u2013\u2014]/;

function buildNormWithMap(text) {
  const src = String(text || "");
  let norm = "";
  const map = [];
  let prevSpace = true;

  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (HEB_DIACRITICS_NO_MAQAF_RE.test(ch)) continue;
    if (WORD_CHAR_RE.test(ch)) {
      norm += ch;
      map.push(i);
      prevSpace = false;
    } else if (SPACE_LIKE_RE.test(ch)) {
      if (!prevSpace) {
        norm += " ";
        map.push(i);
        prevSpace = true;
      }
    }
  }
  if (norm.endsWith(" ")) {
    norm = norm.slice(0, -1);
    map.pop();
  }
  return { norm, map };
}

function commonSuffixLen(a, b) {
  const max = Math.min(a.length, b.length);
  let k = 0;
  while (k < max && a[a.length - 1 - k] === b[b.length - 1 - k]) {
    k++;
  }
  return k;
}

function commonPrefixLen(a, b) {
  const max = Math.min(a.length, b.length);
  let k = 0;
  while (k < max && a[k] === b[k]) {
    k++;
  }
  return k;
}

export function locateSelectionInSource(
  sourceRaw,
  selectedText,
  { prefix = "", suffix = "", occurrenceIndex = null } = {}
) {
  const rawStr = String(sourceRaw || "");
  if (!rawStr) return null;

  const { norm: normSrc, map } = buildNormWithMap(rawStr);
  const { norm: normSel } = buildNormWithMap(selectedText);
  if (!normSel || !normSrc) return null;

  const matches = [];
  let pos = 0;
  while (pos <= normSrc.length - normSel.length) {
    const idx = normSrc.indexOf(normSel, pos);
    if (idx < 0) break;
    matches.push(idx);
    pos = idx + Math.max(1, normSel.length);
  }
  if (!matches.length) return null;

  let chosenIdx = 0;
  if (matches.length > 1) {
    const normPrefix = buildNormWithMap(prefix).norm;
    const normSuffix = buildNormWithMap(suffix).norm;
    if (normPrefix || normSuffix) {
      let bestScore = -1;
      for (let i = 0; i < matches.length; i++) {
        const start = matches[i];
        const end = start + normSel.length;
        const beforeSlice = normSrc.slice(Math.max(0, start - normPrefix.length - 8), start).trimEnd();
        const afterSlice = normSrc.slice(end, end + normSuffix.length + 8).trimStart();
        const score =
          (normPrefix ? commonSuffixLen(beforeSlice, normPrefix) : 0) +
          (normSuffix ? commonPrefixLen(afterSlice, normSuffix) : 0);
        if (score > bestScore) {
          bestScore = score;
          chosenIdx = i;
        }
      }
      if (bestScore === 0 && occurrenceIndex !== null && occurrenceIndex >= 1 && occurrenceIndex <= matches.length) {
        chosenIdx = occurrenceIndex - 1;
      }
    } else if (occurrenceIndex !== null && occurrenceIndex >= 1 && occurrenceIndex <= matches.length) {
      chosenIdx = occurrenceIndex - 1;
    }
  }

  const normStart = matches[chosenIdx];
  const normEnd = normStart + normSel.length;
  const rawCharStart = map[normStart];
  const rawCharEnd = map[normEnd - 1] + 1;
  return {
    rawCharStart,
    rawCharEnd,
    occurrenceIndex: chosenIdx + 1,
    occurrenceTotal: matches.length,
  };
}

function normalizeMistakeRecord(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const rawCat = optTrimmedStr(raw.category);
  const category = VALID_MISTAKE_CATEGORY_IDS.has(rawCat) ? rawCat : "other";
  const now = new Date().toISOString();
  const createdAt = optNullableStr(raw.createdAt) || now;
  const updatedAt = optNullableStr(raw.updatedAt) || createdAt;
  return {
    id: optNullableStr(raw.id) || generateMistakeId(),
    category,
    selectedText: optTrimmedStr(raw.selectedText),
    context: optTrimmedStr(raw.context),
    location: normalizeLocation(raw.location),
    createdAt,
    updatedAt,
  };
}

export function getMistakes(storage) {
  const rawList = readMistakesRaw(storage);
  const normalized = [];
  for (const item of rawList) {
    const rec = normalizeMistakeRecord(item);
    if (rec) normalized.push(rec);
  }
  return normalized;
}

export function getMistakeCount(storage) {
  return getMistakes(storage).length;
}

export function getSegmentMistakeCount(maamarId, segIndex, storage) {
  const mid = optNullableStr(maamarId);
  const seg = optPositiveInt(segIndex);
  if (!mid || seg === null) return 0;
  let count = 0;
  for (const m of getMistakes(storage)) {
    if (m.location.maamarId === mid && m.location.segIndex === seg) {
      count++;
    }
  }
  return count;
}

export function addMistake({ category, context = "", selectedText = "", location = {} } = {}, storage) {
  const cat = VALID_MISTAKE_CATEGORY_IDS.has(category) ? category : "other";
  const now = new Date().toISOString();
  const record = {
    id: generateMistakeId(),
    category: cat,
    selectedText: optTrimmedStr(selectedText),
    context: optTrimmedStr(context),
    location: normalizeLocation(location),
    createdAt: now,
    updatedAt: now,
  };
  const list = getMistakes(storage);
  list.unshift(record);
  writeMistakesRaw(list, storage);
  return record;
}

export function updateMistake(id, { category, context, selectedText } = {}, storage) {
  const targetId = optNullableStr(id);
  if (!targetId) return null;
  const list = getMistakes(storage);
  const idx = list.findIndex((m) => m.id === targetId);
  if (idx < 0) return null;
  const existing = list[idx];
  const updated = {
    ...existing,
    category: category !== undefined ? (VALID_MISTAKE_CATEGORY_IDS.has(category) ? category : "other") : existing.category,
    selectedText: selectedText !== undefined ? optTrimmedStr(selectedText) : existing.selectedText,
    context: context !== undefined ? optTrimmedStr(context) : existing.context,
    updatedAt: new Date().toISOString(),
  };
  list[idx] = updated;
  writeMistakesRaw(list, storage);
  return updated;
}

export function removeMistake(id, storage) {
  const targetId = optNullableStr(id);
  const list = getMistakes(storage).filter((m) => m.id !== targetId);
  writeMistakesRaw(list, storage);
  return list;
}

export function clearMistakes(storage) {
  writeMistakesRaw([], storage);
}

function escapeInlineCode(text) {
  const s = String(text || "");
  if (!s.includes("`")) return `\`${s}\``;
  let longest = 1;
  for (const match of s.matchAll(/`+/g)) {
    if (match[0].length > longest) longest = match[0].length;
  }
  const fence = "`".repeat(longest + 1);
  const padded = s.startsWith("`") || s.endsWith("`") ? ` ${s} ` : s;
  return `${fence}${padded}${fence}`;
}

export function formatMistakesForPrompt(mistakes) {
  const items = Array.isArray(mistakes) ? mistakes : [];
  if (!items.length) return "";

  const header = `Please fix the following reported mistakes in Shem MiShmuel (${items.length} ${items.length === 1 ? "item" : "items"}):`;
  const protocol = [
    "",
    "Systemic Root-Cause & Process-Audit Protocol:",
    "- Diagnose the generic systemic root cause across pipeline/SQLite/UI layers before fixing individual shards (never apply one-off band-aids).",
    "- Run `uv run python scripts/ingest_user_report.py --audit-process` to quantify all sibling defects across the corpus.",
    "- Brainstorm creative ways to generalize and improve these fixes across the entire corpus, and implement them in `pipeline/` and `scripts/`.",
    "- Look for opportunities to use Adaptive Learning to automatically detect and fix similar mistakes in the future.",
    "- Update `docs/reports/sefaria-improvement-opportunities.md` with any newly uncovered Sefaria/data/taxonomy/missing-work gaps.",
    "- Feed verified patterns into `AdaptiveLearningStore` (`local_db/pipeline_learning.json`) and never-forget canaries (`--verify-canaries`), and keep code/docs commits separate from `data/` commits.",
  ];
  const lines = [header, ...protocol, ""];

  items.forEach((rawItem, idx) => {
    const m = normalizeMistakeRecord(rawItem) || rawItem;
    const loc = m.location || {};
    let locSummary = "";
    if (loc.maamarId) {
      locSummary = `\`${loc.maamarId}\``;
      if (loc.segIndex !== null && loc.segIndex !== undefined) {
        locSummary += ` · Segment ${loc.segIndex}`;
        if (loc.subIndex !== null && loc.subIndex !== undefined) {
          locSummary += `.${loc.subIndex}`;
        }
      }
      if (loc.maamarHeaderHe) {
        locSummary += ` (${loc.maamarHeaderHe})`;
      }
    } else {
      locSummary = `View: \`${loc.view || "reader"}\``;
    }

    lines.push(`${idx + 1}. **[${m.category}]** ${locSummary}`);

    if (loc.urlPath) {
      lines.push(`   - URL: \`${loc.urlPath}\``);
    }
    if (
      loc.targetType ||
      loc.targetId ||
      loc.targetRef ||
      loc.targetSnippet ||
      loc.containerType ||
      (loc.charStart !== null && loc.charStart !== undefined && loc.charEnd !== null && loc.charEnd !== undefined) ||
      (loc.rawCharStart !== null && loc.rawCharStart !== undefined && loc.rawCharEnd !== null && loc.rawCharEnd !== undefined) ||
      (loc.occurrenceIndex !== null && loc.occurrenceIndex !== undefined && loc.occurrenceTotal !== null && loc.occurrenceTotal !== undefined)
    ) {
      const targetParts = [];
      targetParts.push(`\`${loc.targetType || "item"}\``);
      if (loc.containerType) targetParts.push(`container=\`${loc.containerType}\``);
      if (loc.charStart !== null && loc.charStart !== undefined && loc.charEnd !== null && loc.charEnd !== undefined) {
        targetParts.push(`offset=\`${loc.charStart}–${loc.charEnd}\``);
      }
      if (
        loc.rawCharStart !== null &&
        loc.rawCharStart !== undefined &&
        loc.rawCharEnd !== null &&
        loc.rawCharEnd !== undefined
      ) {
        targetParts.push(`raw=\`${loc.rawCharStart}–${loc.rawCharEnd}\``);
      }
      if (
        loc.occurrenceIndex !== null &&
        loc.occurrenceIndex !== undefined &&
        loc.occurrenceTotal !== null &&
        loc.occurrenceTotal !== undefined
      ) {
        targetParts.push(`match=\`${loc.occurrenceIndex}/${loc.occurrenceTotal}\``);
      }
      if (loc.targetId) targetParts.push(`id=\`${loc.targetId}\``);
      if (loc.targetRef) targetParts.push(`ref=\`${loc.targetRef}\``);
      if (loc.targetSnippet) targetParts.push(`current=${JSON.stringify(loc.targetSnippet)}`);
      lines.push(`   - Target: ${targetParts.join(" · ")}`);
    }
    if (m.selectedText) {
      let aroundSuffix = "";
      if (loc.prefix || loc.suffix) {
        const pre = loc.prefix ? `…${loc.prefix}` : "";
        const suf = loc.suffix ? `${loc.suffix}…` : "";
        aroundSuffix = ` (around: ${escapeInlineCode(`${pre}[${m.selectedText}]${suf}`)})`;
      }
      lines.push(`   - Selected text: ${escapeInlineCode(m.selectedText)}${aroundSuffix}`);
    }
    if (m.context) {
      // `[\r\n]+` (not `\r?\n+`) so CRLF blank lines collapse to one space instead of two.
      lines.push(`   - Context: ${m.context.replace(/[\r\n]+/g, " ")}`);
    }
  });

  return lines.join("\n");
}

export function exportMistakesJson(mistakes) {
  const list = (Array.isArray(mistakes) ? mistakes : []).map((m) => normalizeMistakeRecord(m)).filter(Boolean);
  return JSON.stringify(
    {
      version: 1,
      exportedAt: new Date().toISOString(),
      count: list.length,
      mistakes: list,
    },
    null,
    2
  );
}

export function importMistakesJson(rawJson, { merge = true } = {}, storage) {
  let parsed;
  try {
    parsed = JSON.parse(rawJson);
  } catch {
    throw new Error("Invalid mistakes JSON");
  }

  let rawItems = null;
  if (Array.isArray(parsed)) {
    rawItems = parsed;
  } else if (parsed && typeof parsed === "object" && Array.isArray(parsed.mistakes)) {
    rawItems = parsed.mistakes;
  } else {
    throw new Error("Invalid mistakes JSON");
  }

  const incoming = [];
  for (const raw of rawItems) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error("Invalid mistakes JSON");
    }
    const rec = normalizeMistakeRecord(raw);
    if (rec) incoming.push(rec);
  }

  let nextList;
  if (merge) {
    const byId = new Map();
    for (const existing of getMistakes(storage)) {
      byId.set(existing.id, existing);
    }
    for (const item of incoming) {
      byId.set(item.id, item);
    }
    nextList = Array.from(byId.values()).sort((a, b) =>
      String(b.createdAt || "").localeCompare(String(a.createdAt || ""))
    );
  } else {
    nextList = incoming.sort((a, b) =>
      String(b.createdAt || "").localeCompare(String(a.createdAt || ""))
    );
  }

  writeMistakesRaw(nextList, storage);
  return { imported: incoming.length, total: nextList.length };
}
