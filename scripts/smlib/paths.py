"""Canonical repository and workspace filesystem paths (`smlib.paths`).

Single source of truth for *Shem MiShmuel* repository directories, corpus JSON paths,
local SQLite databases, and persisted registries so scripts stop repeating
`ROOT = Path(__file__).resolve().parent.parent` and derived constants.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
SCRIPTS_DIR: Path = REPO_ROOT / "scripts"
SCHEMA_DIR: Path = REPO_ROOT / "schema"
DATA_DIR: Path = REPO_ROOT / "data"
MAAMARIM_DIR: Path = DATA_DIR / "maamarim"
INDEXES_DIR: Path = DATA_DIR / "indexes"
AUDITS_DIR: Path = DATA_DIR / "audits"
MANIFEST_PATH: Path = DATA_DIR / "manifest.json"
UNRESOLVED_SOURCES_PATH: Path = DATA_DIR / "unresolved_sources.json"
GOLD_OVERRIDES_PATH: Path = DATA_DIR / "gold_overrides.json"

LOCAL_DB_DIR: Path = REPO_ROOT / "local_db"
SEFARIA_SQLITE_PATH: Path = LOCAL_DB_DIR / "sefaria.sqlite"
CITATION_GRAPH_SQLITE_PATH: Path = LOCAL_DB_DIR / "citation_graph.sqlite"
EMBEDDINGS_CACHE_SQLITE_PATH: Path = LOCAL_DB_DIR / "query_embedding_cache.sqlite"
PIPELINE_LEARNING_PATH: Path = LOCAL_DB_DIR / "pipeline_learning.json"
LEARNING_QUARANTINE_PATH: Path = LOCAL_DB_DIR / "learning_quarantine.json"
OFFLINE_ADJUDICATION_CACHE_PATH: Path = LOCAL_DB_DIR / "offline_adjudication_cache.json"
RT_OVERRIDES_PATH: Path = LOCAL_DB_DIR / "rashei_tevos_contextual_overrides.json"
NIKUD_CONTEXTUAL_OVERRIDES_PATH: Path = LOCAL_DB_DIR / "nikud_contextual_overrides.json"
NIKUD_RULES_PATH: Path = LOCAL_DB_DIR / "rabbinic_nikud_rules.json"
TYPO_OVERRIDES_PATH: Path = LOCAL_DB_DIR / "typo_overrides.json"
EXTERNAL_SOURCE_OVERRIDES_PATH: Path = LOCAL_DB_DIR / "external_source_overrides.json"
WORKS_REGISTRY_PATH: Path = LOCAL_DB_DIR / "works_registry.json"
AUTHORITY_CUES_REGISTRY_PATH: Path = LOCAL_DB_DIR / "authority_cues_registry.json"
COLLECTIVE_MOTIF_REGISTRY_PATH: Path = LOCAL_DB_DIR / "collective_motif_registry.json"
QUOTE_MEMORY_PATH: Path = LOCAL_DB_DIR / "corpus_quote_memory.json"
HIGHLIGHT_OVERRIDES_PATH: Path = LOCAL_DB_DIR / "citation_highlight_overrides.json"
ISSUES_LOG_PATH: Path = LOCAL_DB_DIR / "logs" / "pipeline_issues.jsonl"

ADAPTIVE_PATTERNS_SEED_PATH: Path = Path(__file__).resolve().parent / "adaptive_patterns_seed.json"

__all__ = [
    "REPO_ROOT",
    "SCRIPTS_DIR",
    "SCHEMA_DIR",
    "DATA_DIR",
    "MAAMARIM_DIR",
    "INDEXES_DIR",
    "AUDITS_DIR",
    "MANIFEST_PATH",
    "UNRESOLVED_SOURCES_PATH",
    "GOLD_OVERRIDES_PATH",
    "LOCAL_DB_DIR",
    "SEFARIA_SQLITE_PATH",
    "CITATION_GRAPH_SQLITE_PATH",
    "EMBEDDINGS_CACHE_SQLITE_PATH",
    "PIPELINE_LEARNING_PATH",
    "LEARNING_QUARANTINE_PATH",
    "OFFLINE_ADJUDICATION_CACHE_PATH",
    "RT_OVERRIDES_PATH",
    "NIKUD_CONTEXTUAL_OVERRIDES_PATH",
    "NIKUD_RULES_PATH",
    "TYPO_OVERRIDES_PATH",
    "EXTERNAL_SOURCE_OVERRIDES_PATH",
    "WORKS_REGISTRY_PATH",
    "AUTHORITY_CUES_REGISTRY_PATH",
    "COLLECTIVE_MOTIF_REGISTRY_PATH",
    "QUOTE_MEMORY_PATH",
    "HIGHLIGHT_OVERRIDES_PATH",
    "ISSUES_LOG_PATH",
    "ADAPTIVE_PATTERNS_SEED_PATH",
]
