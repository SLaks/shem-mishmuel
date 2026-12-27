/**
 * Live-corpus cross-language contract smoke tests (`*.contract.ts`).
 *
 * Intentionally excluded from `npm run test:unit` so routine data edits never
 * fail or slow down pure TS unit tests. Run explicitly via `npm run test:contract`
 * when `schema/` or cross-boundary JSON engine parsers change.
 *
 * Rules: assert ONLY structural invariants (zero corruption, valid parse,
 * bounded scores, accurate chronology tiers) — NEVER exact counts or floors
 * like `kushyaTethers.length === 2` or `primaryQuoted >= 1700`.
 *
 * Both local dev and CI `web-checks` provision the locked `uv` `.venv`
 * (`./.github/actions/setup-python-uv`), so `runVenvPython` executes directly
 * against the real `smlib.*` / Pydantic v2 Python implementation with zero
 * special-casing or stdlib-only substitutes.
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import {
  DIST_ASSETS_HARD_LIMIT_BYTES,
  DIST_DATA_HARD_LIMIT_BYTES,
  DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES,
  assertHtmlEmbedsAllNonBundledHashes,
  buildDevAssetManifest,
  buildDevNonBundledUrlHashes,
} from "../../scripts/build-corpus-static.ts";
import { injectUrlHashesIntoHtml } from "../../web/hashed-url-registry.ts";
import { tokenizeClientQuery } from "../../web/search-matcher.ts";

import {
  buildExcerptHighlightRuns,
  type ExcerptHighlightRun,
} from "../../web/citation-highlight.ts";
import { buildCrossYearMatrixFromMaamarim } from "../../web/src/lib/crossYearMatrix.ts";
import {
  buildLineageTriadGenealogyRoots,
  buildMaamarArgumentBlueprint,
} from "../../web/src/lib/graphQuery.ts";
import {
  partitionMaamarApparatus,
  profileMaamarDifficulty,
  resolveReadingLensCapabilities,
} from "../../web/src/lib/readingLens.ts";
import {
  resolveSourceShardForRef,
  type SourcesManifestLookupDoc,
} from "../../web/src/lib/sourceSnippetLookup.ts";
import {
  BIUR_NOTE_KIND_LABELS,
  RHETORICAL_STANCE_META,
  resolveParallelStance,
  stanceLabelUi,
} from "../../web/src/lib/printParityTaxonomy.ts";
import { buildAnnotatedMakorNodes } from "../../web/src/reader/makorSegments.ts";
import type {
  GraphDocument,
  Maamar,
  SourcesDocument,
} from "../../web/src/types/corpus.ts";

const DATA_DIR = path.resolve(import.meta.dirname, "../../data");
const CORPUS_DIR = path.resolve(import.meta.dirname, "../../data/maamarim");
const GRAPH_PATH = path.resolve(import.meta.dirname, "../../data/indexes/graph.json");
const SOURCES_MANIFEST_PATH = path.resolve(
  import.meta.dirname,
  "../../data/indexes/sources_manifest.json",
);

function listJsonFiles(dir: string): string[] {
  return fs
    .readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() && entry.name.endsWith(".json"))
    .map((entry) => path.join(entry.parentPath, entry.name));
}

function joinRuns(runs: readonly ExcerptHighlightRun[]): string {
  return runs.map((r) => r.text).join("");
}

function runVenvPython(
  repoRoot: string,
  pyScript: string,
  args: readonly string[],
): string {
  const env = { ...process.env, PYTHONPATH: path.join(repoRoot, "scripts") };
  const venvCandidates = [
    path.join(repoRoot, ".venv", "bin", "python"),
    path.join(repoRoot, ".venv", "Scripts", "python.exe"),
  ];
  for (const bin of venvCandidates) {
    if (fs.existsSync(bin)) {
      return execFileSync(bin, ["-c", pyScript, ...args], { cwd: repoRoot, env, encoding: "utf8" });
    }
  }
  try {
    return execFileSync("uv", ["run", "--no-sync", "python", "-c", pyScript, ...args], {
      cwd: repoRoot,
      env,
      encoding: "utf8",
    });
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    if (code === "ENOENT") {
      throw new Error(
        "Locked Python .venv not found for cross-runtime contract tests; run `uv sync --locked` first.",
        { cause: err },
      );
    }
    throw err;
  }
}

describe("Live corpus contract smoke checks (structural invariants only)", () => {
  it("precomputed citation highlight spans partition losslessly across every shard", () => {
    const files = listJsonFiles(CORPUS_DIR);
    assert.ok(files.length > 0, "Expected at least one maamar shard in data/maamarim");

    for (const file of files) {
      const doc = JSON.parse(fs.readFileSync(file, "utf8")) as Maamar;
      for (const cit of doc.citations ?? []) {
        const excerpt = cit.canonical_excerpt_he ?? "";
        if (!excerpt.trim()) continue;
        const runs = buildExcerptHighlightRuns(excerpt, {
          quoteSpans: cit.quote_spans ?? null,
          diyukSpan: cit.diyuk_check?.diyuk_span ?? null,
        });
        for (const run of runs) {
          assert.ok(run.text.length > 0, `Empty run in ${doc.maamar_id} ${cit.citation_id}`);
        }
        assert.equal(joinRuns(runs), excerpt, `Corrupted text in ${doc.maamar_id} ${cit.citation_id}`);

        for (const anchor of cit.extra_anchors ?? []) {
          const anchorSpans = anchor.quote_spans ?? [];
          if (anchorSpans.length === 0) continue;
          const anchorExcerpt = anchor.excerpt_he || excerpt;
          const anchorRuns = buildExcerptHighlightRuns(anchorExcerpt, {
            quoteSpans: anchorSpans,
            diyukSpan: anchor.excerpt_he ? null : (cit.diyuk_check?.diyuk_span ?? null),
          });
          for (const run of anchorRuns) {
            assert.ok(run.text.length > 0, `Empty extra_anchor run in ${doc.maamar_id} ${cit.citation_id}`);
          }
          assert.equal(joinRuns(anchorRuns), anchorExcerpt, `Corrupted extra_anchor in ${doc.maamar_id} ${cit.citation_id}`);
        }
      }
    }
  });

  it("classifies Sfas Emes lineage triad roots in live graph.json as Tier 6", () => {
    const realGraph = JSON.parse(fs.readFileSync(GRAPH_PATH, "utf8")) as GraphDocument;
    const realRoots = buildLineageTriadGenealogyRoots(realGraph);
    const sfasEmesRoots = realRoots.filter((r) => r.displayHe.includes("שפת אמת"));
    for (const seRoot of sfasEmesRoots) {
      assert.equal(
        seRoot.tier,
        6,
        `Sfas Emes root ${seRoot.id} must be Tier 6, got ${String(seRoot.tier)}`,
      );
    }
  });

  it("parses and executes pure TS reader/graph engines over a real shard without structural errors", () => {
    const files = listJsonFiles(CORPUS_DIR).sort();
    const firstFile = files[0];
    assert.ok(firstFile);
    const maamar = JSON.parse(fs.readFileSync(firstFile, "utf8")) as Maamar;

    // Difficulty profiler & reading lens partition bounds
    const prof = profileMaamarDifficulty(maamar);
    assert.equal(prof.maamarId, maamar.maamar_id);
    assert.ok(prof.overallHeat >= 0 && prof.overallHeat <= 1);
    for (const sh of prof.segmentHeats) {
      assert.ok(sh.heat >= 0 && sh.heat <= 1);
      assert.ok(sh.rtDensity >= 0 && sh.rtDensity <= 1);
      assert.ok(sh.aramaicDensity >= 0 && sh.aramaicDensity <= 1);
    }
    const biurOnly = partitionMaamarApparatus(maamar, resolveReadingLensCapabilities(1));
    for (const part of Object.values(biurOnly)) {
      assert.equal(part.tziyun.citations.length, 0);
    }

    // Argument blueprint tether endpoints resolve to emitted nodes
    const bp = buildMaamarArgumentBlueprint(maamar);
    const nodeIds = new Set(bp.nodes.map((n) => n.id));
    for (const edge of bp.edges) {
      assert.ok(nodeIds.has(edge.fromNodeId), `Dangling edge from ${edge.fromNodeId}`);
      assert.ok(nodeIds.has(edge.toNodeId), `Dangling edge to ${edge.toNodeId}`);
    }

    // Cross-year matrix accepts real shard shape
    const matrix = buildCrossYearMatrixFromMaamarim([maamar]);
    assert.ok(Array.isArray(matrix.groups));

    // Makor node builder renders a body segment with citations cleanly with nikud/punct off
    const seg =
      maamar.segments.find(
        (s) => s.discourse_role !== "year_header" && (maamar.citations ?? []).some((c) => c.seg_index === s.seg_index),
      ) ?? maamar.segments[0];
    assert.ok(seg);
    const nodes = buildAnnotatedMakorNodes({
      segment: seg,
      citations: (maamar.citations ?? [])
        .filter((c) => c.seg_index === seg.seg_index)
        .map((c, idx) => ({ ...c, _num: idx + 1 })),
      selfRefs: (maamar.self_refs ?? []).filter((sr) => sr.seg_index === seg.seg_index),
      showNikud: false,
      showPunct: false,
    });
    assert.ok(nodes.length > 0);
  });

  it("maintains 1-for-1 cross-runtime parity between Python norm_client_query and JS tokenizeClientQuery", () => {
    const sampleQueries = [
      'רש"י על התורה',
      'זוה"ק בראשית',
      'ובש"ס שבת כ״א ע״ב',
      "ה' אלקים אמת",
      'מהר"ל מפראג — נר מצוה',
      "אור החיים הקדוש",
    ];
    const repoRoot = path.resolve(import.meta.dirname, "../..");
    const pyScript = [
      "import json, sys",
      "from smlib.hebrew_norm import norm_client_query",
      "qs = json.loads(sys.argv[1])",
      "print(json.dumps([norm_client_query(q) for q in qs], ensure_ascii=False))",
    ].join("; ");
    const pyOut = runVenvPython(repoRoot, pyScript, [JSON.stringify(sampleQueries)]);
    const pyParsed = JSON.parse(pyOut.trim()) as unknown[];
    const jsParsed = sampleQueries.map((q) => tokenizeClientQuery(q));
    assert.deepEqual(jsParsed, pyParsed);
  });

  it("validates TS asset_manifest against real Pydantic AssetManifestDocument, routes live source refs, and runs real evaluate_scale_budgets", () => {
    const devManifest = buildDevAssetManifest(DATA_DIR);
    assert.equal(devManifest.schema_version, "1.0.0");
    assert.ok(devManifest.total_files > 0);
    assert.ok(devManifest.total_bytes > 0);
    assert.equal("/data/indexes/sources.json" in devManifest.files, false);
    assert.equal("/data/indexes/sources_manifest.json" in devManifest.files, true);
    assert.equal("/data/indexes/graph.json" in devManifest.files, true);

    const sourcesManifest = JSON.parse(
      fs.readFileSync(SOURCES_MANIFEST_PATH, "utf8"),
    ) as SourcesManifestLookupDoc;
    const corpora = sourcesManifest.corpora ?? [];
    assert.ok(corpora.length > 0);

    for (const corp of corpora) {
      const corpusId = corp.corpus_id ?? corp.category ?? "";
      const relShard = corp.shard_path ?? corp.path ?? "";
      assert.ok(corpusId.length > 0 && relShard.length > 0);
      const shardKey = `/data/${relShard.replace(/^data\//, "")}`;
      assert.equal(
        shardKey in devManifest.files,
        true,
        `Missing source category shard ${shardKey} in synthesized asset_manifest`,
      );
      const shardAbs = path.resolve(DATA_DIR, "..", relShard);
      const shardDoc = JSON.parse(
        fs.readFileSync(shardAbs, "utf8"),
      ) as SourcesDocument;
      const sampleRef = shardDoc.corpora[0]?.books[0]?.loci[0]?.sefaria_ref;
      if (sampleRef !== undefined && sampleRef.length > 0) {
        const resolved = resolveSourceShardForRef(sourcesManifest, sampleRef);
        if (resolved !== null) {
          assert.equal(resolved.corpusId, corpusId);
        }
      }
    }

    const repoRoot = path.resolve(import.meta.dirname, "../..");
    const pyContractScript = [
      "import json, sys",
      "from pathlib import Path",
      "from smlib.schemas import AssetManifestDocument",
      "from smlib.scale_budgets import SCALE_BUDGET_RULES, evaluate_scale_budgets",
      "raw_manifest = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))",
      "validated = AssetManifestDocument.model_validate(raw_manifest)",
      "rep = evaluate_scale_budgets(repo_root=Path.cwd(), include_build_outputs=False)",
      "limits = {r.budget_id: r.hard_limit for r in SCALE_BUDGET_RULES}",
      "print(json.dumps({'validated_files': validated.total_files, 'rules_checked': len(rep.results), 'exceeded_count': len(rep.exceeded), 'limits': limits}))",
    ].join("; ");

    // Write synthesized devManifest to an OS temp file so large manifests never hit argv length limits at 68 sections
    const tmpManifestPath = path.join(
      fs.mkdtempSync(path.join(os.tmpdir(), "sm-contract-")),
      "asset_manifest.json",
    );
    let pyOutRaw: string;
    try {
      fs.writeFileSync(tmpManifestPath, JSON.stringify(devManifest), "utf8");
      pyOutRaw = runVenvPython(repoRoot, pyContractScript, [tmpManifestPath]);
    } finally {
      fs.rmSync(path.dirname(tmpManifestPath), { recursive: true, force: true });
    }

    const pyContract = JSON.parse(pyOutRaw.trim()) as {
      readonly validated_files: number;
      readonly rules_checked: number;
      readonly exceeded_count: number;
      readonly limits: Readonly<Record<string, number>>;
    };
    assert.equal(pyContract.validated_files, devManifest.total_files);
    assert.ok(pyContract.rules_checked >= 8);
    assert.equal(pyContract.exceeded_count, 0);
    assert.equal(pyContract.limits["dist_assets_bundle_ceiling"], DIST_ASSETS_HARD_LIMIT_BYTES);
    assert.equal(pyContract.limits["deployed_static_data_total_ceiling"], DIST_DATA_HARD_LIMIT_BYTES);
    assert.equal(
      pyContract.limits["dist_index_html_gzip_ceiling"],
      DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES,
    );

    // Verify 100% of live public/*, /sw.js, /data/asset_manifest.json, and /data/**/*.json URLs
    // match web/hashed-url-registry.ts and stamp cleanly into real index.html with zero unhashed links
    const devUrlHashes = buildDevNonBundledUrlHashes({
      rootDir: repoRoot,
      swCode: "// contract-sw-probe",
    });
    const rawIndexHtml = fs.readFileSync(path.join(repoRoot, "index.html"), "utf8");
    // Simulate Vite replacing /web/styles.css with fingerprinted /assets/main-contract1.css in build output
    const simulatedBuiltHtml = rawIndexHtml.replace(
      'href="/web/styles.css"',
      'href="/assets/main-contract1.css"',
    );
    const stampedHtml = injectUrlHashesIntoHtml(simulatedBuiltHtml, devUrlHashes);
    assertHtmlEmbedsAllNonBundledHashes(stampedHtml, "index.html", devUrlHashes);
  });

  it("citation verification.accuracy_scores stay within finite [0, 1] structural bounds", () => {
    const files = listJsonFiles(CORPUS_DIR);
    let scoredCount = 0;
    for (const file of files) {
      const doc = JSON.parse(fs.readFileSync(file, "utf8")) as Maamar;
      for (const cit of doc.citations ?? []) {
        const acc = cit.verification?.accuracy_scores;
        if (acc === undefined || acc === null) continue;
        scoredCount++;
        if (acc.composite_score !== undefined) {
          assert.ok(
            Number.isFinite(acc.composite_score) && acc.composite_score >= 0 && acc.composite_score <= 1,
            `Out-of-bounds composite_score in ${doc.maamar_id} ${cit.citation_id}`,
          );
        }
        const dims = acc.dimensions ?? {};
        for (const [dimName, val] of Object.entries(dims)) {
          assert.ok(
            typeof val === "number" && Number.isFinite(val) && val >= 0 && val <= 1,
            `Out-of-bounds ${dimName} in ${doc.maamar_id} ${cit.citation_id}`,
          );
        }
      }
    }
    assert.ok(scoredCount > 0, "Expected scored citations with verification.accuracy_scores");
  });

  it("enforces print-parity 3-axis parallel taxonomy, Band-2 biur_notes, and optional dossier/blueprint index contracts", () => {
    const files = listJsonFiles(CORPUS_DIR);
    const maamarIdSet = new Set<string>();
    for (const file of files) {
      const doc = JSON.parse(fs.readFileSync(file, "utf8")) as Maamar;
      maamarIdSet.add(doc.maamar_id);
      for (const seg of doc.segments) {
        for (const bn of seg.biur_notes ?? []) {
          assert.ok(bn.kind in BIUR_NOTE_KIND_LABELS, `Invalid biur_note kind ${bn.kind} in ${doc.maamar_id}`);
          assert.ok(bn.anchor_he.trim().length > 0, `Empty biur_note anchor in ${doc.maamar_id}`);
          assert.ok(bn.explanation_he.trim().length > 0, `Empty biur_note explanation in ${doc.maamar_id}`);
        }
      }
      for (const par of doc.parallels ?? []) {
        const stance = resolveParallelStance(par);
        assert.ok(stance in RHETORICAL_STANCE_META, `Invalid stance ${stance} in ${doc.maamar_id}`);
        assert.equal(stanceLabelUi("he", stance).includes("_"), false);
        assert.equal(stanceLabelUi("en", stance).includes("_"), false);
        if (par.target_work.reliability === "downstream_reception") {
          assert.notEqual(
            par.relationship_type,
            "lineage_root",
            `downstream_reception must never be marked lineage_root (${doc.maamar_id} ${par.parallel_id})`,
          );
        }
      }
    }

    const repoRoot = path.resolve(import.meta.dirname, "../..");
    const dossiersPath = path.join(DATA_DIR, "indexes", "sugya_dossiers.json");
    const bpMatchesPath = path.join(DATA_DIR, "indexes", "blueprint_matches.json");
    if (fs.existsSync(dossiersPath) && fs.existsSync(bpMatchesPath)) {
      const pyCheck = [
        "import json, sys",
        "from pathlib import Path",
        "from smlib.schemas import BlueprintMatchesDocument, SugyaDossiersDocument",
        "d_doc = SugyaDossiersDocument.model_validate(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))",
        "b_doc = BlueprintMatchesDocument.model_validate(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))",
        "print(json.dumps({'dossiers': d_doc.stats.dossier_count, 'matches': b_doc.stats.pair_count}))",
      ].join("; ");
      const out = JSON.parse(runVenvPython(repoRoot, pyCheck, [dossiersPath, bpMatchesPath]).trim()) as {
        readonly dossiers: number;
        readonly matches: number;
      };
      assert.ok(out.dossiers >= 0 && out.matches >= 0);
    }
  });
});
