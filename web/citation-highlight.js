/**
 * Client-side quoted-phrase highlighter for longer citation excerpts.
 * Performs maqaf-safe, nikud-insensitive Rabbinic Hebrew local alignment
 * between the Shem MiShmuel anchor phrase and the source excerpt, and composes
 * non-overlapping `<mark class="cit-quote-mark">` / `<mark class="diyuk-mark">` spans.
 */

const NIQQUD_RE = /[\u0591-\u05BD\u05BF\u05C1-\u05C2\u05C4-\u05C7]/g;
const NIQQUD_PAT = "[\\u0591-\\u05BD\\u05BF\\u05C1-\\u05C2\\u05C4-\\u05C7]";

const FINAL_MAP = {
  ך: "כ",
  ם: "מ",
  ן: "נ",
  ף: "פ",
  ץ: "צ",
};

const CONTENT_ABBR = {
  הקבה: ["הקדוש", "ברוך", "הוא"],
  קבה: ["קדוש", "ברוך", "הוא"],
  דא: ["דבר", "אחר"],
  יצט: ["יצר", "טוב"],
  יצהר: ["יצר", "הרע"],
  ויצהר: ["ויצר", "הרע"],
  עוהז: ["עולם", "הזה"],
  עהז: ["עולם", "הזה"],
  עוהב: ["עולם", "הבא"],
  עהב: ["עולם", "הבא"],
  ביהמק: ["בית", "המקדש"],
  אוהע: ["אומות", "העולם"],
  יוהכ: ["יום", "הכפורים"],
  יוהכפ: ["יום", "הכפורים"],
  תח: ["תלמידי", "חכמים"],
  אר: ["אמר", "רבי"],
  בא: ["ברוך", "אתה"],
  באי: ["ברוך", "אתה", "יהוה"],
  עז: ["עבודה", "זרה"],
  כהג: ["כהן", "גדול"],
  בני: ["בני", "ישראל"],
  שהש: ["שיר", "השירים"],
};

const DROP_ABBR = new Set([
  "עש",
  "עכל",
  "וכו",
  "וגו",
  "וכולי",
  "עיש",
  "כמש",
  "עפי",
  "עי",
  "עפ",
  "עכ",
  "ממ",
  "אעפ",
  "אעפכ",
  "רל",
  "שנ",
  "שנא",
  "דכתי",
  "ההד",
  "כלו",
]);

const STOP_WORDS = new Set([
  "את", "של", "על", "אל", "מן", "כי", "לא", "לו", "לי", "לה", "בו", "בה",
  "או", "גם", "כל", "עם", "זה", "זו", "זאת", "הוא", "היא", "הם", "הן",
  "אשר", "אלא", "אבל", "כמו", "כך", "כן", "מה", "מי", "יש", "אין", "אם",
  "עד", "רק", "עוד", "פני", "לפני", "אחר", "תחת", "בין", "תוך", "לפי",
  "היה", "היו", "יהיה", "להיות", "אמר", "אמרו", "אומר", "נאמר", "שנאמר",
  "כתיב", "דכתיב", "כתוב", "שכתוב", "מאי", "דא", "הא", "דהא", "הכי",
  "ליה", "להו", "ביה", "מניה", "כד", "דלא", "ולא", "וכי", "והא", "היינו",
  "כדי", "מפני", "לכן", "לפיכך", "כאשר", "מתוך", "אינו", "אינה", "אינם",
  "פי", "ידי", "שום", "שלא", "ואין", "שיש", "אותו", "אותה", "אותם",
  "שלו", "שלהם", "בהם", "להם", "לנו", "אלו", "הללו", "כבר", "הנה", "הרי",
  "די", "ד", "אצל", "ממנו", "ממנה", "עליו", "עליהם", "אליו", "אליהם",
]);

const TRAILING_DANGLING = new Set([
  "של", "את", "על", "אל", "מן", "אלא", "כי", "אשר", "כדי", "מפני", "לפי",
  "כאשר", "בין", "תחת", "אצל", "עם", "או", "גם", "אבל", "די", "פי", "ידי",
  "שנאמר", "דכתיב", "כתיב", "וכתיב", "כמו", "לכן", "לפיכך", "לא", "ולא",
  "אין", "ואין",
]);

const LEADING_META = new Set([
  "שנאמר", "דכתיב", "כתיב", "וכתיב", "שכתוב", "כדכתיב", "וכן", "והנה",
  "אלא", "כי", "של",
]);

const PHONETIC_PAIRS = new Set([
  "אע", "עא", "סש", "שס", "טת", "תט", "כק", "קכ", "הא", "אה", "חכ", "כח",
]);

function defaultEsc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toSkel(fin) {
  return fin.length >= 3
    ? fin[0] + fin.slice(1, -1).replace(/[וי]/g, "") + fin[fin.length - 1]
    : fin;
}

function normHebrewWord(raw) {
  const s = raw.replace(NIQQUD_RE, "");
  const hasQuote = /["״׳'\u05F3\u05F4]/.test(s);
  const trailingApoc = /['׳\u05F3]$/.test(s);
  const letters = s.replace(/[^א-ת]/g, "");
  if (!letters) {
    return { letters: "", fin: "", skel: "", isStop: false, trailingApoc: false, raw };
  }
  if (
    letters === "יהוה" ||
    letters === "יי" ||
    (hasQuote && /^(?:[ובלכמשד]?[הד])$/.test(letters))
  ) {
    return { letters: "יהוה", fin: "יהוה", skel: "YHWH", isStop: false, trailingApoc: false, raw };
  }
  const l = letters.replace(/^([ובלכמשדה]?)אלק/, "$1אלה");
  const fin = l.replace(/[ךםןףץ]/g, (c) => FINAL_MAP[c]);
  const sk = toSkel(fin);
  return { letters: l, fin, skel: sk, isStop: STOP_WORDS.has(l), trailingApoc, raw };
}

const NON_ARTICLE_H3 = new Set(["הוא", "היא", "היה", "הנה", "הוי", "הרי", "הדא"]);

function stripProclitics(fin) {
  const out = [toSkel(fin)];
  if (fin.length === 3 && fin[0] === "ה" && !NON_ARTICLE_H3.has(fin)) {
    const s1 = fin.slice(1);
    if (!STOP_WORDS.has(s1)) out.push(s1);
  }
  if (fin.length >= 4 && /^[ובלכמשדה]/.test(fin)) {
    const s1 = toSkel(fin.slice(1));
    if (s1.length >= 3) out.push(s1);
  }
  if (fin.length >= 5 && /^[ובלכמשדה][ובלכמשדה]/.test(fin)) {
    const s2 = toSkel(fin.slice(2));
    if (s2.length >= 3) out.push(s2);
  }
  return out;
}

function editDist1Info(a, b) {
  if (a === b) return { dist: 0, pair: "" };
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > 1) return { dist: 2, pair: "" };
  if (la === lb) {
    let diffs = 0;
    let pair = "";
    for (let i = 0; i < la; i++) {
      if (a[i] !== b[i]) {
        diffs++;
        pair = a[i] + b[i];
        if (diffs > 1) return { dist: 2, pair: "" };
      }
    }
    return { dist: diffs, pair };
  }
  let i = 0;
  let j = 0;
  let diffs = 0;
  while (i < la && j < lb) {
    if (a[i] === b[j]) {
      i++;
      j++;
    } else {
      diffs++;
      if (diffs > 1) return { dist: 2, pair: "" };
      if (la > lb) i++;
      else j++;
    }
  }
  if (i < la || j < lb) diffs++;
  return { dist: diffs, pair: "" };
}

const normEnd = (x) => x.replace(/תא$/, "ה").replace(/א$/, "ה").replace(/נ$/, "מ");

function wordSim(a, b) {
  if (!a.skel || !b.skel) return { score: -2.0, strong: false };
  if (a.skel === "YHWH" && b.skel === "YHWH") return { score: 2.4, strong: true };
  if (a.letters === b.letters) return { score: a.isStop ? 1.4 : 3.2, strong: !a.isStop };
  if (a.skel === b.skel) return { score: a.isStop ? 1.2 : 2.8, strong: !a.isStop };
  if (normEnd(a.skel) === normEnd(b.skel) && a.skel.length >= 3) {
    return { score: a.isStop ? 1.0 : 2.5, strong: !a.isStop };
  }
  if (a.trailingApoc && a.fin.length >= 3 && b.fin.startsWith(a.fin)) {
    return { score: 2.5, strong: true };
  }
  if (b.trailingApoc && b.fin.length >= 3 && a.fin.startsWith(b.fin)) {
    return { score: 2.5, strong: true };
  }
  const aP = stripProclitics(a.fin);
  const bP = stripProclitics(b.fin);
  for (const ap of aP) {
    for (const bp of bP) {
      if (ap.length >= 2 && bp.length >= 2) {
        if (ap === bp) {
          const isSt = STOP_WORDS.has(ap);
          return { score: isSt ? 0.9 : 2.4, strong: !isSt && ap.length >= 3 };
        }
        if (normEnd(ap) === normEnd(bp) && ap.length >= 3) {
          return { score: 2.1, strong: true };
        }
      }
    }
  }

  // Tight 1-edit typo/phonetic match strictly on shortest proclitic-stripped stems
  const aStem = aP[aP.length - 1];
  const bStem = bP[bP.length - 1];
  if (aStem.length >= 3 && bStem.length >= 3) {
    const info = editDist1Info(aStem, bStem);
    if (info.dist === 1) {
      if (Math.min(aStem.length, bStem.length) >= 5) {
        return { score: 1.8, strong: true };
      }
      if (
        aStem.length === bStem.length &&
        aStem.length >= 4 &&
        aStem[0] === bStem[0] &&
        aStem[aStem.length - 1] === bStem[bStem.length - 1]
      ) {
        return { score: 1.8, strong: true };
      }
      if (
        aStem.length === 3 &&
        bStem.length === 3 &&
        aStem[0] === bStem[0] &&
        aStem[2] === bStem[2] &&
        PHONETIC_PAIRS.has(info.pair)
      ) {
        return { score: 1.7, strong: true };
      }
    }
  }

  // Shared 3+ consonant root after verb prefix & pronominal/plural suffix
  for (const ap of aP) {
    for (const bp of bP) {
      if (ap.length >= 3 && bp.length >= 3) {
        const s1 = ap.replace(/^[איתנמ]/, "").replace(/(ימ|ינ|ות|המ|הנ|כמ|כנ|הו|ה|ו|י|כ)$/, "");
        const s2 = bp.replace(/^[איתנמ]/, "").replace(/(ימ|ינ|ות|המ|הנ|כמ|כנ|הו|ה|ו|י|כ)$/, "");
        if (s1.length >= 3 && s1 === s2) {
          return { score: 1.5, strong: false };
        }
      }
    }
  }

  return { score: -2.0, strong: false };
}

function tokenize(text, rtList = null, anchorStart = 0, anchorEnd = 0, trackParens = false) {
  let src = String(text || "");
  if (Array.isArray(rtList) && rtList.length && anchorEnd > anchorStart) {
    const inside = rtList
      .filter((r) => r && r.char_start >= anchorStart && r.char_end <= anchorEnd && r.expanded_he)
      .sort((a, b) => b.char_start - a.char_start);
    for (const r of inside) {
      const relS = r.char_start - anchorStart;
      const relE = r.char_end - anchorStart;
      if (relS >= 0 && relE <= src.length) {
        src = `${src.slice(0, relS)} ${r.expanded_he} ${src.slice(relE)}`;
      }
    }
  }

  const parenRanges = [];
  if (trackParens) {
    const prx = /\([^()]{1,65}\)/g;
    let pm;
    while ((pm = prx.exec(src)) !== null) {
      parenRanges.push([pm.index, pm.index + pm[0].length]);
    }
  }
  const inParenAt = (idx) => parenRanges.some(([s, e]) => idx >= s && idx < e);

  const tokens = [];
  const rx = /[^\s\u05BE\u05C0\u05C3,.;:!?()[\]{}—–\-/\\*]+/g;
  let m;
  let prevEnd = 0;
  while ((m = rx.exec(src)) !== null) {
    const raw = m[0];
    const start = m.index;
    const end = start + raw.length;
    const between = src.slice(prevEnd, start);
    const hasSentenceBreak = /[.!?:׃]/.test(between);
    prevEnd = end;
    const bare = raw.replace(NIQQUD_RE, "").replace(/[^א-ת]/g, "");
    if (!bare) continue;
    const inParen = inParenAt(start);
    const hasQ = /["״׳'\u05F3\u05F4]/.test(raw);
    if (hasQ && DROP_ABBR.has(bare)) continue;
    if (hasQ && Object.prototype.hasOwnProperty.call(CONTENT_ABBR, bare)) {
      for (const w of CONTENT_ABBR[bare]) {
        tokens.push({ ...normHebrewWord(w), start, end, inParen, hasSentenceBreak });
      }
      continue;
    }
    if (hasQ && bare === "הי") {
      tokens.push({ ...normHebrewWord("היה"), start, end, inParen, hasSentenceBreak });
      continue;
    }
    if (hasQ && bare === "יהי") {
      tokens.push({ ...normHebrewWord("יהיה"), start, end, inParen, hasSentenceBreak });
      continue;
    }
    tokens.push({ ...normHebrewWord(raw), start, end, inParen, hasSentenceBreak });
  }
  return tokens;
}

function alignOnce(anToks, exToks, usedAn, usedEx) {
  const m = anToks.length;
  const n = exToks.length;
  const H = Array.from({ length: m + 1 }, () => new Float32Array(n + 1));
  const B = Array.from({ length: m + 1 }, () => new Uint8Array(n + 1));
  let bestScore = 0;
  let bestI = 0;
  let bestJ = 0;
  const GAP_ANCHOR = -1.7;
  const GAP_EXCERPT = -1.4;
  const GAP_PAREN = -0.05;

  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      if (usedAn[i - 1] || usedEx[j - 1]) {
        H[i][j] = 0;
        B[i][j] = 0;
        continue;
      }
      const exT = exToks[j - 1];
      const simObj = exT.inParen ? { score: -2.0, strong: false } : wordSim(anToks[i - 1], exT);
      const breakPen = exT.hasSentenceBreak ? -0.6 : 0;
      const diag = H[i - 1][j - 1] + simObj.score;
      const up = H[i - 1][j] + GAP_ANCHOR + (H[i - 1][j] > 0 ? breakPen : 0);
      const left = H[i][j - 1] + (exT.inParen ? GAP_PAREN : GAP_EXCERPT + (H[i][j - 1] > 0 ? breakPen : 0));
      let val = 0;
      let dir = 0;
      if (diag > val) {
        val = diag;
        dir = 1;
      }
      if (up > val) {
        val = up;
        dir = 2;
      }
      if (left > val) {
        val = left;
        dir = 3;
      }
      H[i][j] = val;
      B[i][j] = dir;
      if (val > bestScore) {
        bestScore = val;
        bestI = i;
        bestJ = j;
      }
    }
  }

  if (bestScore < 3.6) return null;

  let i = bestI;
  let j = bestJ;
  const pairs = [];
  while (i > 0 && j > 0 && H[i][j] > 0) {
    const dir = B[i][j];
    if (dir === 1) {
      const simObj = exToks[j - 1].inParen
        ? { score: -2.0, strong: false }
        : wordSim(anToks[i - 1], exToks[j - 1]);
      if (simObj.score > 0) {
        pairs.push({ ai: i - 1, ej: j - 1, score: simObj.score, strong: simObj.strong });
      }
      i--;
      j--;
    } else if (dir === 2) {
      i--;
    } else if (dir === 3) {
      j--;
    } else {
      break;
    }
  }

  pairs.reverse();
  while (pairs.length > 1 && TRAILING_DANGLING.has(exToks[pairs[pairs.length - 1].ej].letters)) {
    pairs.pop();
  }
  while (
    pairs.length > 1 &&
    LEADING_META.has(exToks[pairs[0].ej].letters) &&
    exToks[pairs[0].ej].isStop
  ) {
    if (anToks.length > pairs.length + 1) pairs.shift();
    else break;
  }
  if (pairs.length < 2) return null;

  const exFirst = pairs[0].ej;
  const exLast = pairs[pairs.length - 1].ej;
  const anFirst = pairs[0].ai;
  const anLast = pairs[pairs.length - 1].ai;
  let strongMatches = 0;
  let pairScoreSum = 0;
  for (const p of pairs) {
    if (p.strong) strongMatches++;
    pairScoreSum += p.score;
  }
  let spanWords = 0;
  for (let k = exFirst; k <= exLast; k++) {
    if (!exToks[k].inParen) spanWords++;
  }
  const matchedWords = pairs.length;
  const density = matchedWords / Math.max(1, spanWords);
  const effScore = Math.min(bestScore, pairScoreSum);
  return {
    exFirst,
    exLast,
    anFirst,
    anLast,
    matchedWords,
    strongMatches,
    spanWords,
    density,
    score: effScore,
  };
}

/**
 * Find non-overlapping quoted phrase spans inside a longer citation excerpt.
 * Returns `[]` for short excerpts (`< 12` words) or whole-excerpt quotes (`> 80%`
 * coverage or `< 5` unhighlighted context words).
 */
export function findQuotedSpans(rawExcerpt, anchorText, options = {}) {
  const {
    segRasheiTevos = null,
    anchorStart = 0,
    anchorEnd = 0,
    citationMode = "",
  } = options || {};

  if (!rawExcerpt || !anchorText) return [];

  const exToks = tokenize(rawExcerpt, null, 0, 0, true);
  const anToks = tokenize(anchorText, segRasheiTevos, anchorStart, anchorEnd, false);
  const nonParenWords = exToks.filter((t) => !t.inParen).length;
  if (nonParenWords < 12 || anToks.length < 2) return [];

  const usedAn = new Uint8Array(anToks.length);
  const usedEx = new Uint8Array(exToks.length);
  const rawSpans = [];
  const isDirect = citationMode === "direct_quote" || citationMode === "composite_quote";

  for (let round = 0; round < 3; round++) {
    const hit = alignOnce(anToks, exToks, usedAn, usedEx);
    if (!hit) break;
    const isPrimary = round === 0;
    let ok = false;
    if (isPrimary) {
      if (hit.strongMatches >= 2 && hit.score >= 4.8 && hit.density >= 0.45) {
        ok = true;
      } else if (
        hit.strongMatches === 1 &&
        hit.matchedWords >= 2 &&
        hit.spanWords === hit.matchedWords &&
        hit.score >= 3.7 &&
        (anToks.length <= 6 || isDirect)
      ) {
        ok = true;
      }
    } else if (hit.strongMatches >= 2 && hit.score >= 5.6 && hit.density >= 0.50) {
      const monotonic = rawSpans.every(
        (prev) =>
          (hit.anFirst > prev.anLast && hit.exFirst > prev.exLast) ||
          (hit.anLast < prev.anFirst && hit.exLast < prev.exFirst)
      );
      ok = monotonic;
    }
    if (!ok) break;
    rawSpans.push(hit);
    for (let k = hit.anFirst; k <= hit.anLast; k++) usedAn[k] = 1;
    for (let k = hit.exFirst; k <= hit.exLast; k++) usedEx[k] = 1;
    let remAn = 0;
    for (let k = 0; k < anToks.length; k++) {
      if (!usedAn[k] && !anToks[k].isStop) remAn++;
    }
    if (remAn < 2) break;
  }

  if (!rawSpans.length) return [];

  rawSpans.sort((a, b) => a.exFirst - b.exFirst);
  const merged = [rawSpans[0]];
  for (let i = 1; i < rawSpans.length; i++) {
    const prev = merged[merged.length - 1];
    const cur = rawSpans[i];
    let gapW = 0;
    for (let k = prev.exLast + 1; k < cur.exFirst; k++) {
      if (!exToks[k].inParen) gapW++;
    }
    if (gapW <= 2) {
      prev.exLast = cur.exLast;
      prev.matchedWords += cur.matchedWords;
      prev.strongMatches += cur.strongMatches;
      prev.score += cur.score;
      let sw = 0;
      for (let k = prev.exFirst; k <= prev.exLast; k++) {
        if (!exToks[k].inParen) sw++;
      }
      prev.spanWords = sw;
    } else {
      merged.push(cur);
    }
  }

  const totalSpanWords = merged.reduce((acc, s) => acc + s.spanWords, 0);
  const ratio = totalSpanWords / nonParenWords;
  const unhl = nonParenWords - totalSpanWords;
  if (ratio > 0.80 || unhl < 5) return [];

  return merged.map((s) => {
    let start = exToks[s.exFirst].start;
    let end = exToks[s.exLast].end;
    const sub = rawExcerpt.slice(start, end);
    if (
      (sub.match(/\[/g) || []).length > (sub.match(/\]/g) || []).length &&
      rawExcerpt[end] === "]"
    ) {
      end += 1;
    }
    if (start > 0 && rawExcerpt[start - 1] === "[" && rawExcerpt[end] === "]") {
      start -= 1;
      end += 1;
    }
    return {
      start,
      end,
      score: s.score,
      matchedWords: s.matchedWords,
      strongMatches: s.strongMatches,
    };
  });
}

function buildDiyukWordPattern(wordHe) {
  const letters = Array.from(wordHe.replace(NIQQUD_RE, "").replace(/[^א-ת]/g, ""));
  if (!letters.length) return "";
  let pat = `(?:[שמבלכהוד]${NIQQUD_PAT}*)?`;
  for (let i = 0; i < letters.length; i++) {
    const ch = letters[i];
    if (i > 0 && i < letters.length - 1 && (ch === "ו" || ch === "י")) {
      pat += `(?:[${ch}]${NIQQUD_PAT}*)?`;
    } else {
      pat += `${ch}${NIQQUD_PAT}*`;
      if (i > 0 && i < letters.length - 1) {
        pat += `(?:[וי]${NIQQUD_PAT}*)?`;
      }
    }
  }
  return pat;
}

/**
 * Locate the character span of a verbal diyuk phrase inside `rawExcerpt`, or `null`.
 */
export function findDiyukSpan(rawExcerpt, diyukPhrase) {
  if (!rawExcerpt || !diyukPhrase) return null;
  const tryCandidates = [];
  const cleaned = String(diyukPhrase)
    .replace(/["”״'׳()[\]]/g, " ")
    .replace(/^\s*(?:לשון|מלשון|תיבת|מלת|מילת|דיוק|הדיוק)\s+/g, "")
    .trim();
  if (cleaned) tryCandidates.push(cleaned);
  const coreOnly = cleaned.split(/\s+(?:מלשון|פירוש|מדוע|שמשמע|כלומר|ואילו|-|–)\s+/)[0]?.trim();
  if (coreOnly && coreOnly !== cleaned) tryCandidates.push(coreOnly);

  for (const cand of tryCandidates) {
    const words = cand.split(/[\s\u05BE]+/).filter((w) => /[א-ת]/.test(w));
    if (!words.length) continue;
    const wordPats = words.slice(0, 6).map(buildDiyukWordPattern).filter(Boolean);
    if (!wordPats.length) continue;
    const sep = '[\\s\\u05BE\\u05C0\\u05C3,.;:"״\'׳()\\-–]+';
    try {
      const rx = new RegExp(wordPats.join(sep));
      const m = rx.exec(rawExcerpt);
      if (m && m[0]) {
        return { start: m.index, end: m.index + m[0].length };
      }
    } catch {
      // ignore invalid regex fallback
    }
  }
  return null;
}

function renderSpansSweep(text, quoteSpans, diyukSpan, escFn) {
  const esc = typeof escFn === "function" ? escFn : defaultEsc;
  if (!text) return "";

  const qList = (quoteSpans || []).filter((s) => s && s.end > s.start);
  const dSpan = diyukSpan && diyukSpan.end > diyukSpan.start ? diyukSpan : null;
  if (!qList.length && !dSpan) return esc(text);

  const bounds = new Set([0, text.length]);
  for (const s of qList) {
    bounds.add(Math.max(0, Math.min(text.length, s.start)));
    bounds.add(Math.max(0, Math.min(text.length, s.end)));
  }
  if (dSpan) {
    bounds.add(Math.max(0, Math.min(text.length, dSpan.start)));
    bounds.add(Math.max(0, Math.min(text.length, dSpan.end)));
  }

  const sorted = Array.from(bounds).sort((a, b) => a - b);
  let out = "";
  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (a >= b) continue;
    const mid = (a + b) / 2;
    const inQ = qList.some((s) => mid >= s.start && mid <= s.end);
    const inD = Boolean(dSpan && mid >= dSpan.start && mid <= dSpan.end);
    const seg = esc(text.slice(a, b));
    if (inQ && inD) {
      out += `<mark class="cit-quote-mark diyuk-mark">${seg}</mark>`;
    } else if (inQ) {
      out += `<mark class="cit-quote-mark">${seg}</mark>`;
    } else if (inD) {
      out += `<mark class="diyuk-mark">${seg}</mark>`;
    } else {
      out += seg;
    }
  }
  return out;
}

/**
 * Highlight quoted phrase(s) and optional verbal diyuk inside a full citation excerpt.
 */
export function highlightCitationExcerpt(rawExcerpt, options = {}, escFn = defaultEsc) {
  if (!rawExcerpt) return "";
  const opts = options || {};
  const quoteSpans = opts.anchorText
    ? findQuotedSpans(rawExcerpt, opts.anchorText, opts)
    : [];
  const diyukSpan = opts.diyukPhrase
    ? findDiyukSpan(rawExcerpt, opts.diyukPhrase)
    : null;
  return renderSpansSweep(rawExcerpt, quoteSpans, diyukSpan, escFn);
}

/**
 * Build a compact hover-preview snippet centered around the highlighted quoted
 * phrase (or verbal diyuk) when the excerpt exceeds `maxChars`.
 */
export function buildCenteredExcerptPreview(
  rawExcerpt,
  options = {},
  escFn = defaultEsc,
  maxChars = 200
) {
  const esc = typeof escFn === "function" ? escFn : defaultEsc;
  if (!rawExcerpt) return "";
  const opts = options || {};
  const quoteSpans = opts.anchorText
    ? findQuotedSpans(rawExcerpt, opts.anchorText, opts)
    : [];
  const diyukSpan = opts.diyukPhrase
    ? findDiyukSpan(rawExcerpt, opts.diyukPhrase)
    : null;

  if (rawExcerpt.length <= maxChars) {
    return renderSpansSweep(rawExcerpt, quoteSpans, diyukSpan, esc);
  }

  const focus = quoteSpans[0] || diyukSpan;
  if (!focus) {
    const sp = rawExcerpt.lastIndexOf(" ", maxChars);
    const cut = sp >= maxChars * 0.55 ? sp : maxChars;
    const slice = rawExcerpt.slice(0, cut);
    const suffix = /(?:\u2026|\.{3})$/.test(slice) ? "" : "…";
    return `${esc(slice)}${suffix}`;
  }

  const lead = Math.min(48, Math.max(20, Math.floor((maxChars - (focus.end - focus.start)) / 2)));
  let winStart = Math.max(0, focus.start - lead);
  if (winStart > 0) {
    const nextSp = rawExcerpt.indexOf(" ", winStart);
    if (nextSp !== -1 && nextSp + 1 <= focus.start) {
      winStart = nextSp + 1;
    }
  }
  let winEnd = Math.min(rawExcerpt.length, winStart + maxChars);
  if (winEnd < rawExcerpt.length) {
    const prevSp = rawExcerpt.lastIndexOf(" ", winEnd);
    if (prevSp >= Math.min(focus.end, winStart + maxChars - 10) && prevSp > winStart + 80) {
      winEnd = prevSp;
    }
  }

  const slice = rawExcerpt.slice(winStart, winEnd);
  const clipSpan = (s) => {
    if (!s || s.end <= winStart || s.start >= winEnd) return null;
    const cs = Math.max(0, s.start - winStart);
    const ce = Math.min(slice.length, s.end - winStart);
    return ce > cs ? { start: cs, end: ce } : null;
  };
  const winQuotes = quoteSpans.map(clipSpan).filter(Boolean);
  const winDiyuk = clipSpan(diyukSpan);

  const prefix = winStart > 0 && !/^(?:\u2026|\.{3})/.test(slice) ? "…" : "";
  const suffix = winEnd < rawExcerpt.length && !/(?:\u2026|\.{3})$/.test(slice) ? "…" : "";
  return `${prefix}${renderSpansSweep(slice, winQuotes, winDiyuk, esc)}${suffix}`;
}
