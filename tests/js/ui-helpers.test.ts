import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  EXTERNAL_REF_PREFIXES,
  formatHebrewYearDisplay,
  formatNumericHebrewYear,
  formatOccasionLabel,
  formatRefUi,
  getNumberedCitations,
  inferAuditSectionFromId,
  intToGematria,
  isExternalRef,
  isSourceTextUnavailable,
  resolveCitationParam,
  safeHttpUrl,
  stripExtPrefix,
} from "../../web/ui-helpers.ts";
import { cssEscapeId, stripNikudStr } from "../../web/src/utils/format.ts";

describe("intToGematria", () => {
  it("renders single letters with geresh and multi-letter numbers with gershayim before the last letter", () => {
    assert.equal(intToGematria(1), "א׳");
    assert.equal(intToGematria(10), "י׳");
    assert.equal(intToGematria(400), "ת׳");
    assert.equal(intToGematria(11), "י״א");
    assert.equal(intToGematria(613), "תרי״ג");
  });

  it("uses טו / טז instead of the Divine-Name spellings, including inside larger numbers", () => {
    assert.equal(intToGematria(15), "ט״ו");
    assert.equal(intToGematria(16), "ט״ז");
    assert.equal(intToGematria(115), "קט״ו");
    assert.equal(intToGematria(316), "שט״ז");
    assert.equal(intToGematria(17), "י״ז");
  });

  it("returns an empty string for zero, negatives, NaN, and Infinity", () => {
    assert.equal(intToGematria(0), "");
    assert.equal(intToGematria(-5), "");
    assert.equal(intToGematria(Number.NaN), "");
    assert.equal(intToGematria(Number.POSITIVE_INFINITY), "");
    assert.equal(intToGematria(null), "");
  });

  it("truncates fractions instead of looping forever on the remainder", () => {
    assert.equal(intToGematria(1.5), "א׳");
    assert.equal(intToGematria(0.9), "");
    assert.equal(intToGematria("12"), "י״ב");
  });

  it("round-trips every value 1..999 to a unique string", () => {
    const seen = new Set<string>();
    for (let n = 1; n < 1000; n++) {
      const g = intToGematria(n);
      assert.ok(g.length >= 2, `empty gematria for ${String(n)}`);
      assert.doesNotMatch(g, /יה|יו/, `Divine Name spelling leaked for ${String(n)}`);
      seen.add(g);
    }
    assert.equal(seen.size, 999);
  });
});

describe("safeHttpUrl", () => {
  it("accepts trimmed absolute http(s) URLs case-insensitively", () => {
    assert.equal(safeHttpUrl("  https://www.sefaria.org/Genesis.1  "), "https://www.sefaria.org/Genesis.1");
    assert.equal(safeHttpUrl("HTTP://example.com"), "HTTP://example.com");
  });

  it("rejects javascript:, data:, protocol-relative, relative, and non-string inputs", () => {
    assert.equal(safeHttpUrl("javascript:alert(1)"), "");
    assert.equal(safeHttpUrl(" JaVaScRiPt:alert(1)"), "");
    assert.equal(safeHttpUrl("data:text/html,<script>"), "");
    assert.equal(safeHttpUrl("//evil.example"), "");
    assert.equal(safeHttpUrl("/relative/path"), "");
    assert.equal(safeHttpUrl("https:/missing-slash"), "");
    assert.equal(safeHttpUrl(""), "");
    assert.equal(safeHttpUrl(null), "");
    assert.equal(safeHttpUrl(42), "");
    assert.equal(safeHttpUrl({ toString: () => "https://x" }), "");
  });
});

describe("stripExtPrefix / formatRefUi", () => {
  it("strips every known external provider prefix", () => {
    for (const pref of EXTERNAL_REF_PREFIXES) {
      assert.equal(stripExtPrefix(`${pref}ספר הישר`), "ספר הישר");
    }
  });

  it("returns null for Sefaria refs and empty string for empty input", () => {
    assert.equal(stripExtPrefix("Genesis 1:1"), null);
    assert.equal(stripExtPrefix("wikisource:lowercase"), null);
    assert.equal(stripExtPrefix(""), "");
    assert.equal(stripExtPrefix(null), "");
  });

  it("recognizes every EXTERNAL_REF_PREFIXES entry via isExternalRef while excluding Sefaria and empty refs", () => {
    for (const pref of EXTERNAL_REF_PREFIXES) {
      assert.equal(isExternalRef(`${pref}אבני נזר`), true, `expected isExternalRef true for ${pref}`);
    }
    assert.equal(isExternalRef("Genesis 1:1"), false);
    assert.equal(isExternalRef("Shabbat 21b:2"), false);
    assert.equal(isExternalRef(""), false);
    assert.equal(isExternalRef(null), false);
    assert.equal(isExternalRef(undefined), false);
  });

  it("prefers the Hebrew display ref, then the stripped external key, then the raw ref", () => {
    assert.equal(formatRefUi("Genesis 1:1", "בראשית א׳:א׳"), "בראשית א׳:א׳");
    assert.equal(formatRefUi("Shem MiShmuel, Vayeshev 2", 'שם משמואל, וישב תרע"ב'), 'שם משמואל, וישב תער"ב');
    assert.equal(formatRefUi("Dicta:נועם אלימלך", null), "נועם אלימלך");
    assert.equal(formatRefUi("Genesis 1:1", ""), "Genesis 1:1");
    assert.equal(formatRefUi(null, null), "");
    assert.equal(formatRefUi("External:", undefined), "");
  });
});

describe("isSourceTextUnavailable", () => {
  it("is false for missing citations and for citations with a real excerpt", () => {
    assert.equal(isSourceTextUnavailable(null), false);
    assert.equal(isSourceTextUnavailable(undefined), false);
    assert.equal(isSourceTextUnavailable({ canonical_excerpt_he: "בראשית ברא" }), false);
  });

  it("is true for each independent unavailability signal", () => {
    const excerpt = { canonical_excerpt_he: "טקסט" };
    assert.equal(isSourceTextUnavailable({ ...excerpt, source_text_available: false }), true);
    assert.equal(isSourceTextUnavailable({ ...excerpt, source_provider: "unavailable" }), true);
    assert.equal(
      isSourceTextUnavailable({ ...excerpt, verification: { status: "unconfirmed_marked_circle" } }),
      true,
    );
    assert.equal(isSourceTextUnavailable({ canonical_excerpt_he: "   \n " }), true);
    assert.equal(isSourceTextUnavailable({ canonical_excerpt_he: null }), true);
    assert.equal(isSourceTextUnavailable({}), true);
  });

  it("does not treat source_text_available=null or verification=null as unavailable", () => {
    assert.equal(
      isSourceTextUnavailable({ canonical_excerpt_he: "x", source_text_available: null, verification: null }),
      false,
    );
  });
});

describe("stripNikudStr / cssEscapeId", () => {
  it("strips Hebrew nikud and cantillation while preserving maqaf", () => {
    assert.equal(stripNikudStr("וְהִנֵּה־עַל־כֵּן"), "והנה־על־כן");
    assert.equal(stripNikudStr(""), "");
    assert.equal(stripNikudStr(null), "");
    assert.equal(stripNikudStr(undefined), "");
  });

  it("escapes quotes and backslashes for attribute selectors when CSS.escape is absent", () => {
    assert.equal(cssEscapeId('par"a\\b'), 'par\\"a\\\\b');
    assert.equal(cssEscapeId("cit-5672-01"), "cit-5672-01");
  });
});

describe("getNumberedCitations / resolveCitationParam", () => {
  const maamar = {
    citations: [
      { citation_id: "cit-a" },
      { citation_id: "cit-b" },
      { citation_id: "12" },
    ],
  };

  it("numbers citations 1-based in order without mutating the source objects", () => {
    const numbered = getNumberedCitations(maamar);
    assert.deepEqual(
      numbered.map((c) => c._num),
      [1, 2, 3],
    );
    assert.equal(Object.hasOwn(maamar.citations[0] ?? {}, "_num"), false);
    assert.deepEqual(getNumberedCitations(null), []);
    assert.deepEqual(getNumberedCitations({ citations: null }), []);
  });

  it("resolves numeric params by footnote number and others by citation_id", () => {
    const numbered = getNumberedCitations(maamar);
    assert.equal(resolveCitationParam(numbered, "2")?.citation_id, "cit-b");
    assert.equal(resolveCitationParam(numbered, 1)?.citation_id, "cit-a");
    assert.equal(resolveCitationParam(numbered, " cit-a ")?.citation_id, "cit-a");
    // A purely numeric citation_id is shadowed by footnote-number semantics.
    assert.equal(resolveCitationParam(numbered, "12"), null);
  });

  it("returns null for blank, zero, leading-zero, out-of-range, and unknown params", () => {
    const numbered = getNumberedCitations(maamar);
    assert.equal(resolveCitationParam(numbered, null), null);
    assert.equal(resolveCitationParam(numbered, ""), null);
    assert.equal(resolveCitationParam(numbered, 0), null);
    assert.equal(resolveCitationParam(numbered, "0"), null);
    assert.equal(resolveCitationParam(numbered, "01"), null);
    assert.equal(resolveCitationParam(numbered, "99"), null);
    assert.equal(resolveCitationParam(numbered, "cit-zzz"), null);
    assert.equal(resolveCitationParam([], "1"), null);
  });
});

describe("inferAuditSectionFromId", () => {
  it("maps canary, theme, topic, and blank ids to the global shard", () => {
    assert.equal(inferAuditSectionFromId(""), "global");
    assert.equal(inferAuditSectionFromId(null), "global");
    assert.equal(inferAuditSectionFromId("aud-cit-vayeshev-canary-5671-01"), "global");
    assert.equal(inferAuditSectionFromId("aud-par-x-cnry-0001"), "global");
    assert.equal(inferAuditSectionFromId("aud-thm-light"), "global");
    assert.equal(inferAuditSectionFromId("aud-top-concepts-1"), "global");
  });

  it("extracts the lazy section slug before the year-ordinal suffix for every audit family", () => {
    assert.equal(inferAuditSectionFromId("aud-cit-vayeshev-5671-01-c3"), "vayeshev");
    assert.equal(inferAuditSectionFromId("aud-cit-cue-chanukah-5672-03"), "chanukah");
    assert.equal(inferAuditSectionFromId("aud-cit-iv-lech-lecha-5670-02"), "lech-lecha");
    assert.equal(inferAuditSectionFromId("audit-cit-vag-miketz-5673-01"), "miketz");
    assert.equal(inferAuditSectionFromId("aud-par-shekalim-5675-02"), "shekalim");
    assert.equal(inferAuditSectionFromId("aud-sref-vayigash-5680-11"), "vayigash");
  });

  it("returns null for unrecognized shapes", () => {
    assert.equal(inferAuditSectionFromId("aud-foo-vayeshev-5671-01"), null);
    assert.equal(inferAuditSectionFromId("aud-cit-vayeshev"), null);
    assert.equal(inferAuditSectionFromId("aud-cit-Vayeshev-5671-01"), null);
  });
});

describe("formatHebrewYearDisplay", () => {
  it("converts euphemistic years to canonical forms preserving quote glyph", () => {
    assert.equal(formatHebrewYearDisplay('תר"ע'), 'עת"ר');
    assert.equal(formatHebrewYearDisplay("תר״ע"), "עת״ר");
    assert.equal(formatHebrewYearDisplay('תרע"א'), 'תער"א');
    assert.equal(formatHebrewYearDisplay('תרע"ב'), 'תער"ב');
    assert.equal(formatHebrewYearDisplay("תרע״ב"), "תער״ב");
    assert.equal(formatHebrewYearDisplay('תרע"ה'), 'תער"ה');
    assert.equal(formatHebrewYearDisplay('תרע"ז'), 'עזר"ת');
    assert.equal(formatHebrewYearDisplay("תרע״ז"), "עזר״ת");
    assert.equal(formatHebrewYearDisplay("תער״ז"), "עזר״ת");
    assert.equal(formatHebrewYearDisplay('תרע"ט'), 'עטר"ת');
    assert.equal(formatHebrewYearDisplay("תרע״ט"), "עטר״ת");
    assert.equal(formatHebrewYearDisplay("תער״ט"), "עטר״ת");
    assert.equal(formatHebrewYearDisplay('תרצ"ח'), 'תרח"ץ');
    assert.equal(formatHebrewYearDisplay("תרצ״ח"), "תרח״ץ");
    assert.equal(formatHebrewYearDisplay("תרעב"), "תערב");
    assert.equal(formatHebrewYearDisplay("תרעז"), "עזרת");
    assert.equal(formatHebrewYearDisplay("תרעט"), "עטרת");
    assert.equal(formatHebrewYearDisplay("תרצח"), "תרחץ");
    assert.equal(formatHebrewYearDisplay('בתרע"ב'), 'בתער"ב');
    assert.equal(formatHebrewYearDisplay("סוכטשוב (תר״ע–תרע״ד)"), "סוכטשוב (עת״ר–תער״ד)");
    assert.equal(formatHebrewYearDisplay("לודז׳ במלחמה (תרע״ה–תרע״ח)"), "לודז׳ במלחמה (תער״ה–תער״ח)");
    assert.equal(formatHebrewYearDisplay("אוטבוצק (תרע״ט–תרפ״ו)"), "אוטבוצק (עטר״ת–תרפ״ו)");
  });

  it("leaves non-euphemistic years, normal words, and empty values untouched", () => {
    assert.equal(formatHebrewYearDisplay('תר"פ'), 'תר"פ');
    assert.equal(formatHebrewYearDisplay('תרפ"א'), 'תרפ"א');
    assert.equal(formatHebrewYearDisplay('תשפ"ה'), 'תשפ"ה');
    assert.equal(formatHebrewYearDisplay("תרעומת"), "תרעומת");
    assert.equal(formatHebrewYearDisplay("תערבות"), "תערבות");
    assert.equal(formatHebrewYearDisplay(""), "");
    assert.equal(formatHebrewYearDisplay(null), "");
  });
});

describe("formatOccasionLabel", () => {
  it("formats Hebrew years while preserving the Hebrew occasion text for the Hebrew UI", () => {
    assert.equal(formatOccasionLabel('שנת תרע"ב. מוצש"ק', 5672, "תרע״ב", "he"), 'שנת תער"ב. מוצש"ק');
    assert.equal(formatOccasionLabel("שבת חנוכה", 5672), "שבת חנוכה");
  });

  it("falls back to a year label (or empty) for blank labels", () => {
    assert.equal(formatOccasionLabel("", 5672, "", "en"), "Year תער״ב");
    assert.equal(formatOccasionLabel("  ", null, "תרע״ב", "en"), "Year תער״ב");
    assert.equal(formatOccasionLabel("", null, "", "en"), "");
  });

  it("handles brit-milah special cases with and without a year", () => {
    assert.equal(formatOccasionLabel('לב"מ של בני', 5671, "", "en"), "תער״א · Brit Milah of the Author's Son");
    assert.equal(formatOccasionLabel("שלישי למילה", null, "", "en"), "3rd Day After Brit Milah");
  });

  it("composes year, Chanukah, Rosh Chodesh, Shabbos, and night parts keeping Parsha and יום טוב names in Hebrew", () => {
    assert.equal(
      formatOccasionLabel('שנת תרע"ב. מוצש"ק ליל ב\'', 5672, "תרע״ב", "en"),
      "תער״ב · Motzaei Shabbos · Night 2",
    );
    assert.equal(formatOccasionLabel("וישב ושבת חנוכה", null, "", "en"), "וישב ושבת חנוכה");
    assert.equal(formatOccasionLabel("זאת חנוכה בסעודה", null, "", "en"), "זאת חנוכה (Festive Meal)");
    assert.equal(formatOccasionLabel("זאת חנוכה", null, "", "en"), "זאת חנוכה");
    assert.equal(formatOccasionLabel('יום א\' דר"ח טבת', null, "", "en"), "יום א׳ דר״ח טבת");
    assert.equal(formatOccasionLabel("יום ב׳ דר״ח טבת", null, "", "en"), "יום ב׳ דר״ח טבת");
    assert.equal(formatOccasionLabel("ראש חודש טבת", null, "", "en"), "ראש חודש טבת");
    assert.equal(formatOccasionLabel('עש"ק', null, "", "en"), "Erev Shabbos");
    assert.equal(formatOccasionLabel("שבת הגדול", null, "", "en"), "שבת הגדול");
    assert.equal(formatOccasionLabel("פרשת שקלים", null, "", "en"), "פרשת שקלים");
  });

  it("ignores night letters outside א-ח", () => {
    assert.equal(formatOccasionLabel("ליל ט'", null, "", "en"), "ליל ט'");
  });

  it("labels plain Chanukah and year-only labels generically", () => {
    assert.equal(formatOccasionLabel("חנוכה", 5672, "", "en"), "תער״ב · חנוכה");
    assert.equal(formatOccasionLabel('שנת תרע"ב', 5672, "תרע״ב", "en"), "Year תער״ב");
    assert.equal(formatOccasionLabel("משהו אחר", null, "", "en"), "משהו אחר");
  });

  it("does not mistake an occasion for a year-only label when the year is unknown", () => {
    // Regression: `שנת ... שבת חנוכה` with no known year used to leak the raw Hebrew.
    assert.equal(formatOccasionLabel('שנת תרע"ב שבת חנוכה', null, "", "en"), "שבת חנוכה");
  });
});

describe("formatNumericHebrewYear", () => {
  it("formats 5000s Hebrew calendar years into canonical euphemistic gematria and preserves CE years", () => {
    assert.equal(formatNumericHebrewYear(5670), "עת״ר");
    assert.equal(formatNumericHebrewYear(5671), "תער״א");
    assert.equal(formatNumericHebrewYear(5677), "עזר״ת");
    assert.equal(formatNumericHebrewYear(5679), "עטר״ת");
    assert.equal(formatNumericHebrewYear(5680), "תר״פ");
    assert.equal(formatNumericHebrewYear(5686), "תרפ״ו");
    assert.equal(formatNumericHebrewYear(1910), "1910");
    assert.equal(formatNumericHebrewYear(0), "");
    assert.equal(formatNumericHebrewYear(null), "");
  });
});

import { getDisplaySegmentText } from "../../web/hebrew-text.ts";
import { truncateAtWordBoundary } from "../../web/src/utils/format.ts";
import { inferSourceProviderFromUrl } from "../../web/src/i18n/strings.ts";

describe("Note 98 UI & SSOT parity helpers", () => {
  it("truncateAtWordBoundary preserves first pointed cluster when maxLen lands inside combining marks", () => {
    assert.equal(truncateAtWordBoundary("בְּרֵאשִׁית", 2), "בְּ…");
  });

  it("getDisplaySegmentText respects showNikud toggle", () => {
    const seg = { source_raw: "בראשית", source_nikud: "בְּרֵאשִׁית" };
    assert.equal(getDisplaySegmentText(seg, true), "בְּרֵאשִׁית");
    assert.equal(getDisplaySegmentText(seg, false), "בראשית");
  });

  it("inferSourceProviderFromUrl parses URL hostnames rather than substring query params", () => {
    assert.equal(inferSourceProviderFromUrl(null, "https://example.com/search?q=otzaria"), "sefaria");
    assert.equal(inferSourceProviderFromUrl(null, "https://en.wikipedia.org/wiki/Tashma"), "sefaria");
    assert.equal(inferSourceProviderFromUrl(null, "https://github.com/sivan22/otzaria-library/blob/main/a.txt"), "otzaria");
    assert.equal(inferSourceProviderFromUrl(null, "https://github.com/Otzaria/otzaria-library/blob/main/Otzaria/a.txt"), "otzaria");
    assert.equal(inferSourceProviderFromUrl(null, "https://www.sefaria.org/Genesis.1.1"), "sefaria");
    assert.equal(inferSourceProviderFromUrl(null, "https://he.wikisource.org/wiki/Foo"), "wikisource_he");
  });
});

