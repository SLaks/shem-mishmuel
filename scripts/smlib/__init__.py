"""Shared, stdlib-first primitives (plus Pydantic v2 schemas) for Shem MiShmuel pipeline scripts.

Modules:
- `smlib.adaptive_learning` Post-Canary self-healing adaptive learning store (`pipeline_learning.json`).
- `smlib.adaptive_patterns` Seed-registry + adaptive-learning overlay loader for regexes and token lists.
- `smlib.audits_store`      Section-sharded verification audit reader & writer (`data/audits/`).
- `smlib.citation_actions`  Self-tuning Tier D/R/B citation flag action executor & rollback journal.
- `smlib.citation_graph`    Dedicated local vector+graph SQLite store (`citation_graph.sqlite`) with orthogonal `delta_vec`, online prototypes, and angle clusters.
- `smlib.hebrew_norm`       Unified Rabbinic/Aramaic normalization, stemming, abbreviations, gematria, excerpt centering.
- `smlib.hebrew_ref_data`   Canonical static Sefaria/Hebrew reference tables projected from `works_registry`.
- `smlib.hebrew_text`       Hebrew diacritic / punctuation normalization and raw-to-pointed offset projection.
- `smlib.works_registry`    Canonical 10-stream / 11-court work metadata registry (`local_db/works_registry.json`).
- `smlib.work_matcher`      Unified Sefer/work identity, external resolution, 83 Hilchot & 54 Parsha mapping, ref aliasing.
- `smlib.topic_matcher`     Order-independent topic clustering, synonym expansion, hybrid relatedness & mashal/topic graph.
- `smlib.citation_matcher`  Unified overlap scoring, FTS query extraction, zone anchor alignment, span closure & calibrated dense thresholds.
- `smlib.citation_scorer`   Multi-dimensional 8-factor citation accuracy scorer, status lattice & remediation queues.
- `smlib.chronology`        Chronological witness tiering (`TIER_TANAKH`..`TIER_MODERN`) and SQLite migration.
- `smlib.collective_motifs` Collective motif clustering, adaptive cue compilation, and Option C dual-layer builders.
- `smlib.editorial_sync`    Cross-layer editorial `punct_edits`/`sub_segments` sync, quote-core computation & parity check.
- `smlib.io`                Atomic text/JSON writes with Windows `PermissionError` retry and `open_sqlite`.
- `smlib.logging_utils`     Module loggers, `pipeline_issues.jsonl` recording, skip counters.
- `smlib.net`               Resilient HTTP client (pooled `httpx` / `urllib`, backoff, jitter, Retry-After, per-host limiter).
- `smlib.nikud_audit`       Deterministic `source_nikud` consonant-lock, unvocalized-token, phonological & homograph trap auditor.
- `smlib.obligation_ledger` Two-tier Reference Obligation Ledger, locator resolution & ratchet checks.
- `smlib.parallel`          Windows-spawn-safe `ProcessPoolExecutor` / `ThreadPoolExecutor` deterministic map & named-task helpers.
- `smlib.paths`             Canonical repo, data, local_db, SQLite, and registry path constants.
- `smlib.phase3_indexes`    Deterministic Phase 3 index builders (`biurei_musagim.json` and `era_and_lineage.json`).
- `smlib.pipeline_manifest` Declarative pipeline stage DAG, manual utility registry, and exhaustive script classification.
- `smlib.print_parity_apparatus` 14-category print-parity micro-resolvers, residual novelty gate, lineage collapse, SugyaDossiers & BlueprintMatches.
- `smlib.quote_worthiness` Adaptive quote-worthiness, 68-vol *Shem MiShmuel* contrastive prose log-odds, and concept-vs-glue classification.
- `smlib.red_flags`         Stop-the-Line red-flag clustering, circuit breakers, and pause reporting.
- `smlib.scale_budgets`     Declarative data, index, learning-store, and frontend bundle scale ratchets & sharding playbooks.
- `smlib.schemas`           Pydantic v2 typed contracts for blind verdicts, author decisions, zones, scale budgets, and girsa resolution.
- `smlib.sefaria_client`    Sefaria v1 texts client with cache envelopes and title-mismatch guard.
- `smlib.catalog`           Canonical 68-node catalog, stream/book metadata, sort keys, and enums.
- `smlib.batching`          UTF-8 byte-capped batch packing, tail-merging, and run-seed derivation.
- `smlib.blind`             Non-`assert` canary/pipeline gates, deterministic verdict loading, decoy injection.
- `smlib.corpus_commit`     Pre-validated, ordered atomic corpus commit (`shards -> indexes -> manifest`).
- `smlib.corpus_quote_memory` Auto-mined high-consensus corpus citation memory.
- `smlib.cross_year`        Deterministic cross-year evolution matrix (`5670-5686`) and Parsha<->Moed calendar bridges.
- `smlib.disciple_witnesses` Oral-master -> printed disciple-witness resolution (`Sefat Emet` for *Chidushei HaRim*, etc.) with adaptive learning.
- `smlib.watchdog`          Hang-detection heartbeats, slow-item warnings, and self-healing deadlines.
- `smlib.year_refs`         Offline Sefaria-chapter -> Hebrew-year map for *Sefat Emet* and *Shem MiShmuel*.

Import as `from smlib import hebrew_text` after putting `scripts/` on `sys.path`.
"""

from __future__ import annotations

__all__ = [
    "adaptive_learning",
    "adaptive_patterns",
    "audits_store",
    "batching",
    "blind",
    "catalog",
    "chronology",
    "citation_actions",
    "citation_graph",
    "citation_matcher",
    "citation_scorer",
    "collective_motifs",
    "corpus_commit",
    "corpus_quote_memory",
    "cross_year",
    "disciple_witnesses",
    "editorial_sync",
    "gold_overrides",
    "graph_predicates",
    "hebrew_norm",
    "hebrew_ref_data",
    "hebrew_text",
    "hybrid_witness",
    "io",
    "logging_utils",
    "net",
    "nikud_audit",
    "obligation_ledger",
    "offline_adjudication_cache",
    "parallel",
    "paths",
    "phase3_indexes",
    "pipeline_manifest",
    "print_parity_apparatus",
    "quote_worthiness",
    "red_flags",
    "scale_budgets",
    "schemas",
    "structural_crf",
    "theme_generalizer",
    "sefaria_client",
    "topic_matcher",
    "watchdog",
    "work_matcher",
    "works_registry",
    "year_refs",
]
