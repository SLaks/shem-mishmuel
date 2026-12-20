import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildSefariaTopicUrl,
  buildSefariaWordsUrl,
  createSefariaLookupClient,
  generateHebrewLookupCandidates,
  sanitizeSefariaHtmlToPlainText,
  sanitizeSefariaHtmlToRuns,
  searchCorpusConcordance,
  validateSefariaUrl,
  type MinimalFetchResponse,
} from "../../web/src/lib/sefariaLookup.ts";
import type { Maamar, TopicsDocument } from "../../web/src/types/corpus.ts";

describe("Proclitic-stripping Hebrew lookup candidate generator", () => {
  it("strips 1-3 letter proclitics (וב..., מה..., לכ..., לכש...), restores definite ה, and normalizes Aramaic", () => {
    const uvtora = generateHebrewLookupCandidates("וּבַתּוֹרָה,");
    const uvtoraForms = uvtora.map((c) => c.form);
    assert.ok(uvtoraForms.includes("ובתורה"));
    assert.ok(uvtoraForms.includes("בתורה"));
    assert.ok(uvtoraForms.includes("תורה"));
    assert.ok(uvtoraForms.includes("התורה"), "absorbs definite ה after ב");

    const mehamidrash = generateHebrewLookupCandidates("מֵהַמִּדְרָשׁ").map((c) => c.form);
    assert.ok(mehamidrash.includes("מהמדרש"));
    assert.ok(mehamidrash.includes("המדרש"));
    assert.ok(mehamidrash.includes("מדרש"));

    const lichsheyavo = generateHebrewLookupCandidates("לִכְשֶׁיָּבוֹא").map((c) => c.form);
    assert.ok(lichsheyavo.includes("לכשיבוא"));
    assert.ok(lichsheyavo.includes("כשיבוא"));
    assert.ok(lichsheyavo.includes("שיבוא"));
    assert.ok(lichsheyavo.includes("יבוא"));

    const deoraita = generateHebrewLookupCandidates("דְּאוֹרַיְיתָא").map((c) => c.form);
    assert.ok(deoraita.includes("אורייתא"));
    assert.ok(deoraita.includes("אורייתה"));

    // Piotrkow contraction expansion
    const bechinat = generateHebrewLookupCandidates("וּבִבְחִי׳").map((c) => c.form);
    assert.ok(bechinat.includes("ובבחינת"));
    assert.ok(bechinat.includes("בחינת"));
  });
});

describe("Offline Shem MiShmuel corpus self-concordance", () => {
  const fixtureMaamar: Maamar = {
    maamar_id: "vayeshev-5671-01",
    volume_id: "bereishis",
    section_id: "vayeshev",
    sequence_in_year: 1,
    year: { hebrew: 'תרע"א', numeric: 5671 },
    occasion: { label_he: 'שנת תרע"א' },
    title: { header_he: "יוסף כבחינת שבת", dibur_hamatchil_he: "להבין" },
    segments: [
      {
        seg_index: 1,
        discourse_role: "year_header",
        source_raw: 'שנת תרע"א.',
      },
      {
        seg_index: 2,
        discourse_role: "opening_quote",
        source_raw: "וכבר פרשנו דהוא מלשון התכללות שכל ששת ימי בראשית היו נפרדים",
        source_nikud: "וּכְבָר פֵּרַשְׁנוּ דְּהוּא מִלְּשׁוֹן הִתְכַּלְּלוּת שֶׁכֹּל שֵׁשֶׁת יְמֵי בְּרֵאשִׁית הָיוּ נִפְרָדִים",
        step_he: "השבת כהתכללות הבריאה",
      },
    ],
  };

  const topicsDoc: TopicsDocument = {
    schema_version: "1.0.0",
    facets: [{ facet_id: "concepts", label_he: "מושגים" }],
    topics: [
      {
        topic_id: "hitkallelut",
        facet_id: "concepts",
        term_he: "התכללות",
        glossary_definition_he: "אחדות הפרטים תחת נקודה כללית מאחדת.",
        occurrences: [{ maamar_id: "vayeshev-5671-01", seg_indices: [2] }],
      },
    ],
  };

  it("matches proclitic-wrapped clicks against pointed segments, concordance_terms.json, and topics", () => {
    const res = searchCorpusConcordance("וּבְהִתְכַּלְּלוּת", {
      currentMaamar: fixtureMaamar,
      topicsDoc,
      concordanceIndex: {
        maamar_ids: ["vayeshev-5671-01", "chanukah-5674-02"],
        terms: {
          התכללות: {
            df: 2,
            count: 5,
            occurrences: [
              [0, 2],
              [1, 3, "הארת נר חנוכה מביאה התכללות בעולמות"],
            ],
          },
        },
      },
    });

    assert.equal(res.topicMatches.length, 1);
    assert.equal(res.topicMatches[0]?.topic_id, "hitkallelut");
    assert.equal(res.hits.length, 2);
    const hit0 = res.hits[0];
    assert.ok(hit0);
    assert.equal(hit0.maamarId, "vayeshev-5671-01");
    assert.equal(hit0.match, "הִתְכַּלְּלוּת");
    assert.equal(hit0.isCurrentMaamar, true);
    assert.equal(res.hits[1]?.maamarId, "chanukah-5674-02");
    assert.equal(res.totalIndexFrequency, 5);
  });
});

describe("Sefaria HTML/URL sanitization & live Words/Topics API client", () => {
  it("strictly validates Sefaria HTTPS URLs and rejects XSS/open-redirect schemes", () => {
    assert.equal(validateSefariaUrl("/Berakhot.17a"), "https://www.sefaria.org/Berakhot.17a");
    assert.equal(
      validateSefariaUrl("https://sefaria.org/Genesis.1.1?lang=he"),
      "https://www.sefaria.org/Genesis.1.1?lang=he",
    );

    for (const malicious of [
      "javascript:alert(1)",
      "JAVASCRIPT:evil()",
      "data:text/html,<script>alert(1)</script>",
      "http://www.sefaria.org/Genesis.1",
      "//evil.example.com/Berakhot.17a",
      "https://www.sefaria.org.evil.com/Genesis.1",
      "https://user:pass@www.sefaria.org/Genesis.1",
      "/foo<script>",
      "",
      null,
    ]) {
      assert.equal(validateSefariaUrl(malicious), null, `Must reject URL: ${String(malicious)}`);
    }
  });

  it("strips script/style/svg/event-handler XSS payloads and produces safe declarative text runs", () => {
    const dirtyHtml =
      '<!-- comment --><script>window.pwned=1;</script><b>הִתְכַּלְּלוּת</b> — <i>inclusion</i>; see <a href="/Zohar.2.14a" onclick="alert(1)">Zohar 2:14a</a> &amp; <a href="javascript:alert(2)">bad link</a><svg onload="alert(3)"><text>hidden</text></svg><img src=x onerror=alert(4)>';

    const runs = sanitizeSefariaHtmlToRuns(dirtyHtml);
    const plain = sanitizeSefariaHtmlToPlainText(dirtyHtml);

    assert.equal(plain.includes("pwned"), false);
    assert.equal(plain.includes("hidden"), false);
    assert.equal(plain.includes("alert"), false);
    assert.equal(plain, "הִתְכַּלְּלוּת — inclusion; see Zohar 2:14a & bad link");

    const validLinks = runs.filter((r) => r.kind === "link");
    assert.equal(validLinks.length, 1);
    const link0 = validLinks[0];
    assert.ok(link0);
    assert.equal(link0.href, "https://www.sefaria.org/Zohar.2.14a");
    assert.equal(link0.text, "Zohar 2:14a");
  });

  it("probes proclitic candidates, caches hits in LRU, honors AbortSignal, and degrades offline without negative-caching", async () => {
    const calls: string[] = [];
    let failOffline = false;

    const fakeFetch = (url: string): Promise<MinimalFetchResponse> => {
      calls.push(url);
      if (failOffline) {
        return Promise.reject(new Error("ECONNREFUSED"));
      }
      if (url === buildSefariaWordsUrl("תורה", "Shem MiShmuel, Vayeshev 1:2")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve([
              {
                headword: "תּוֹרָה",
                parent_lexicon: "Jastrow",
                language_code: "heb",
                content: {
                  morphology: "n. f.",
                  senses: [
                    {
                      number: "1",
                      definition: '<i>instruction, law</i>, esp. <a href="/Deuteronomy.33.4">Torah</a><script>bad()</script>',
                    },
                  ],
                },
              },
            ]),
        });
      }
      if (url === buildSefariaTopicUrl("maharal")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              slug: "maharal",
              primaryTitle: { he: 'מהר"ל מפראג', en: "Maharal of Prague" },
              description: { he: "רבי יהודה ליווא בן בצלאל", en: "Rabbi Judah Loew" },
              properties: { birthYear: { value: 1520 }, deathYear: { value: 1609 } },
            }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve([]),
      });
    };

    const client = createSefariaLookupClient({ fetchImpl: fakeFetch, maxCacheEntries: 4 });

    // Offline failure returns status: "offline" and does NOT poison the LRU cache
    failOffline = true;
    const offlineRes = await client.lookupWord("וּבַתּוֹרָה", {
      lookupRef: "Shem MiShmuel, Vayeshev 1:2",
    });
    assert.equal(offlineRes.status, "offline");

    // Back online: probes candidates until "תורה" succeeds
    failOffline = false;
    calls.length = 0;
    const okRes = await client.lookupWord("וּבַתּוֹרָה", {
      lookupRef: "Shem MiShmuel, Vayeshev 1:2",
      maxCandidateProbes: 6,
    });
    assert.equal(okRes.status, "ok");
    assert.equal(okRes.matchedCandidate, "תורה");
    assert.equal(okRes.fromCache, false);
    const entry0 = okRes.entries[0];
    assert.ok(entry0);
    assert.equal(entry0.lexiconName, "Jastrow");
    assert.equal(entry0.senses[0]?.definitionText, "instruction, law, esp. Torah");

    // Repeat call resolves strictly from LRU cache with zero extra network fetches
    const callCountAfterFirst = calls.length;
    const cachedRes = await client.lookupWord("וּבַתּוֹרָה", {
      lookupRef: "Shem MiShmuel, Vayeshev 1:2",
      maxCandidateProbes: 6,
    });
    assert.equal(cachedRes.status, "ok");
    assert.equal(cachedRes.fromCache, true);
    assert.equal(calls.length, callCountAfterFirst);

    // Topics lookup + cache
    const topRes = await client.lookupTopic("maharal");
    assert.equal(topRes.status, "ok");
    assert.equal(topRes.topic.birthYear, 1520);
    assert.equal(topRes.topic.deathYear, 1609);

    // Pre-aborted signal short-circuits immediately
    const aborter = new AbortController();
    aborter.abort();
    const abortedRes = await client.lookupWord("שבת", { signal: aborter.signal });
    assert.equal(abortedRes.status, "aborted");
  });
});
