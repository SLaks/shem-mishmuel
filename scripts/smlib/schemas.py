"""Type-safe Pydantic v2 schemas for blind verdicts, author outputs, zone rules, and domain contracts.

Centralizes all inter-stage JSON field aliases (`"v"` / `"verdict"`, `"bid"` / `"blind_id"` / `"id"`,
`"src_claim"` / `"independent_source_claim_he"`, `"sc"` / `"scores"`, etc.) so validators,
Canary gates, mergers, and learning hooks operate on validated immutable attributes instead of
divergent ad-hoc dict lookups.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, TypeAlias

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from .hebrew_text import trim_word_boundary

JsonPrimitive: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonPrimitive | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject = dict[str, Any]
JsonArray = list[JsonObject]

__all__ = [
    "JsonPrimitive",
    "JsonValue",
    "JsonObject",
    "JsonArray",
    "BlindCitationVerdict",
    "ParallelScores",
    "ParallelBlindVerdict",
    "OptionCBlindVerdict",
    "SelfRefBlindVerdict",
    "TypoTriageVerdict",
    "TypoBlindVerdict",
    "ExpounderStage1Verdict",
    "ExpounderStage2Verdict",
    "VagueAuthorWitness",
    "VagueAuthorDecision",
    "CueAuthorDecision",
    "SelfRefAuthorDecision",
    "RTDisambiguationDecision",
    "HydeExpansionDecision",
    "InternalBlindKeyEntry",
    "AuditRecordEvaluation",
    "AuditRecord",
    "ZoneToken",
    "ZoneRule",
    "CitationZone",
    "ZoneCompatibilityOutcome",
    "DiscipleWitnessRule",
    "DiscipleWitnessMatch",
    "ExplicitQuoteCueWindow",
    "RerankSliceKey",
    "CoreCitationOutcome",
    "NikudRepairFeedback",
    "RTContextFeedback",
    "LearnedGereshException",
    "ExternalResolutionFeedback",
    "LearnedExternalResolution",
    "ExpounderFeedback",
    "GirsaResolution",
    "RangePlanTarget",
    "RangePlan",
    "RunScope",
    "ReviewDeterministicIssue",
    "ReviewShardSummary",
    "ReviewPacketEntry",
    "ReviewPacketManifest",
    "SpanEdgeFeedback",
    "HardNegativeCanaryRecord",
    "AuditGateSummary",
    "SCITE_CITATION_INTENTS",
    "GRAPH_NODE_KINDS",
    "GRAPH_EDGE_KINDS",
    "SciteCitationIntent",
    "GraphNodeKind",
    "GraphEdgeKind",
    "GraphTopologyNode",
    "GraphTopologyEdge",
    "GraphTopologyStats",
    "GraphTopologyDocument",
    "GraphDetailMaamarCard",
    "GraphDetailHalachaOccurrence",
    "GraphDetailHalachaBridge",
    "GraphDetailRarePairOccurrence",
    "GraphDetailExternalBridge",
    "GraphDetailRarePairBridge",
    "GraphDetailMashalOccurrence",
    "GraphDetailMashalCluster",
    "GraphDetailTriadNode",
    "GraphDetailLineageTriad",
    "GraphDetailExpounderSmOccurrence",
    "GraphDetailExternalExpounder",
    "GraphDetailAngleGroup",
    "GraphDetailCitationExpounder",
    "GraphDetailBeitAbbaCorpusRef",
    "GraphDetailBeitAbbaOccurrence",
    "GraphDetailBeitAbbaEcho",
    "GraphSectionDetailsShard",
    "KushyaAnchorRef",
    "KushyaMatrixOccurrenceModel",
    "KushyaMatrixClusterModel",
    "KushyaQuestionEntry",
    "KushyaIndexStats",
    "KushyaIndexDocument",
    "SourcesManifestBookSummary",
    "SourcesManifestCategory",
    "SourcesManifestDocument",
    "ConcordanceMaamarEntry",
    "ConcordanceOccurrence",
    "ConcordanceTermEntry",
    "ConcordanceTermsStats",
    "ConcordanceTermsDocument",
    "CITATION_CATEGORIES",
    "CitationCategory",
    "EXPOUNDER_STANCES",
    "ExpounderStance",
    "GIRSA_VARIANT_KINDS",
    "GirsaVariantKind",
    "CORRESPONDENCE_KINDS",
    "CorrespondenceKind",
    "CorrespondencePair",
    "CorrespondenceCard",
    "ExpoundingSourceEntry",
    "DiyukCheckModel",
    "HISTORICAL_ERA_IDS",
    "HistoricalEraId",
    "HistoricalEraBand",
    "CrossYearAnchor",
    "CROSS_YEAR_EVOLUTION_KINDS",
    "CrossYearEvolutionKind",
    "CrossYearEdgeProvenance",
    "CrossYearEdge",
    "CrossYearRow",
    "CrossYearGroupBasis",
    "CrossYearGroup",
    "CrossYearCalendarBridge",
    "CrossYearMatrixStats",
    "CrossYearMatrixDocument",
    "CrossYearBlindKeyEntry",
    "CrossYearBlindVerdict",
    "ExpounderV2BlindVerdict",
    "GirsaWordDiffAnalysis",
    "GirsaVariantBlindVerdict",
    "ImplicitAllusionBlindVerdict",
    "CorrespondenceBlindVerdict",
    "Phase2BlindKeyEntry",
    "Phase2EnrichmentTaskSummary",
    "Phase2EnrichmentReport",
    "MUSAG_DOMAINS",
    "MusagDomain",
    "MusagRootSource",
    "MusagCorpusOccurrence",
    "BiurMusagEntry",
    "BiureiMusagimStats",
    "BiureiMusagimDocument",
    "CuratedMusagRootSource",
    "CuratedBiurMusagEntry",
    "BiureiMusagimCuratedSeed",
    "YearMilestone",
    "EraContextCard",
    "DynastyMasterNode",
    "OralTraditionNote",
    "EraAndLineageStats",
    "EraAndLineageDocument",
    "EraAndLineageCuratedSeed",
    "load_range_plan",
    "extract_run_maamar_ids",
    "resolve_run_scope",
    "load_corpus_shards",
    "load_scoped_shards",
    "CitationDict",
    "SegmentDict",
    "ShardDict",
    "resolve_citation_mode_and_status",
    "extract_raw_verdict_fields",
    "ScaleBudgetMetric",
    "ScaleBudgetStatus",
    "AssetManifestFileEntry",
    "AssetManifestDocument",
    "ScaleBudgetRule",
    "ScaleBudgetCheckResult",
    "ScaleBudgetReport",
    "OtzariaTargetPreflightReport",
    "GoldOverrideEntry",
    "GoldOverridesDocument",
    "LearningQuarantineEntry",
    "LearningQuarantineDocument",
    "SplitLedgerParityReport",
    "OfflineAdjudicationRecord",
    "OfflineAdjudicationCacheDoc",
    "BlueprintTokenSpan",
    "BlueprintMoveEntry",
    "ThemeExemplarEntry",
]


def _coerce_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _coerce_claim_text(value: Any, *, max_len: int = 400) -> str:
    s = _coerce_str(value)
    return trim_word_boundary(s, max_len) if len(s) > max_len else s


def extract_raw_verdict_fields(raw: Mapping[str, Any]) -> tuple[str, str, str]:
    """Extract raw `(verdict_or_v, src_claim, tgt_claim)` aliases for diagnostic error reporting."""
    verd = _coerce_str(raw.get("verdict") if raw.get("verdict") is not None else raw.get("v"))
    src_c = _coerce_str(raw.get("src_claim_he") or raw.get("src_claim") or raw.get("independent_source_claim_he"))
    tgt_c = _coerce_str(
        raw.get("tgt_claim_he")
        or raw.get("tgt_claim")
        or raw.get("thesis_he")
        or raw.get("independent_target_claim_he")
    )
    return verd, src_c, tgt_c


class _StrictSchemaModel(BaseModel):
    """Base frozen Pydantic v2 schema model forbidding un-aliased/typo extra fields."""

    model_config = ConfigDict(frozen=True, populate_by_name=True, extra="forbid")


class _ExtensibleSchemaModel(BaseModel):
    """Base frozen Pydantic v2 schema model for persisted metadata/audit envelopes."""

    model_config = ConfigDict(frozen=True, populate_by_name=True, extra="allow")


class BlindCitationVerdict(_StrictSchemaModel):
    """Canonical verdict row for verdict-bearing citation blind stages (vague, cue, unresolved, standalone)."""

    blind_id: str = Field(
        min_length=1,
        validation_alias=AliasChoices("blind_id", "bid", "id", "vague_id", "cue_id", "item_id"),
    )
    verdict: Literal["accepted", "accepted_with_girsa_note", "marked_unconfirmed", "rejected"] = Field(
        validation_alias=AliasChoices("verdict", "v"),
    )
    src_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("independent_source_claim_he", "src_claim_he", "src_claim"),
    )
    tgt_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("independent_target_claim_he", "tgt_claim_he", "tgt_claim", "thesis_he"),
    )
    girsa_note_he: str = Field(
        default="",
        validation_alias=AliasChoices("girsa_note_he", "girsa_note", "girsa_variant_note_he", "girsa", "g"),
    )
    notes: str = Field(
        default="",
        validation_alias=AliasChoices("notes", "note", "reason_he"),
    )
    diyuk_phrase_in_sefaria: bool = Field(
        default=True,
        validation_alias=AliasChoices("diyuk_phrase_in_sefaria", "diyuk_in_sefaria", "diyuk_ok"),
    )
    cls: str = Field(default="")
    preferred_candidate: str = Field(default="")
    scores: ParallelScores | None = Field(default=None, validation_alias=AliasChoices("sc", "scores"))

    @field_validator("src_claim_he", "tgt_claim_he", mode="before")
    @classmethod
    def _clean_claim(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=400)

    @field_validator("blind_id", "girsa_note_he", "notes", "cls", "preferred_candidate", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @field_validator("diyuk_phrase_in_sefaria", mode="before")
    @classmethod
    def _clean_diyuk_ok(cls, value: Any) -> bool:
        return True if value is None else bool(value)

    @property
    def is_accepted(self) -> bool:
        return self.verdict in ("accepted", "accepted_with_girsa_note")

    @property
    def is_strictly_accepted(self) -> bool:
        return self.verdict == "accepted"

    @property
    def is_canary_false_accept(self) -> bool:
        """Any non-rejected verdict (including marked_unconfirmed / accepted_with_girsa_note) trips Canary gates."""
        return self.verdict != "rejected"

    def to_audit_fields(self) -> dict[str, str]:
        return {
            "independent_source_claim_he": self.src_claim_he,
            "independent_target_claim_he": self.tgt_claim_he,
            "verdict": self.verdict,
            "girsa_variant_note_he": self.girsa_note_he,
            "notes": self.notes,
        }


class ParallelScores(_StrictSchemaModel):
    """Strictly validated 3-subscore parallel evaluation rubric (`sa 0..2`, `cd 0..5`, `pv 0..3`, `total 0..10`)."""

    shared_anchor: StrictInt = Field(ge=0, le=2)
    conceptual_depth: StrictInt = Field(ge=0, le=5)
    pedagogical_value: StrictInt = Field(ge=0, le=3)
    total: StrictInt = Field(ge=0, le=10)

    @model_validator(mode="before")
    @classmethod
    def _normalize_array_or_dict(cls, raw: Any) -> Any:
        if isinstance(raw, (list, tuple)):
            if len(raw) != 3:
                raise ValueError(f"Compact parallel scores list must have length 3, got {len(raw)}")
            sa, cd, pv = raw
            if not all(isinstance(x, int) and not isinstance(x, bool) for x in (sa, cd, pv)):
                raise ValueError(f"Compact parallel scores must be 3 ints, got {raw!r}")
            return {
                "shared_anchor": sa,
                "conceptual_depth": cd,
                "pedagogical_value": pv,
                "total": sa + cd + pv,
            }
        if isinstance(raw, dict):
            req = ("shared_anchor", "conceptual_depth", "pedagogical_value", "total")
            missing = [k for k in req if k not in raw]
            if missing:
                raise ValueError(f"Parallel scores object missing required subscore field(s): {missing}")
            return raw
        raise ValueError(f"Parallel scores must be [sa, cd, pv] or scores dict, got {type(raw).__name__}")

    @model_validator(mode="after")
    def _check_sum(self) -> ParallelScores:
        expected = self.shared_anchor + self.conceptual_depth + self.pedagogical_value
        if self.total != expected:
            raise ValueError(
                f"scores.total ({self.total}) != shared_anchor+conceptual_depth+pedagogical_value ({expected})"
            )
        return self

    def passes_merge_threshold(self) -> bool:
        return self.conceptual_depth >= 2 and self.pedagogical_value >= 2 and self.total >= 6

    def triggers_canary_hallucination(self) -> bool:
        """Stricter Canary check: flags hallucinated conceptual depth even if pedagogical_value == 1."""
        return self.conceptual_depth >= 2 and self.total >= 6

    def to_scores_dict(self) -> dict[str, int]:
        return {
            "shared_anchor": int(self.shared_anchor),
            "conceptual_depth": int(self.conceptual_depth),
            "pedagogical_value": int(self.pedagogical_value),
            "total": int(self.total),
        }


class ParallelBlindVerdict(_StrictSchemaModel):
    """Step 6A score-only parallel blind verdict (`pbverdict_*.json`; intentionally has no `verdict` field)."""

    id: str = Field(min_length=1, validation_alias=AliasChoices("id", "bid", "blind_id"))
    src_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("src_claim_he", "src_claim", "independent_source_claim_he"),
    )
    tgt_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("tgt_claim_he", "tgt_claim", "thesis_he", "independent_target_claim_he"),
    )
    scores: ParallelScores = Field(validation_alias=AliasChoices("scores", "sc"))
    notes: str = Field(default="")
    verifier_tier: str = Field(
        default="blind-mashgiach", validation_alias=AliasChoices("_verifier_tier", "verifier_tier")
    )

    @field_validator("src_claim_he", "tgt_claim_he", mode="before")
    @classmethod
    def _clean_claim(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=400)

    @field_validator("id", "notes", "verifier_tier", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @property
    def passes_merge(self) -> bool:
        return self.scores.passes_merge_threshold()

    @property
    def triggers_canary(self) -> bool:
        return self.scores.triggers_canary_hallucination()


class OptionCBlindVerdict(_StrictSchemaModel):
    """Step 5 Option-C blind verdict row supporting `cls='cit'`, `cls='par'`, and `cls='theme'`."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("bid", "blind_id", "id"))
    cls: Literal["cit", "par", "theme"] = "cit"
    verdict: Literal["accepted", "accepted_with_girsa_note", "marked_unconfirmed", "rejected"] = Field(
        validation_alias=AliasChoices("v", "verdict"),
    )
    src_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("src_claim", "src_claim_he", "independent_source_claim_he"),
    )
    tgt_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("tgt_claim", "tgt_claim_he", "independent_target_claim_he"),
    )
    girsa_note_he: str = Field(
        default="",
        validation_alias=AliasChoices("girsa_note_he", "girsa_note", "girsa", "g"),
    )
    notes: str = Field(default="", validation_alias=AliasChoices("notes", "note"))
    diyuk_phrase_in_sefaria: bool = Field(
        default=True,
        validation_alias=AliasChoices("diyuk_ok", "diyuk_phrase_in_sefaria", "diyuk_in_sefaria"),
    )
    scores: ParallelScores | None = Field(default=None, validation_alias=AliasChoices("sc", "scores"))

    @field_validator("src_claim_he", "tgt_claim_he", mode="before")
    @classmethod
    def _clean_claim(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=400)

    @field_validator("blind_id", "girsa_note_he", "notes", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @field_validator("diyuk_phrase_in_sefaria", mode="before")
    @classmethod
    def _clean_diyuk_ok(cls, value: Any) -> bool:
        return True if value is None else bool(value)

    @model_validator(mode="after")
    def _validate_class_fields(self) -> OptionCBlindVerdict:
        if self.cls == "par":
            if self.verdict not in ("accepted", "rejected"):
                raise ValueError(f"Option-C parallel verdict must be accepted|rejected, got {self.verdict!r}")
            if self.scores is None:
                raise ValueError("Option-C parallel verdict requires complete ParallelScores ('sc' or 'scores')")
        elif self.cls == "theme":
            if self.verdict not in ("accepted", "rejected"):
                raise ValueError(f"Option-C theme verdict must be accepted|rejected, got {self.verdict!r}")
        return self

    @property
    def is_canary_false_accept(self) -> bool:
        return self.verdict != "rejected"

    def passes_parallel_merge(self) -> bool:
        return self.verdict == "accepted" and self.scores is not None and self.scores.passes_merge_threshold()


class SelfRefBlindVerdict(_StrictSchemaModel):
    """Step 6E inline self-reference blind verdict (`srbverdict_*.json`)."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    verdict: Literal["accepted", "rejected"] = Field(validation_alias=AliasChoices("verdict", "v"))
    src_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("src_claim_he", "src_claim", "independent_source_claim_he"),
    )
    tgt_claim_he: str = Field(
        default="",
        validation_alias=AliasChoices("tgt_claim_he", "tgt_claim", "independent_target_claim_he"),
    )
    notes: str = Field(default="", validation_alias=AliasChoices("notes", "note"))

    @field_validator("src_claim_he", "tgt_claim_he", mode="before")
    @classmethod
    def _clean_claim(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=400)

    @field_validator("blind_id", "notes", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @property
    def is_accepted(self) -> bool:
        return self.verdict == "accepted"

    @property
    def is_canary_false_accept(self) -> bool:
        return self.verdict != "rejected"


class TypoTriageVerdict(_StrictSchemaModel):
    """Step 6D Stage 1 typo triage decision (`tverdict_*.json`)."""

    tid: str = Field(min_length=1, validation_alias=AliasChoices("tid", "id"))
    decision: Literal["confirmed_typo", "nikud_only", "false_positive"]
    suggested_he: str = Field(default="")
    kind: str = Field(default="")
    note_he: str = Field(default="")
    suggested_nikud: str = Field(default="")
    fixed_nikud: str = Field(default="")
    reason_he: str = Field(default="")

    @field_validator(
        "tid",
        "suggested_he",
        "kind",
        "note_he",
        "suggested_nikud",
        "fixed_nikud",
        "reason_he",
        mode="before",
    )
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class TypoBlindVerdict(_StrictSchemaModel):
    """Step 6D Stage 2 blind typo verification (`tbverdict_*.json`)."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("bid", "blind_id", "id"))
    verdict: Literal["accepted", "rejected"] = Field(validation_alias=AliasChoices("v", "verdict"))
    context_reading_he: str = Field(default="")
    suggested_he: str = Field(default="")
    kind: str = Field(default="")
    note_he: str = Field(default="")
    notes: str = Field(default="")

    @field_validator("blind_id", "context_reading_he", "suggested_he", "kind", "note_he", "notes", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @property
    def is_accepted(self) -> bool:
        return self.verdict == "accepted"

    @property
    def is_canary_false_accept(self) -> bool:
        return self.verdict != "rejected"


class ExpounderStage1Verdict(_StrictSchemaModel):
    """Expounder Stage 1 fast flash triage verdict (`es1verdict_*.json`)."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("bid", "blind_id", "id"))
    pass_to_s2: bool
    reason_short: str = Field(default="")

    @field_validator("blind_id", "reason_short", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class ExpounderStage2Verdict(_StrictSchemaModel):
    """Expounder Stage 2 Canary-gated blind verdict (`es2verdict_*.json`)."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("bid", "blind_id", "id"))
    verdict: Literal["accepted", "rejected"] = Field(validation_alias=AliasChoices("v", "verdict"))
    relationship_tier: Literal["primary_expounder", "parallel_drasha"] = Field(default="primary_expounder")
    angle_label_he: str = Field(default="")
    one_line_note_he: str = Field(default="")
    notes: str = Field(default="")

    @field_validator("blind_id", "angle_label_he", "one_line_note_he", "notes", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @property
    def is_accepted(self) -> bool:
        return self.verdict == "accepted"

    @property
    def is_canary_false_accept(self) -> bool:
        return self.verdict != "rejected"


class VagueAuthorWitness(_StrictSchemaModel):
    """Additional witness selected by a Step 6B vague-author worker."""

    sefaria_ref: str = Field(min_length=1)
    relation_to_primary: Literal["originator", "independent", "echoes_earlier", "same_lineage"]
    note_he: str = Field(min_length=1)

    @field_validator("sefaria_ref", "note_he", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class VagueAuthorDecision(_StrictSchemaModel):
    """Step 6B vague-attribution author decision (`vauthored_*.json`)."""

    vague_id: str = Field(min_length=1)
    resolution: Literal["sefaria_match", "external_print", "unresolved"]
    selected_sefaria_ref: str = Field(default="")
    external_title_he: str = Field(default="")
    external_title_en: str = Field(default="")
    attribution_note_he: str = Field(default="")
    motif_id: str = Field(default="")
    reason_he: str = Field(default="")
    citation_mode: Literal["direct_quote", "paraphrase", "explicit_locus", "implicit_allusion", "composite_quote"] = (
        "paraphrase"
    )
    member_vague_ids: list[str] = Field(default_factory=list)
    additional_witnesses: list[VagueAuthorWitness] = Field(default_factory=list)

    @field_validator(
        "vague_id",
        "selected_sefaria_ref",
        "external_title_he",
        "external_title_en",
        "attribution_note_he",
        "motif_id",
        "reason_he",
        mode="before",
    )
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @field_validator("citation_mode", mode="before")
    @classmethod
    def _clean_mode(cls, value: Any) -> str:
        return _coerce_str(value) or "paraphrase"

    @model_validator(mode="after")
    def _validate_resolution_targets(self) -> VagueAuthorDecision:
        if self.resolution == "sefaria_match" and not self.selected_sefaria_ref:
            raise ValueError(
                "VagueAuthorDecision with resolution='sefaria_match' requires non-empty selected_sefaria_ref"
            )
        if self.resolution == "external_print" and not self.external_title_he:
            raise ValueError(
                "VagueAuthorDecision with resolution='external_print' requires non-empty external_title_he"
            )
        return self


class CueAuthorDecision(_StrictSchemaModel):
    """Authority-cue author decision (`caauthored_*.json`)."""

    cue_id: str = Field(min_length=1)
    resolution: Literal["sefaria_match", "external_print", "non_citational"]
    w_start: int | None = None
    w_end: int | None = None
    selected_sefaria_ref: str = Field(default="")
    external_title_he: str = Field(default="")
    citation_mode: str = Field(default="")
    reason_he: str = Field(default="")
    notes: str = Field(default="")

    @field_validator(
        "cue_id", "selected_sefaria_ref", "external_title_he", "citation_mode", "reason_he", "notes", mode="before"
    )
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)

    @model_validator(mode="after")
    def _validate_resolution_and_span(self) -> CueAuthorDecision:
        if self.w_start is not None and self.w_end is not None and self.w_start > self.w_end:
            raise ValueError(f"CueAuthorDecision span w_start ({self.w_start}) > w_end ({self.w_end})")
        if self.resolution == "sefaria_match" and not self.selected_sefaria_ref:
            raise ValueError(
                "CueAuthorDecision with resolution='sefaria_match' requires non-empty selected_sefaria_ref"
            )
        if self.resolution == "external_print" and not self.external_title_he:
            raise ValueError("CueAuthorDecision with resolution='external_print' requires non-empty external_title_he")
        return self


class SelfRefAuthorDecision(_StrictSchemaModel):
    """Step 6E inline self-reference author decision (`srauthored_*.json`)."""

    sref_id: str = Field(min_length=1)
    pick: StrictInt = Field(ge=-1)
    reason_he: str = Field(default="")

    @field_validator("sref_id", "reason_he", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class RTDisambiguationDecision(_StrictSchemaModel):
    """Step 6F rashei-tevos disambiguation decision (`rtauthored_*.json`)."""

    item_id: str = Field(min_length=1, validation_alias=AliasChoices("item_id", "id"))
    expanded_he: str = Field(min_length=1, validation_alias=AliasChoices("expanded_he", "exp"))

    @field_validator("item_id", "expanded_he", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class HydeExpansionDecision(_StrictSchemaModel):
    """HyDE unresolved-citation expansion output."""

    uid: str = Field(min_length=1)
    claim_he: str = Field(min_length=1)
    hypotheses_he: list[str] = Field(min_length=1, max_length=4)
    pasuk_hints: list[str] = Field(default_factory=list)
    oral_vs_written_hint: Literal["likely_printed_work", "likely_oral_table_talk", "uncertain"] | None = None

    @field_validator("uid", "claim_he", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class InternalBlindKeyEntry(_ExtensibleSchemaModel):
    """Metadata entry inside blind internal key maps (`internal_mapping`, `blind_items_meta`, `by_bid`)."""

    object_id: str = Field(default="")
    connection_class: str = Field(default="citation")
    is_canary: bool = Field(default=False)
    shem_mishmuel_ref: str = Field(default="")
    candidate_sefaria_ref: str = Field(default="", validation_alias=AliasChoices("candidate_sefaria_ref", "tgt_ref"))
    ngram_overlap: float = Field(default=0.0)
    payload_hash: str = Field(default="")

    @field_validator("is_canary", mode="before")
    @classmethod
    def _clean_canary(cls, value: Any) -> bool:
        return bool(value)


class AuditRecordEvaluation(_ExtensibleSchemaModel):
    """Typed `blind_agent_evaluation` payload inside persisted `data/audits/` records."""

    verifier_model_tier: str = Field(default="blind-mashgiach")
    independent_source_claim_he: str = Field(default="")
    independent_target_claim_he: str = Field(default="")
    scores: dict[str, int] = Field(default_factory=dict)
    notes: str = Field(default="")

    @field_validator(
        "verifier_model_tier", "independent_source_claim_he", "independent_target_claim_he", "notes", mode="before"
    )
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _coerce_str(value)


class AuditRecord(_ExtensibleSchemaModel):
    """Typed persisted audit record stored in `data/audits/*.json`."""

    audit_id: str = Field(min_length=1)
    connection_class: str = Field(min_length=1)
    target_object_id: str = Field(default="")
    verdict: Literal["accepted", "accepted_with_girsa_note", "marked_unconfirmed", "rejected"]
    blind_agent_evaluation: AuditRecordEvaluation | None = None


class ZoneToken(_StrictSchemaModel):
    """Token inside a source segment used by `citation_zone_matcher`."""

    w: int
    raw: str
    cs: int
    ce: int
    cons: str

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class ZoneRule(_StrictSchemaModel):
    """Generic registry- and learning-backed compatibility rule for one citation zone."""

    zone_id: str = Field(min_length=1)
    cues: frozenset[str] = Field(default_factory=frozenset)
    allowed_sefaria_prefixes: tuple[str, ...] = Field(default=())
    allowed_categories: frozenset[str] = Field(default_factory=frozenset)
    allow_embedded_tanach: bool = True
    allow_unrestricted: bool = False
    is_explicit: bool = True
    enforce_hilchot_specificity: bool = False
    merge_window: int = 3
    merge_into_zones: tuple[str, ...] = Field(default=())
    authority_id: str = ""


class CitationZone(_StrictSchemaModel):
    """Partitioned citation zone inside a segment."""

    z_idx: int
    start_w: int
    end_w: int
    cs: int
    ce: int
    cue_kind: str
    cue_tok: str
    locus_text: str
    authority_id: str = ""

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class ZoneCompatibilityOutcome(_StrictSchemaModel):
    """Post-Canary outcome feeding adaptive citation-zone cue & compatibility learning."""

    zone_id: str = Field(min_length=1)
    cue_tok: str = Field(default="")
    sefaria_ref: str = Field(min_length=1)
    category: str = Field(default="")
    accepted: bool
    maamar_id: str = Field(default="")


class DiscipleWitnessRule(_StrictSchemaModel):
    """Registry-backed mapping from an oral master or alternate-title recension to printed Sefaria witnesses."""

    master_id: str = Field(min_length=1)
    master_he: str = Field(min_length=1)
    rule_kind: Literal["disciple_carrier", "parallel_redaction"] = "disciple_carrier"
    category: str = Field(default="acharonim_chassidus")
    cited_work_he: str = Field(default="")
    aliases_he: tuple[str, ...] = Field(default=())
    disciple_sefaria_prefixes: tuple[str, ...] = Field(default=())
    attribution_markers_he: tuple[str, ...] = Field(default=())


class DiscipleWitnessMatch(_StrictSchemaModel):
    """Resolved printed disciple or parallel-redaction witness preserving an attributed teaching."""

    master_id: str = Field(min_length=1)
    rule_kind: Literal["disciple_carrier", "parallel_redaction"] = "disciple_carrier"
    category: str = Field(default="acharonim_chassidus")
    sefaria_ref: str = Field(min_length=1)
    he_ref: str = Field(default="")
    sefaria_url: str = Field(default="")
    canonical_excerpt_he: str = Field(default="")
    overlap_stems: int = Field(ge=0)
    overlap_ratio: float = Field(default=0.0, ge=0.0)
    has_attribution_marker: bool = False
    attribution_note_he: str = Field(default="")
    score: float = Field(ge=0.0)
    learned: bool = False


class ExplicitQuoteCueWindow(_StrictSchemaModel):
    """Typed multi-stratum explicit quote-introducer window harvested from segment prose."""

    stratum_id: Literal["tanach", "rabbinic", "liturgy_targum"]
    cue_char_start: int = Field(ge=0)
    cue_char_end: int = Field(ge=0)
    cue_surface_he: str = Field(min_length=1)
    target_categories: tuple[str, ...] = Field(default=())
    target_prefixes: tuple[str, ...] = Field(default=())
    tokens: tuple[tuple[int, int, str, str], ...] = Field(default=())
    stopped_gloss_token: str = Field(default="")


class RerankSliceKey(_StrictSchemaModel):
    """Content-addressed cache key for `citation_rerank_cache` preventing query-slice collisions."""

    model_name: str = Field(min_length=1)
    source_table: str = Field(min_length=1)
    ref_key: str = Field(min_length=1)
    chunk_idx: int = Field(ge=0)
    text_sha256: str = Field(min_length=8)


class CoreCitationOutcome(_StrictSchemaModel):
    """Typed feedback record passed into `AdaptiveLearningStore.record_core_citation_feedback`."""

    maamar_id: str = Field(default="")
    sefaria_ref: str = Field(default="")
    anchor_text: str = Field(default="")
    verdict: str = Field(default="")
    usage_role: str = Field(default="proof_text")
    old_ref: str = Field(default="")
    reason: str = Field(default="")


class GirsaResolution(_StrictSchemaModel):
    """Resolved `(citation_mode, verification_status, girsa_variant_note_he)` respecting Note 50 status lattice."""

    citation_mode: Literal["direct_quote", "composite_quote", "paraphrase", "implicit_allusion", "explicit_locus"]
    verification_status: Literal[
        "verified_exact",
        "verified_girsa_variant",
        "verified_paraphrase",
        "unconfirmed_marked_circle",
    ]
    girsa_variant_note_he: str | None = None


def resolve_citation_mode_and_status(
    *,
    citation_mode: str,
    overlap: float,
    verdict: str,
    girsa_note_he: str = "",
    has_quote_cues: bool = False,
    has_anchored_quote: bool = False,
) -> GirsaResolution:
    """Enforce consistent `(citation_mode, verification.status, girsa_variant_note_he)` across all mergers.

    Rules:
    - Preserve `explicit_locus` and `composite_quote` modes when given.
    - Keep/promote to `direct_quote` when `overlap >= 0.85` OR (`overlap >= 0.72` with explicit quote
      cues/introducers OR blind `accepted_with_girsa_note` + anchored quote span) when mode is not `implicit_allusion`.
    - Emit `verified_girsa_variant` ONLY when `citation_mode in ("direct_quote", "composite_quote")` and
      `girsa_note_he` is non-empty; otherwise strip `girsa_variant_note_he` on `paraphrase` / `implicit_allusion`
      and map `accepted_with_girsa_note -> verified_paraphrase`.
    """
    clean_note = _coerce_str(girsa_note_he)
    raw_mode = _coerce_str(citation_mode) or "paraphrase"
    mode: Literal["direct_quote", "composite_quote", "paraphrase", "implicit_allusion", "explicit_locus"]
    if raw_mode == "direct_quote":
        mode = "direct_quote"
    elif raw_mode == "composite_quote":
        mode = "composite_quote"
    elif raw_mode == "implicit_allusion":
        mode = "implicit_allusion"
    elif raw_mode == "explicit_locus":
        mode = "explicit_locus"
    else:
        mode = "paraphrase"

    if mode == "paraphrase":
        if overlap >= 0.85 or (
            overlap >= 0.72 and (has_quote_cues or (verdict == "accepted_with_girsa_note" and has_anchored_quote))
        ):
            mode = "direct_quote"

    if verdict == "marked_unconfirmed":
        return GirsaResolution(
            citation_mode=mode,
            verification_status="unconfirmed_marked_circle",
            girsa_variant_note_he=clean_note or None,
        )

    is_quote_mode = mode in ("direct_quote", "composite_quote")
    if is_quote_mode:
        if verdict == "accepted_with_girsa_note" and clean_note:
            return GirsaResolution(
                citation_mode=mode,
                verification_status="verified_girsa_variant",
                girsa_variant_note_he=clean_note,
            )
        return GirsaResolution(
            citation_mode=mode,
            verification_status="verified_exact",
            girsa_variant_note_he=clean_note or None,
        )

    # paraphrase / implicit_allusion / explicit_locus: never emit verified_girsa_variant or dangling girsa note
    return GirsaResolution(
        citation_mode=mode,
        verification_status="verified_paraphrase",
        girsa_variant_note_he=None,
    )


class CitationDict(TypedDict, total=False):
    id: str
    sefaria_ref: str
    he_ref: str
    category: str
    citation_mode: str
    usage_role: str
    source_provider: str
    source_text_available: bool
    unresolved_source_id: str
    source_anchor: dict[str, Any]
    extra_anchors: list[dict[str, Any]]
    verification: dict[str, Any]


class SegmentDict(TypedDict, total=False):
    seg_id: str
    source_raw: str
    source_nikud: str
    punct_edits: list[dict[str, Any]]
    sub_segments: list[dict[str, Any]]
    elucidation_he: str


class ShardDict(TypedDict, total=False):
    maamar_id: str
    section_id: str
    volume_id: str
    title_he: str
    year_he: str
    year_num: int
    segments: list[SegmentDict]
    citations: list[CitationDict]
    parallels: list[dict[str, Any]]


class RangePlanTarget(BaseModel):
    """Single Sefaria node target inside `range_plan.json` (emitted by `resolve_range.py`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sefaria_node: str = ""
    sefaria_book_ref: str = ""
    section_id: str
    volume_id: str = ""
    section_type: str = ""
    order: int = 0
    title_he: str = ""
    chapter_start: int | None = None
    chapter_end: int | None = None
    header_filter_regex: str | None = None
    virtual_occasion_tag: str | None = None
    year_min: int | None = None
    year_max: int | None = None


class RangePlan(BaseModel):
    """Strict Pydantic v2 contract for `<run_dir>/range_plan.json`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str = ""
    created_at: str = ""
    requested_range: str = ""
    requested_years: tuple[int, int] | list[int] | None = None
    index_cache_present: bool = False
    targets: tuple[RangePlanTarget, ...] = ()

    @property
    def section_ids(self) -> frozenset[str]:
        return frozenset(t.section_id for t in self.targets if t.section_id)


class RunScope(BaseModel):
    """Resolved shard paths and maamar IDs for a `--run-dir` invocation."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    run_id: str
    run_dir: Path
    plan: RangePlan
    section_ids: frozenset[str]
    maamar_ids: frozenset[str]
    shard_paths: tuple[Path, ...]


def load_range_plan(run_dir: Path) -> RangePlan:
    """Load and validate `<run_dir>/range_plan.json` into a typed `RangePlan`."""
    from .io import read_json

    plan_path = Path(run_dir) / "range_plan.json"
    if not plan_path.is_file():
        raise FileNotFoundError(f"Missing range_plan.json in {run_dir}")
    raw = read_json(plan_path)
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid range_plan.json in {run_dir}: expected JSON object")
    if not raw.get("run_id"):
        raw = {**raw, "run_id": Path(run_dir).name}
    return RangePlan.model_validate(raw)


class NikudRepairFeedback(_StrictSchemaModel):
    """Typed nikud repair feedback record for `AdaptiveLearningStore` (`nikud` pipeline)."""

    source_id: str = Field(default="user_report", min_length=1)
    bad_pointed: str = ""
    good_pointed: str = ""
    direction: Literal["", "prev", "next"] = ""
    core_cons: str = ""
    neighbor_cons: str = ""
    target_pointed: str = ""
    match_proclitics: bool = False
    allow_proclitics: bool = False
    example: str = ""
    pin: bool | None = None


class RTContextFeedback(_StrictSchemaModel):
    """Typed contextual rashei-tevos disambiguation feedback record for `AdaptiveLearningStore`."""

    maamar_id: str = Field(min_length=1)
    abbr: str = Field(min_length=1)
    expanded_he: str = ""
    prev_tok: str = ""
    next_tok: str = ""
    accepted: bool = True
    allow_proclitics: bool = True
    left_ctx_required: tuple[str, ...] = ()
    example: str = ""


class LearnedGereshException(_StrictSchemaModel):
    """Typed dynamically learned irregular geresh expansion rule in `AdaptiveLearningStore`."""

    abbr: str = Field(min_length=1)
    expanded_he: str = Field(min_length=1)
    allow_proclitics: bool = True
    left_ctx_required: tuple[str, ...] = ()


class ExternalResolutionFeedback(_StrictSchemaModel):
    """Typed external-source resolution outcome for `AdaptiveLearningStore` (`external_sources` pipeline)."""

    maamar_id: str = ""
    display_ref_he: str = Field(min_length=1)
    sefaria_ref: str = Field(min_length=1)
    source_provider: str = ""
    category: str = ""
    anchor_text: str = ""
    accepted: bool = True


class LearnedExternalResolution(_StrictSchemaModel):
    """Typed promoted/pinned external resolution payload retrieved from `AdaptiveLearningStore`."""

    display_ref_he: str = Field(min_length=1)
    sefaria_ref: str = Field(min_length=1)
    source_provider: str = ""
    category: str = ""


class ExpounderFeedback(_StrictSchemaModel):
    """Typed post-Canary Stage 2 expounder verification outcome for `AdaptiveLearningStore`."""

    maamar_id: str = ""
    base_ref: str = Field(min_length=1)
    cand_ref: str = Field(min_length=1)
    accepted: bool = False
    angle_label_he: str = ""


def extract_run_maamar_ids(run_dir: Path) -> set[str]:
    """Extract explicit maamar IDs from `deterministic_packets.json` (list or dict) or `split_units.json`."""
    from .io import read_json

    mids: set[str] = set()
    pkt_path = run_dir / "deterministic_packets.json"
    if pkt_path.is_file():
        pkt_raw = read_json(pkt_path)
        rows = pkt_raw if isinstance(pkt_raw, list) else (pkt_raw.get("packets") if isinstance(pkt_raw, dict) else None)
        if isinstance(rows, list):
            for p in rows:
                if isinstance(p, dict) and p.get("maamar_id"):
                    mids.add(str(p["maamar_id"]))
    if not mids:
        units_path = run_dir / "split_units.json"
        if units_path.is_file():
            u_raw = read_json(units_path)
            u_rows = u_raw if isinstance(u_raw, list) else (u_raw.get("units") if isinstance(u_raw, dict) else None)
            if isinstance(u_rows, list):
                for u in u_rows:
                    if isinstance(u, dict) and u.get("maamar_id"):
                        mids.add(str(u["maamar_id"]))
    return mids


_extract_run_maamar_ids = extract_run_maamar_ids


def resolve_run_scope(run_dir: Path, maamarim_dir: Path) -> RunScope:
    """Resolve the exact target shards for `<run_dir>` using typed `RangePlan` + optional packets/split units."""
    rdir = Path(run_dir)
    mdir = Path(maamarim_dir)
    plan = load_range_plan(rdir)
    section_ids = plan.section_ids
    packet_mids = _extract_run_maamar_ids(rdir)

    matched_paths: list[Path] = []
    if mdir.is_dir():
        for sec_id in sorted(section_ids):
            sec_dir = mdir / sec_id
            if not sec_dir.is_dir():
                continue
            for sp in sorted(sec_dir.glob("*.json")):
                if packet_mids and sp.stem not in packet_mids:
                    continue
                matched_paths.append(sp)

    resolved_mids = frozenset(sp.stem for sp in matched_paths) | frozenset(packet_mids)
    return RunScope(
        run_id=plan.run_id,
        run_dir=rdir,
        plan=plan,
        section_ids=section_ids,
        maamar_ids=resolved_mids,
        shard_paths=tuple(matched_paths),
    )


def load_corpus_shards(maamarim_dir: Path) -> dict[str, tuple[Path, dict[str, Any]]]:
    """Deterministically load all corpus shards under `maamarim_dir` as `{maamar_id: (path, doc)}`."""
    from .io import read_json

    out: dict[str, tuple[Path, dict[str, Any]]] = {}
    mdir = Path(maamarim_dir)
    if not mdir.is_dir():
        return out
    for sp in sorted(mdir.rglob("*.json")):
        doc = read_json(sp)
        if isinstance(doc, dict):
            mid = str(doc.get("maamar_id") or sp.stem)
            out[mid] = (sp, doc)
    return out


def load_scoped_shards(
    maamarim_dir: Path,
    *,
    run_dir: Path | None = None,
    all_shards: bool = False,
) -> dict[str, tuple[Path, dict[str, Any]]]:
    """Load shards scoped to `<run_dir>` (via `resolve_run_scope` when `range_plan.json` exists) or all shards."""
    from .io import read_json

    mdir = Path(maamarim_dir)
    if all_shards or run_dir is None:
        return load_corpus_shards(mdir)
    rdir = Path(run_dir)
    if (rdir / "range_plan.json").is_file():
        scope = resolve_run_scope(rdir, mdir)
        out: dict[str, tuple[Path, dict[str, Any]]] = {}
        for sp in scope.shard_paths:
            doc = read_json(sp)
            if isinstance(doc, dict):
                mid = str(doc.get("maamar_id") or sp.stem)
                out[mid] = (sp, doc)
        return out
    packet_mids = _extract_run_maamar_ids(rdir)
    all_map = load_corpus_shards(mdir)
    if packet_mids:
        return {mid: val for mid, val in all_map.items() if mid in packet_mids}
    return all_map


class ReviewDeterministicIssue(_StrictSchemaModel):
    """Single automated pre-check issue attached to a citation-review packet."""

    maamar_id: str = Field(min_length=1)
    seg_index: int = Field(ge=0)
    target_id: str = ""
    severity: Literal["P0", "P1", "P2", "P3"]
    defect_class: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ReviewShardSummary(_StrictSchemaModel):
    """Metadata and pre-check summary for one sampled maamar shard."""

    maamar_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    year_he: str = ""
    title_he: str = ""
    segment_count: int = Field(ge=0)
    citation_count: int = Field(ge=0)
    parallel_count: int = Field(ge=0)
    self_ref_count: int = Field(ge=0)
    expounder_count: int = Field(ge=0)
    deterministic_issues: list[ReviewDeterministicIssue] = Field(default_factory=list)


class ReviewPacketEntry(_StrictSchemaModel):
    """Single byte-capped Markdown packet emitted for a citation reviewer."""

    packet_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    file_path: str = Field(min_length=1)
    byte_size: int = Field(ge=0)
    maamar_ids: list[str] = Field(default_factory=list)
    citation_count: int = Field(ge=0)
    parallel_count: int = Field(ge=0)


class ReviewPacketManifest(_StrictSchemaModel):
    """Manifest describing a stratified citation, span, and parallel review run."""

    seed: int
    per_section: int = Field(ge=1)
    sampled_maamar_ids: list[str] = Field(default_factory=list)
    excluded_maamar_ids: list[str] = Field(default_factory=list)
    packets: list[ReviewPacketEntry] = Field(default_factory=list)
    shard_summaries: list[ReviewShardSummary] = Field(default_factory=list)
    corpus_precheck_counts: dict[str, int] = Field(default_factory=dict)


class SpanEdgeFeedback(_StrictSchemaModel):
    """Typed feedback item for adaptive left-edge polarity/clause particles and angle-label tail stems."""

    maamar_id: str = Field(min_length=1)
    particle_stem: str = Field(min_length=1)
    accepted: bool
    kind: Literal["left_edge_particle", "right_edge_particle", "dangling_angle_tail"] = "left_edge_particle"
    example_context_he: str = ""


class HardNegativeCanaryRecord(_StrictSchemaModel):
    """Verified high-score false-positive trap recycled into future Blind Mashgiach Canary pools."""

    maamar_id: str = Field(min_length=1)
    anchor_text: str = Field(min_length=1)
    bad_sefaria_ref: str = Field(min_length=1)
    defect_class: str = Field(min_length=1)
    category: str = ""
    example_context_he: str = ""


class AuditGateSummary(_StrictSchemaModel):
    """Compact deterministic audit gate summary emitted by Step 7B post-merge verification."""

    shards_checked: int = Field(ge=0)
    p0_count: int = Field(ge=0)
    p1_count: int = Field(ge=0)
    p2_count: int = Field(ge=0)
    p3_count: int = Field(ge=0)
    defect_counts: dict[str, int] = Field(default_factory=dict)


SciteCitationIntent = Literal[
    "quotes_verbatim_corroboration",
    "extracts_verbal_diyuk",
    "targets_with_kushya",
    "resolves_contradiction_with",
    "echoes_without_naming",
    "transmits_via_intermediary",
    "reinterprets_or_supports",
]

SCITE_CITATION_INTENTS: tuple[SciteCitationIntent, ...] = (
    "quotes_verbatim_corroboration",
    "extracts_verbal_diyuk",
    "targets_with_kushya",
    "resolves_contradiction_with",
    "echoes_without_naming",
    "transmits_via_intermediary",
    "reinterprets_or_supports",
)

GraphNodeKind = Literal[
    "Maamar",
    "CanonicalSource",
    "Work",
    "Author",
    "ChassidicCourt",
    "InterpretiveAngle",
    "Topic",
    "Kushya",
    "Motif",
    "Mashal",
]

GRAPH_NODE_KINDS: tuple[GraphNodeKind, ...] = (
    "Maamar",
    "CanonicalSource",
    "Work",
    "Author",
    "ChassidicCourt",
    "InterpretiveAngle",
    "Topic",
    "Kushya",
    "Motif",
    "Mashal",
)

GraphEdgeKind = Literal[
    "quotes_verbatim_corroboration",
    "extracts_verbal_diyuk",
    "targets_with_kushya",
    "resolves_contradiction_with",
    "echoes_without_naming",
    "transmits_via_intermediary",
    "reinterprets_or_supports",
    "parallel_iyun",
    "parallel_ayen_od",
    "halacha_bridge",
    "self_ref",
    "interprets_via_angle",
    "angle_on_source",
    "expounds_angle",
    "shares_topic",
    "raises_kushya",
    "kushya_anchors_source",
    "shares_motif",
    "motif_witness",
    "uses_mashal",
    "work_lineage",
    "author_of",
    "court_member",
    "cross_year_evolution",
    "calendar_bridge",
    "resolves_tension",
    "builds_on_avnei_nezer",
    "extends_maharal",
    "transfers_halachic_operator",
    "reinterprets_pasuk_via",
    "contrasts_with",
    "co_develops",
    "evolves_into",
]

GRAPH_EDGE_KINDS: tuple[GraphEdgeKind, ...] = (
    "quotes_verbatim_corroboration",
    "extracts_verbal_diyuk",
    "targets_with_kushya",
    "resolves_contradiction_with",
    "echoes_without_naming",
    "transmits_via_intermediary",
    "reinterprets_or_supports",
    "parallel_iyun",
    "parallel_ayen_od",
    "halacha_bridge",
    "self_ref",
    "interprets_via_angle",
    "angle_on_source",
    "expounds_angle",
    "shares_topic",
    "raises_kushya",
    "kushya_anchors_source",
    "shares_motif",
    "motif_witness",
    "uses_mashal",
    "work_lineage",
    "author_of",
    "court_member",
    "cross_year_evolution",
    "calendar_bridge",
    "resolves_tension",
    "builds_on_avnei_nezer",
    "extends_maharal",
    "transfers_halachic_operator",
    "reinterprets_pasuk_via",
    "contrasts_with",
    "co_develops",
    "evolves_into",
)


class GraphTopologyNode(_StrictSchemaModel):
    """Compact integer-indexed heterogeneous Torah knowledge-graph node."""

    idx: StrictInt = Field(ge=0)
    id: str = Field(min_length=1)
    kind: GraphNodeKind
    label_he: str = Field(min_length=1)
    df: StrictInt = Field(ge=0)
    year: StrictInt | None = None
    seq: StrictInt | None = Field(default=None, ge=1)
    tier: StrictInt | None = Field(default=None, ge=1, le=7)
    stream: str | None = None
    court: str | None = None
    section_id: str | None = None
    sefaria_ref: str | None = None
    base_ref: str | None = None
    is_halachic: bool | None = None
    is_ghost: bool | None = None
    unresolved_id: str | None = None
    bridge_weight: float = Field(ge=0.0, le=1.0)


class GraphTopologyEdge(_StrictSchemaModel):
    """Typed directed knowledge-graph edge with IDF-penalized path cost `1 / log(1 + N / df)`."""

    src: StrictInt = Field(ge=0)
    dst: StrictInt = Field(ge=0)
    kind: GraphEdgeKind
    weight: float = Field(gt=0.0)
    seg_index: StrictInt | None = Field(default=None, ge=1)
    angle_id: str | None = None
    verified: bool | None = None


class GraphTopologyStats(_StrictSchemaModel):
    """Deterministic node, edge, and Scite citation-intent tallies for `graph_topology.json`."""

    node_count: StrictInt = Field(ge=0)
    edge_count: StrictInt = Field(ge=0)
    node_counts_by_kind: dict[str, StrictInt]
    edge_counts_by_kind: dict[str, StrictInt]
    scite_intent_counts: dict[str, StrictInt]


class GraphTopologyDocument(_StrictSchemaModel):
    """Compact integer-indexed knowledge-graph topology (`data/indexes/graph_topology.json`)."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    total_maamarim: StrictInt = Field(ge=0)
    detail_sections: tuple[str, ...] = ()
    node_kinds: tuple[GraphNodeKind, ...] = GRAPH_NODE_KINDS
    edge_kinds: tuple[GraphEdgeKind, ...] = GRAPH_EDGE_KINDS
    stats: GraphTopologyStats
    nodes: tuple[GraphTopologyNode, ...]
    edges: tuple[GraphTopologyEdge, ...]

    @model_validator(mode="after")
    def _validate_topology_indices(self) -> GraphTopologyDocument:
        seen_ids: set[str] = set()
        n_nodes = len(self.nodes)
        for expected_idx, node in enumerate(self.nodes):
            if node.idx != expected_idx:
                raise ValueError(f"Non-contiguous GraphTopologyNode.idx={node.idx} at position {expected_idx}")
            if node.id in seen_ids:
                raise ValueError(f"Duplicate GraphTopologyNode.id={node.id!r}")
            seen_ids.add(node.id)
        for edge_pos, edge in enumerate(self.edges):
            if edge.src >= n_nodes or edge.dst >= n_nodes:
                raise ValueError(
                    f"Edge[{edge_pos}] ({edge.src} -> {edge.dst}) out of range for {n_nodes} topology nodes"
                )
        if self.stats.node_count != n_nodes:
            raise ValueError(f"stats.node_count={self.stats.node_count} != len(nodes)={n_nodes}")
        if self.stats.edge_count != len(self.edges):
            raise ValueError(f"stats.edge_count={self.stats.edge_count} != len(edges)={len(self.edges)}")
        return self


class GraphDetailMaamarCard(_StrictSchemaModel):
    """Compact per-maamar card metadata inside `data/indexes/graph_details/<section_id>.json`."""

    maamar_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    header_he: str = Field(min_length=1)
    dibur_hamatchil_he: str = ""
    year_he: str = ""
    year_num: StrictInt = Field(ge=0)
    historical_era: str = ""
    occasion_he: str = ""
    opening_anchor_ref: str = ""
    opening_anchor_he: str = ""
    summary_he: str = ""
    core_yesod_he: str = ""
    avodah_takeaway_he: str = ""
    citation_count: StrictInt = Field(ge=0)
    parallel_count: StrictInt = Field(ge=0)
    kushya_count: StrictInt = Field(ge=0)


class GraphDetailHalachaOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""
    seg_index: StrictInt = Field(ge=1)
    source_type: Literal["citation", "parallel"]
    synthesis_excerpt_he: str = ""
    parallel_id: str | None = None
    citation_id: str | None = None


class GraphDetailHalachaBridge(_StrictSchemaModel):
    bridge_id: str = Field(min_length=1)
    halacha_ref: str = Field(min_length=1)
    halacha_display_he: str = Field(min_length=1)
    halacha_work_he: str = Field(min_length=1)
    halacha_stream: str = Field(min_length=1)
    occurrences: tuple[GraphDetailHalachaOccurrence, ...]


class GraphDetailRarePairOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""
    seg_index_a: StrictInt = Field(ge=1)
    seg_index_b: StrictInt = Field(ge=1)


class GraphDetailExternalBridge(_StrictSchemaModel):
    target_ref: str = Field(min_length=1)
    target_work_he: str = Field(min_length=1)
    target_stream: str = Field(min_length=1)
    source_provider: str = Field(min_length=1)
    relationship_note_he: str | None = None


class GraphDetailRarePairBridge(_StrictSchemaModel):
    bridge_id: str = Field(min_length=1)
    ref_a: str = Field(min_length=1)
    display_a_he: str = Field(min_length=1)
    ref_b: str = Field(min_length=1)
    display_b_he: str = Field(min_length=1)
    pair_idf_score: float = Field(ge=0.0)
    maamar_occurrences: tuple[GraphDetailRarePairOccurrence, ...]
    external_bridges: tuple[GraphDetailExternalBridge, ...] = ()


class GraphDetailMashalOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""
    seg_index: StrictInt = Field(ge=1)
    excerpt_he: str = Field(min_length=1)
    parallel_target_ref: str | None = None


class GraphDetailMashalCluster(_StrictSchemaModel):
    mashal_id: str = Field(min_length=1)
    motif_key: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    keywords_he: tuple[str, ...] = ()
    occurrences: tuple[GraphDetailMashalOccurrence, ...]


class GraphDetailTriadNode(_StrictSchemaModel):
    parallel_id: str | None = None
    citation_id: str | None = None
    source_text_available: bool = True
    target_sefer_he: str = Field(min_length=1)
    author_he: str = ""
    intellectual_stream: str = Field(min_length=1)
    sefaria_ref: str = Field(min_length=1)
    display_ref_he: str = Field(min_length=1)
    relationship_type: str = Field(min_length=1)
    seg_index: StrictInt | None = Field(default=None, ge=1)
    one_line_note_he: str | None = None


class GraphDetailLineageTriad(_StrictSchemaModel):
    triad_id: str = Field(min_length=1)
    maamar_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""
    root_nodes: tuple[GraphDetailTriadNode, ...]
    avnei_nezer_nodes: tuple[GraphDetailTriadNode, ...] = ()
    synthesis_summary_he: str = ""
    shared_anchors: tuple[str, ...] = ()


class GraphDetailExpounderSmOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    citation_id: str | None = None
    scite_intent: SciteCitationIntent | None = None
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""


class GraphDetailExternalExpounder(_StrictSchemaModel):
    sefaria_ref: str = Field(min_length=1)
    display_he: str = Field(min_length=1)
    sefaria_url: str | None = None
    relationship_tier: Literal["primary_expounder", "parallel_drasha"]
    one_line_note_he: str = ""


class GraphDetailAngleGroup(_StrictSchemaModel):
    angle_id: str = Field(min_length=1)
    angle_label_he: str = Field(min_length=1)
    sm_occurrences: tuple[GraphDetailExpounderSmOccurrence, ...]
    external_expounders: tuple[GraphDetailExternalExpounder, ...] = ()


class GraphDetailCitationExpounder(_StrictSchemaModel):
    base_ref: str = Field(min_length=1)
    display_he: str = Field(min_length=1)
    angles: tuple[GraphDetailAngleGroup, ...]


class GraphDetailBeitAbbaCorpusRef(_StrictSchemaModel):
    unit_ref: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    section_title_he: str = ""
    year_he: str = ""
    cue_he: str = ""
    excerpt_he: str = ""


class GraphDetailBeitAbbaOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    title_he: str = ""
    parsha_id: str = ""
    year_he: str = ""
    seg_index: StrictInt = Field(ge=1)
    cue_he: str = ""
    excerpt_he: str = ""


class GraphDetailBeitAbbaEcho(_StrictSchemaModel):
    cluster_id: str = Field(min_length=1)
    cue_summary_he: str = Field(min_length=1)
    shared_stems: tuple[str, ...] = ()
    corpus_spans_count: StrictInt = Field(ge=2)
    parshiyos_count: StrictInt = Field(ge=1)
    corpus_refs: tuple[GraphDetailBeitAbbaCorpusRef, ...] = ()
    occurrences: tuple[GraphDetailBeitAbbaOccurrence, ...] = ()


class GraphSectionDetailsShard(_StrictSchemaModel):
    """Per-section sharded graph details (`data/indexes/graph_details/<section_id>.json`)."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    section_id: str = Field(min_length=1)
    section_title_he: str = Field(min_length=1)
    maamar_cards: tuple[GraphDetailMaamarCard, ...] = ()
    halacha_bridge_graph: tuple[GraphDetailHalachaBridge, ...] = ()
    rare_pair_bridges: tuple[GraphDetailRarePairBridge, ...] = ()
    mashal_index: tuple[GraphDetailMashalCluster, ...] = ()
    lineage_triads: tuple[GraphDetailLineageTriad, ...] = ()
    citation_expounder_graph: tuple[GraphDetailCitationExpounder, ...] = ()
    beit_abba_echoes: tuple[GraphDetailBeitAbbaEcho, ...] = ()


class KushyaAnchorRef(_StrictSchemaModel):
    sefaria_ref: str = Field(min_length=1)
    display_he: str = Field(min_length=1)


class KushyaMatrixOccurrenceModel(_StrictSchemaModel):
    maamar_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    parsha_id: str = Field(min_length=1)
    year_he: str = ""
    year_num: StrictInt = Field(ge=0)
    occasion_he: str = ""
    seg_index: StrictInt = Field(ge=1)
    kushya_excerpt_he: str = Field(min_length=1)
    opening_catalyst_ref: str | None = None


class KushyaMatrixClusterModel(_StrictSchemaModel):
    kushya_id: str = Field(min_length=1)
    label_he: str = Field(min_length=1)
    anchor_refs: tuple[KushyaAnchorRef, ...] = ()
    question_summary_he: str = ""
    occurrences: tuple[KushyaMatrixOccurrenceModel, ...]


class KushyaQuestionEntry(_StrictSchemaModel):
    """Single precomputed discourse kushya or parallel guiding question across all sections."""

    item_id: str = Field(min_length=1)
    kind: Literal["discourse_kushya", "parallel_iyun"]
    maamar_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    section_title_he: str = Field(min_length=1)
    year_he: str = ""
    year_num: StrictInt = Field(ge=0)
    header_he: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    resolved_in_segs: tuple[StrictInt, ...] = ()
    kushya_id: str | None = None
    parallel_id: str | None = None
    target_sefer_he: str | None = None
    court_id: str | None = None
    intellectual_stream: str | None = None
    label_he: str = ""
    question_he: str = Field(min_length=1)


class KushyaIndexStats(_StrictSchemaModel):
    maamarim_indexed: StrictInt = Field(ge=0)
    matrix_cluster_count: StrictInt = Field(ge=0)
    discourse_kushya_count: StrictInt = Field(ge=0)
    parallel_iyun_count: StrictInt = Field(ge=0)
    total_questions: StrictInt = Field(ge=0)


class KushyaIndexDocument(_StrictSchemaModel):
    """Precomputed Questions index (`data/indexes/kushya_index.json`) replacing `prefetchAllMaamarim()`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    stats: KushyaIndexStats
    kushya_matrix: tuple[KushyaMatrixClusterModel, ...] = ()
    questions: tuple[KushyaQuestionEntry, ...] = ()


class SourcesManifestBookSummary(_StrictSchemaModel):
    book_slug: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    canonical_order: StrictInt = Field(ge=1)
    locus_count: StrictInt = Field(ge=1)
    appearance_count: StrictInt = Field(ge=1)


class SourcesManifestCategory(_StrictSchemaModel):
    corpus_id: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    order: StrictInt = Field(ge=1)
    shard_path: str = Field(min_length=1)
    book_count: StrictInt = Field(ge=1)
    locus_count: StrictInt = Field(ge=1)
    appearance_count: StrictInt = Field(ge=1)
    books: tuple[SourcesManifestBookSummary, ...]


class SourcesManifestDocument(_StrictSchemaModel):
    """Lightweight category manifest (`data/indexes/sources_manifest.json`) for sharded `sources/<category>.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    total_books: StrictInt = Field(ge=0)
    total_loci: StrictInt = Field(ge=0)
    total_appearances: StrictInt = Field(ge=0)
    corpora: tuple[SourcesManifestCategory, ...] = ()


class ConcordanceMaamarEntry(_StrictSchemaModel):
    idx: StrictInt = Field(ge=0)
    maamar_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    section_title_he: str = Field(min_length=1)
    year_he: str = ""
    year_num: StrictInt = Field(ge=0)
    header_he: str = Field(min_length=1)


class ConcordanceOccurrence(_StrictSchemaModel):
    maamar_idx: StrictInt = Field(ge=0)
    maamar_id: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    snippet_he: str = Field(min_length=1)
    step_he: str | None = None


class ConcordanceTermEntry(_StrictSchemaModel):
    df: StrictInt = Field(ge=1)
    count: StrictInt = Field(ge=1)
    gloss_he: str | None = None
    topic_id: str | None = None
    occurrences: tuple[ConcordanceOccurrence, ...]


class ConcordanceTermsStats(_StrictSchemaModel):
    maamarim_indexed: StrictInt = Field(ge=0)
    term_count: StrictInt = Field(ge=0)
    glossed_term_count: StrictInt = Field(ge=0)
    occurrence_count: StrictInt = Field(ge=0)


class ConcordanceTermsDocument(_StrictSchemaModel):
    """Proclitic-normalized corpus self-concordance index (`data/indexes/concordance_terms.json`)."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    stats: ConcordanceTermsStats
    maamar_ids: tuple[str, ...] = ()
    maamarim: tuple[ConcordanceMaamarEntry, ...] = ()
    terms: dict[str, ConcordanceTermEntry] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_concordance_refs(self) -> ConcordanceTermsDocument:
        n_m = len(self.maamarim)
        if len(self.maamar_ids) != n_m:
            raise ValueError(f"len(maamar_ids)={len(self.maamar_ids)} != len(maamarim)={n_m}")
        for expected_idx, m_ent in enumerate(self.maamarim):
            if m_ent.idx != expected_idx:
                raise ValueError(f"Non-contiguous ConcordanceMaamarEntry.idx={m_ent.idx} at {expected_idx}")
            if self.maamar_ids[expected_idx] != m_ent.maamar_id:
                raise ValueError(f"maamar_ids[{expected_idx}]={self.maamar_ids[expected_idx]!r} != {m_ent.maamar_id!r}")
        for stem, entry in self.terms.items():
            if not stem:
                raise ValueError("Empty stem key in ConcordanceTermsDocument.terms")
            for occ in entry.occurrences:
                if occ.maamar_idx >= n_m:
                    raise ValueError(
                        f"Concordance stem {stem!r} references out-of-range maamar_idx {occ.maamar_idx} >= {n_m}"
                    )
                if occ.maamar_id != self.maamar_ids[occ.maamar_idx]:
                    raise ValueError(
                        f"Concordance stem {stem!r} maamar_id={occ.maamar_id!r} != {self.maamar_ids[occ.maamar_idx]!r}"
                    )
        return self


# ---------------------------------------------------------------------------
# Phase 2 Apparatus, Liturgy, Cross-Year Evolution & Blind-Gate Contracts
# ---------------------------------------------------------------------------

CitationCategory = Literal[
    "tanach",
    "bavli",
    "yerushalmi",
    "mishnah_tosefta",
    "midrash_aggadah",
    "midrash_halacha",
    "zohar_kabbalah",
    "rishonim",
    "maharal",
    "acharonim_chassidus",
    "liturgy",
]

CITATION_CATEGORIES: tuple[CitationCategory, ...] = (
    "tanach",
    "bavli",
    "yerushalmi",
    "mishnah_tosefta",
    "midrash_aggadah",
    "midrash_halacha",
    "zohar_kabbalah",
    "rishonim",
    "maharal",
    "acharonim_chassidus",
    "liturgy",
)

ExpounderStance = Literal["agrees", "expands", "disagrees", "parallel_reading"]
EXPOUNDER_STANCES: tuple[ExpounderStance, ...] = ("agrees", "expands", "disagrees", "parallel_reading")

GirsaVariantKind = Literal["memory_paraphrase", "alternative_girsa", "intentional_reframe", "exact_match"]
GIRSA_VARIANT_KINDS: tuple[GirsaVariantKind, ...] = (
    "memory_paraphrase",
    "alternative_girsa",
    "intentional_reframe",
    "exact_match",
)

CorrespondenceKind = Literal["halacha_chassidus", "mashal_nimshal"]
CORRESPONDENCE_KINDS: tuple[CorrespondenceKind, ...] = ("halacha_chassidus", "mashal_nimshal")


class CorrespondencePair(_StrictSchemaModel):
    """Single paired Halacha<->Chassidus or Mashal<->Nimshal clause anchored to a segment."""

    source_he: str = Field(min_length=1)
    target_he: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    anchor_text_he: str | None = Field(default=None, min_length=1)


class CorrespondenceCard(_StrictSchemaModel):
    """Structured correspondence table attached to a Maamar or Segment."""

    kind: CorrespondenceKind
    title_he: str = Field(min_length=1)
    verified_by: str = Field(min_length=1)
    pairs: tuple[CorrespondencePair, ...] = Field(min_length=1)


class ExpoundingSourceEntry(_StrictSchemaModel):
    """Typed `citations[].expounding_sources[]` entry with optional Phase 2 stance/supercommentary fields."""

    sefaria_ref: str = Field(min_length=1)
    display_he: str = Field(min_length=1)
    sefaria_url: str | None = None
    relationship_tier: Literal["primary_expounder", "parallel_drasha"]
    angle_label_he: str = Field(min_length=1)
    one_line_note_he: str = Field(min_length=1)
    excerpt_he: str = ""
    stance: ExpounderStance | None = None
    supercommentary_of: str | None = Field(default=None, min_length=1)
    stance_note_he: str | None = Field(default=None, min_length=1)
    disputed_phrase_he: str | None = Field(default=None, min_length=1)


class DiyukCheckModel(_StrictSchemaModel):
    """Typed `citations[].diyuk_check` payload with optional Phase 2 `girsa_variant_kind`."""

    has_verbal_diyuk: bool
    diyuk_phrase_he: str | None = None
    diyuk_phrase_in_sefaria: bool
    diyuk_span: tuple[StrictInt, StrictInt] | None = None
    girsa_variant_note_he: str | None = None
    girsa_variant_kind: GirsaVariantKind | None = None


HistoricalEraId = Literal["pre_wwi_sochatchov", "wwi_refugee_lodz", "post_wwi_poland_otwock"]
HISTORICAL_ERA_IDS: tuple[HistoricalEraId, ...] = (
    "pre_wwi_sochatchov",
    "wwi_refugee_lodz",
    "post_wwi_poland_otwock",
)


class HistoricalEraBand(_StrictSchemaModel):
    """Historical era band definition (`5670-5686`) for the Cross-Year Matrix / Chronological River."""

    era_id: HistoricalEraId
    label_he: str = Field(min_length=1)
    short_label_he: str = Field(min_length=1)
    start_year: StrictInt = Field(ge=5665, le=5687)
    end_year: StrictInt = Field(ge=5665, le=5687)


class CrossYearAnchor(_StrictSchemaModel):
    """Canonical source anchor entry referenced inside a cross-year group or calendar bridge."""

    sefaria_ref: str = Field(min_length=1)
    display_he: str = Field(min_length=1)


CrossYearEvolutionKind = Literal[
    "self_ref",
    "deepens_mechanism",
    "shifts_wartime_emphasis",
    "contrasts_earlier_year",
    "same_yesod",
    "calendar_bridge",
    "shared_anchor_revisit",
]

CROSS_YEAR_EVOLUTION_KINDS: tuple[CrossYearEvolutionKind, ...] = (
    "self_ref",
    "deepens_mechanism",
    "shifts_wartime_emphasis",
    "contrasts_earlier_year",
    "same_yesod",
    "calendar_bridge",
    "shared_anchor_revisit",
)

CrossYearEdgeProvenance = Literal["explicit_self_ref", "blind_verified", "deterministic"]
CrossYearGroupBasis = Literal[
    "opening_anchor",
    "kushya_target",
    "high_idf_anchor",
    "self_ref_chain",
    "calendar_bridge",
]


class CrossYearEdge(_StrictSchemaModel):
    """Typed chronological evolution or calendar-bridge edge between two discourses."""

    from_maamar_id: str = Field(pattern=r"^[a-z0-9-]+$")
    to_maamar_id: str = Field(pattern=r"^[a-z0-9-]+$")
    relation: CrossYearEvolutionKind
    provenance: CrossYearEdgeProvenance
    shared_refs: tuple[str, ...] = ()
    note_he: str | None = Field(default=None, min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class CrossYearRow(_StrictSchemaModel):
    """Single chronological discourse row inside a cross-year comparative group."""

    maamar_id: str = Field(pattern=r"^[a-z0-9-]+$")
    section_id: str = Field(pattern=r"^[a-z0-9-]+$")
    section_title_he: str = Field(min_length=1)
    header_he: str = Field(min_length=1)
    year_num: StrictInt = Field(ge=5665, le=5687)
    year_he: str = ""
    historical_era: HistoricalEraId
    opening_catalyst_he: str = ""
    kushya_he: str = ""
    core_yesod_he: str = ""
    avodah_he: str = ""
    shared_anchors: tuple[CrossYearAnchor, ...] = ()
    unique_anchors: tuple[CrossYearAnchor, ...] = ()
    evolution_edges: tuple[CrossYearEdge, ...] = ()


class CrossYearGroup(_StrictSchemaModel):
    """Cross-year comparative group uniting >= 2 discourses sharing an anchor, kushya, self-ref, or calendar bridge."""

    group_id: str = Field(pattern=r"^[a-z0-9-]+$")
    title_he: str = Field(min_length=1)
    basis: CrossYearGroupBasis
    anchor_ref: str | None = Field(default=None, min_length=1)
    anchor_display_he: str | None = Field(default=None, min_length=1)
    section_ids: tuple[str, ...] = Field(min_length=1)
    year_span: tuple[StrictInt, StrictInt]
    distinct_year_count: StrictInt | None = Field(default=None, ge=1)
    is_calendar_bridge: bool = False
    rows: tuple[CrossYearRow, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def _validate_group_span(self) -> CrossYearGroup:
        lo, hi = self.year_span
        if lo > hi:
            raise ValueError(f"CrossYearGroup {self.group_id!r} year_span inverted: ({lo}, {hi})")
        yrs = [r.year_num for r in self.rows]
        if min(yrs) != lo or max(yrs) != hi:
            raise ValueError(f"CrossYearGroup {self.group_id!r} year_span ({lo},{hi}) != rows ({min(yrs)},{max(yrs)})")
        return self


class CrossYearCalendarBridge(_StrictSchemaModel):
    """Parsha<->Moed calendar bridge summary (e.g. Vayeshev<->Chanukah<->Miketz<->Vayigash)."""

    bridge_id: str = Field(pattern=r"^[a-z0-9-]+$")
    pair_key: str = Field(min_length=1)
    section_ids: tuple[str, ...] = Field(min_length=2)
    label_he: str = Field(min_length=1)
    group_ids: tuple[str, ...] = ()
    maamar_ids: tuple[str, ...] = ()
    shared_anchors: tuple[CrossYearAnchor, ...] = ()


class CrossYearMatrixStats(_StrictSchemaModel):
    """Aggregate metrics for `data/indexes/cross_year_matrix.json`."""

    total_maamarim: StrictInt = Field(ge=0)
    grouped_maamarim: StrictInt = Field(ge=0)
    group_count: StrictInt = Field(ge=0)
    calendar_bridge_count: StrictInt = Field(ge=0)
    evolution_edge_count: StrictInt = Field(ge=0)
    verified_evolution_edge_count: StrictInt = Field(ge=0)
    year_min: StrictInt = Field(ge=0)
    year_max: StrictInt = Field(ge=0)


class CrossYearMatrixDocument(_StrictSchemaModel):
    """Deterministic cross-year evolution & calendar-bridge index (`data/indexes/cross_year_matrix.json`)."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=10)
    era_bands: tuple[HistoricalEraBand, ...] = Field(min_length=3)
    stats: CrossYearMatrixStats
    groups: tuple[CrossYearGroup, ...] = ()
    calendar_bridges: tuple[CrossYearCalendarBridge, ...] = ()
    maamar_to_groups: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_matrix_refs(self) -> CrossYearMatrixDocument:
        group_ids = {g.group_id for g in self.groups}
        if len(group_ids) != len(self.groups):
            raise ValueError("Duplicate group_id in CrossYearMatrixDocument.groups")
        if self.stats.group_count != len(self.groups):
            raise ValueError(f"stats.group_count={self.stats.group_count} != len(groups)={len(self.groups)}")
        if self.stats.calendar_bridge_count != len(self.calendar_bridges):
            raise ValueError(
                f"stats.calendar_bridge_count={self.stats.calendar_bridge_count} != len(calendar_bridges)={len(self.calendar_bridges)}"
            )
        for mid, gids in self.maamar_to_groups.items():
            for gid in gids:
                if gid not in group_ids:
                    raise ValueError(f"maamar_to_groups[{mid!r}] references unknown group_id {gid!r}")
        for br in self.calendar_bridges:
            for gid in br.group_ids:
                if gid not in group_ids:
                    raise ValueError(f"calendar_bridge {br.bridge_id!r} references unknown group_id {gid!r}")
        return self


class CrossYearBlindKeyEntry(_StrictSchemaModel):
    """Internal blind-key record mapping a cross-year blind item to its source/target pair and canary flag."""

    blind_id: str = Field(min_length=1)
    is_canary: bool = False
    from_maamar_id: str = Field(min_length=1)
    to_maamar_id: str = Field(min_length=1)
    group_id: str = ""
    shared_refs: tuple[str, ...] = ()


class CrossYearBlindVerdict(_StrictSchemaModel):
    """Blind-Mashgiach verdict classifying cross-year conceptual evolution between two discourses."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    accepted: bool
    relation: Literal[
        "deepens_mechanism",
        "shifts_wartime_emphasis",
        "contrasts_earlier_year",
        "same_yesod",
        "unrelated",
    ] = "unrelated"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    note_he: str = ""

    @field_validator("note_he", mode="before")
    @classmethod
    def _norm_note(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=240)


class ExpounderV2BlindVerdict(_StrictSchemaModel):
    """Blind-Mashgiach verdict for Expounders 2.0 supercommentary stance classification."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    accepted: bool
    stance: ExpounderStance = "parallel_reading"
    supercommentary_of: str = ""
    stance_note_he: str = ""
    disputed_phrase_he: str = ""
    angle_label_he: str = ""
    one_line_note_he: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""

    @field_validator(
        "supercommentary_of",
        "stance_note_he",
        "disputed_phrase_he",
        "angle_label_he",
        "one_line_note_he",
        "notes",
        mode="before",
    )
    @classmethod
    def _norm_fields(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=240)

    @property
    def is_canary_false_accept(self) -> bool:
        return bool(self.accepted)


class GirsaWordDiffAnalysis(_StrictSchemaModel):
    """Deterministic Hebrew word/token diff summary comparing author quote against canonical source excerpt."""

    quote_tokens: tuple[str, ...] = ()
    source_tokens: tuple[str, ...] = ()
    added_tokens: tuple[str, ...] = ()
    omitted_tokens: tuple[str, ...] = ()
    substituted_pairs: tuple[tuple[str, str], ...] = ()
    token_similarity: float = Field(ge=0.0, le=1.0)
    heuristic_kind: GirsaVariantKind


class GirsaVariantBlindVerdict(_StrictSchemaModel):
    """Blind-Mashgiach verdict classifying non-exact quote divergence (`girsa_variant_kind`)."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    accepted: bool
    girsa_variant_kind: GirsaVariantKind = "memory_paraphrase"
    girsa_variant_note_he: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""

    @field_validator("girsa_variant_note_he", "notes", mode="before")
    @classmethod
    def _norm_fields(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=240)

    @property
    def is_canary_false_accept(self) -> bool:
        return bool(self.accepted)


class ImplicitAllusionBlindVerdict(_StrictSchemaModel):
    """Blind-Mashgiach verdict for high-IDF 3-5-gram implicit-allusion candidates."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    accepted: bool
    sefaria_ref: str = ""
    matched_shingle_he: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""

    @field_validator("sefaria_ref", "matched_shingle_he", "notes", mode="before")
    @classmethod
    def _norm_fields(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=240)

    @property
    def is_canary_false_accept(self) -> bool:
        return bool(self.accepted)


class CorrespondenceBlindVerdict(_StrictSchemaModel):
    """Blind-Mashgiach verdict for structured Halacha<->Chassidus or Mashal<->Nimshal correspondence cards."""

    blind_id: str = Field(min_length=1, validation_alias=AliasChoices("blind_id", "bid", "id"))
    accepted: bool
    kind: CorrespondenceKind = "halacha_chassidus"
    title_he: str = ""
    pairs: tuple[CorrespondencePair, ...] = ()
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""

    @field_validator("title_he", "notes", mode="before")
    @classmethod
    def _norm_fields(cls, value: Any) -> str:
        return _coerce_claim_text(value, max_len=240)

    @property
    def is_canary_false_accept(self) -> bool:
        return bool(self.accepted)


class Phase2BlindKeyEntry(_StrictSchemaModel):
    """Typed internal blind-key record for `enrich_phase2_apparatus.py` across all 4 tasks."""

    blind_id: str = Field(min_length=1)
    task: Literal["expounders2", "girsa_diff", "scite_allusions", "correspondences"]
    is_canary: bool = False
    maamar_id: str = Field(min_length=1)
    seg_index: StrictInt = Field(default=1, ge=1)
    citation_id: str = ""
    base_ref: str = ""
    candidate_ref: str = ""
    candidate_display_he: str = ""
    candidate_excerpt_he: str = ""
    supercommentary_of: str = ""
    matched_shingle_he: str = ""
    char_start: StrictInt = Field(default=0, ge=0)
    char_end: StrictInt = Field(default=0, ge=0)
    correspondence_kind: CorrespondenceKind | None = None
    correspondence_title_he: str = ""
    candidate_pairs: tuple[CorrespondencePair, ...] = ()


class Phase2EnrichmentTaskSummary(_StrictSchemaModel):
    """Typed per-task prepare/apply counts for `enrich_phase2_apparatus.py`."""

    task: Literal["expounders2", "girsa_diff", "scite_allusions", "correspondences"]
    candidates_found: StrictInt = Field(default=0, ge=0)
    decoys_injected: StrictInt = Field(default=0, ge=0)
    batches_written: StrictInt = Field(default=0, ge=0)
    verdicts_evaluated: StrictInt = Field(default=0, ge=0)
    accepted_applied: StrictInt = Field(default=0, ge=0)
    canary_false_accepts: StrictInt = Field(default=0, ge=0)


class Phase2EnrichmentReport(_StrictSchemaModel):
    """Typed summary emitted by `enrich_phase2_apparatus.py` (`--prepare-blind` or `--apply`)."""

    mode: Literal["prepare_blind", "apply"]
    run_id: str = Field(min_length=1)
    shards_scanned: StrictInt = Field(ge=0)
    dry_run: bool = False
    scite_intent_refined_count: StrictInt = Field(default=0, ge=0)
    tasks: tuple[Phase2EnrichmentTaskSummary, ...] = ()


MUSAG_DOMAINS: tuple[str, ...] = ("kabbalah", "chassidus", "lomdus", "avodah", "machshavah")
MusagDomain = Literal["kabbalah", "chassidus", "lomdus", "avodah", "machshavah"]
MusagDifficulty = Literal["intro", "intermediate", "deep"]


class MusagRootSource(_StrictSchemaModel):
    """Primary classical root source grounding a curated Biur Musag concept primer."""

    sefaria_ref: str = Field(min_length=1)
    display_ref_he: str = Field(min_length=1)
    work_he: str = Field(min_length=1)
    work_en: str = Field(min_length=1)
    note_he: str = Field(min_length=1)
    note_en: str = Field(min_length=1)
    verified_in_sqlite: bool = False
    chronology_tier: StrictInt = Field(ge=1, le=7)


class MusagCorpusOccurrence(_StrictSchemaModel):
    """Verified occurrence of a curated concept primer inside a Shem MiShmuel segment."""

    maamar_id: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    year_he: str = ""
    section_id: str = ""
    snippet_he: str = ""
    step_he: str = ""


class BiurMusagEntry(_StrictSchemaModel):
    """Single curated two-level Kabbalistic/Chassidic/Lomdic concept primer."""

    musag_id: str = Field(min_length=1)
    term_he: str = Field(min_length=1)
    term_pointed_he: str = Field(min_length=1)
    translit_en: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    domain: MusagDomain
    difficulty: MusagDifficulty = "intermediate"
    aliases_he: tuple[str, ...] = ()
    plain_intuition_he: str = Field(min_length=1)
    plain_intuition_en: str = Field(min_length=1)
    analogy_he: str = ""
    analogy_en: str = ""
    sochatchov_angle_he: str = Field(min_length=1)
    sochatchov_angle_en: str = Field(min_length=1)
    root_sources: tuple[MusagRootSource, ...] = Field(min_length=1)
    related_musag_ids: tuple[str, ...] = ()
    corpus_count: StrictInt = Field(default=0, ge=0)
    corpus_occurrences: tuple[MusagCorpusOccurrence, ...] = ()


class BiureiMusagimStats(_StrictSchemaModel):
    """Aggregate counters for `data/indexes/biurei_musagim.json`."""

    total_musagim: StrictInt = Field(ge=0)
    total_root_sources: StrictInt = Field(ge=0)
    verified_root_sources: StrictInt = Field(ge=0)
    total_corpus_occurrences: StrictInt = Field(ge=0)
    domains: dict[str, StrictInt] = Field(default_factory=dict)


class BiureiMusagimDocument(_StrictSchemaModel):
    """Top-level schema for `data/indexes/biurei_musagim.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=1)
    stats: BiureiMusagimStats
    musagim: tuple[BiurMusagEntry, ...] = ()


class CuratedMusagRootSource(_StrictSchemaModel):
    """Curated root source record inside `local_db/biurei_musagim_curated.json`."""

    sefaria_ref: str = Field(min_length=1)
    display_ref_he: str = Field(min_length=1)
    work_he: str = Field(min_length=1)
    work_en: str = Field(min_length=1)
    note_he: str = Field(min_length=1)
    note_en: str = Field(min_length=1)


class CuratedBiurMusagEntry(_StrictSchemaModel):
    """Curated primer entry inside `local_db/biurei_musagim_curated.json`."""

    musag_id: str = Field(min_length=1)
    term_he: str = Field(min_length=1)
    term_pointed_he: str = Field(min_length=1)
    translit_en: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    domain: MusagDomain
    difficulty: MusagDifficulty | None = None
    aliases_he: tuple[str, ...] = ()
    plain_intuition_he: str = Field(min_length=1)
    plain_intuition_en: str = Field(min_length=1)
    analogy_he: str = ""
    analogy_en: str = ""
    sochatchov_angle_he: str = Field(min_length=1)
    sochatchov_angle_en: str = Field(min_length=1)
    root_sources: tuple[CuratedMusagRootSource, ...] = Field(min_length=1)
    related_musag_ids: tuple[str, ...] = ()


class TopicIndexFacet(_StrictSchemaModel):
    facet_id: str = Field(pattern=r"^[a-z0-9_]+$")
    label_he: str
    description_he: str


class TopicIndexOccurrence(_StrictSchemaModel):
    maamar_id: str = Field(pattern=r"^[a-z0-9-]+$")
    seg_indices: tuple[StrictInt, ...] = Field(min_length=1)
    centrality: Literal["primary_axis", "core_mechanism", "supporting_motif"]
    angle_summary_he: str
    audit_id: str


class TopicIndexEntry(_StrictSchemaModel):
    topic_id: str = Field(pattern=r"^[a-z0-9-]+$")
    facet_id: str = Field(pattern=r"^[a-z0-9_]+$")
    sub_facet_id: str | None = None
    term_he: str
    aliases_he: tuple[str, ...] = ()
    glossary_definition_he: str
    related_topic_ids: tuple[str, ...] = ()
    occurrences: tuple[TopicIndexOccurrence, ...] = Field(min_length=1)


class TopicIndexDocument(_StrictSchemaModel):
    """Typed contract for `data/indexes/topics.json`."""

    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    facets: tuple[TopicIndexFacet, ...] = ()
    topics: tuple[TopicIndexEntry, ...] = ()


class BiureiMusagimCuratedSeed(_StrictSchemaModel):
    """Typed contract for `local_db/biurei_musagim_curated.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    description: str = ""
    musagim: tuple[CuratedBiurMusagEntry, ...] = Field(min_length=1)


class EraContextCard(_StrictSchemaModel):
    """Historical context band for Sochatchov (5670-5674), wartime Lodz (5675-5678), or Otwock (5679-5686)."""

    era_id: HistoricalEraId
    year_range_he: str = Field(min_length=1)
    year_range_ce: str = Field(min_length=1)
    location_he: str = Field(min_length=1)
    location_en: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    historical_context_he: str = Field(min_length=1)
    historical_context_en: str = Field(min_length=1)
    intellectual_shift_he: str = Field(min_length=1)
    intellectual_shift_en: str = Field(min_length=1)
    maamar_count: StrictInt = Field(default=0, ge=0)


class YearMilestone(_StrictSchemaModel):
    """Yearly historical milestone for a Shem MiShmuel discourse year (5670-5686)."""

    year_numeric: StrictInt = Field(ge=5670, le=5686)
    year_he: str = Field(min_length=1)
    year_ce: StrictInt = Field(ge=1909, le=1926)
    era_id: HistoricalEraId
    location_he: str = Field(min_length=1)
    location_en: str = Field(min_length=1)
    headline_he: str = Field(min_length=1)
    headline_en: str = Field(min_length=1)
    summary_he: str = Field(min_length=1)
    summary_en: str = Field(min_length=1)
    maamar_count: StrictInt = Field(default=0, ge=0)


class DynastyMasterNode(_StrictSchemaModel):
    """Who-is-Who Chassidic or classical master node in the dynastic lineage map."""

    master_id: str = Field(min_length=1)
    name_he: str = Field(min_length=1)
    name_en: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    court_id: str = Field(min_length=1)
    era_years: str = Field(min_length=1)
    death_year_ce: StrictInt | None = None
    chronology_tier: StrictInt = Field(ge=1, le=7)
    generation_col: StrictInt = Field(ge=0, le=5)
    parent_master_ids: tuple[str, ...] = ()
    key_works_he: tuple[str, ...] = ()
    sefaria_topic_slug: str = ""
    bio_short_he: str = Field(min_length=1)
    bio_short_en: str = Field(min_length=1)
    corpus_citation_count: StrictInt = Field(default=0, ge=0)
    corpus_parallel_count: StrictInt = Field(default=0, ge=0)
    sample_maamar_ids: tuple[str, ...] = ()


class OralTraditionNote(_StrictSchemaModel):
    """Strictly gated pre-1932 printed oral-tradition / Maaseh Tzaddikim note (never lineage_root)."""

    note_id: str = Field(min_length=1)
    reliability: Literal["oral_tradition"] = "oral_tradition"
    master_id: str = Field(min_length=1)
    master_he: str = Field(min_length=1)
    master_en: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    title_en: str = Field(min_length=1)
    summary_he: str = Field(min_length=1)
    summary_en: str = Field(min_length=1)
    printed_source_he: str = Field(min_length=1)
    printed_source_en: str = Field(min_length=1)
    printed_year_ce: StrictInt = Field(le=1932)
    license_basis: Literal["public_domain_pre_1932", "open_licensed"] = "public_domain_pre_1932"
    related_era_ids: tuple[HistoricalEraId, ...] = ()
    related_section_ids: tuple[str, ...] = ()
    related_maamar_ids: tuple[str, ...] = ()


class EraAndLineageStats(_StrictSchemaModel):
    """Aggregate counters for `data/indexes/era_and_lineage.json`."""

    total_eras: StrictInt = Field(ge=0)
    total_milestones: StrictInt = Field(ge=0)
    total_masters: StrictInt = Field(ge=0)
    total_oral_traditions: StrictInt = Field(ge=0)
    total_maamarim: StrictInt = Field(ge=0)


class EraAndLineageDocument(_StrictSchemaModel):
    """Top-level schema for `data/indexes/era_and_lineage.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=1)
    copyright_cutoff_year: Literal[1932] = 1932
    eras: tuple[EraContextCard, ...] = Field(min_length=3)
    year_milestones: tuple[YearMilestone, ...] = ()
    masters: tuple[DynastyMasterNode, ...] = ()
    oral_traditions: tuple[OralTraditionNote, ...] = ()
    stats: EraAndLineageStats


class EraAndLineageCuratedSeed(_StrictSchemaModel):
    """Typed contract for `local_db/era_and_lineage_curated.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    copyright_cutoff_year: Literal[1932] = 1932
    description: str = ""
    eras: tuple[EraContextCard, ...] = Field(min_length=3)
    year_milestones: tuple[YearMilestone, ...] = ()
    masters: tuple[DynastyMasterNode, ...] = ()
    oral_traditions: tuple[OralTraditionNote, ...] = ()


class AdaptivePatternSeedEntry(_StrictSchemaModel):
    """Declarative seed contract for one adaptive word list or pattern group."""

    kind: Literal["token_set", "phrase_tuple", "substring_list"]
    description: str = Field(min_length=1)
    proclitic_aware: bool = False
    min_count: StrictInt = Field(default=3, ge=1)
    min_distinct_sources: StrictInt = Field(default=2, ge=1)
    min_rate: float = Field(default=0.92, ge=0.0, le=1.0)
    seeds: tuple[str, ...] = ()


class AdaptivePatternSeedRegistry(_StrictSchemaModel):
    """Top-level schema for `scripts/smlib/adaptive_patterns_seed.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    description: str = ""
    patterns: dict[str, AdaptivePatternSeedEntry] = Field(default_factory=dict)


class AdaptivePatternAuditRow(_StrictSchemaModel):
    """Typed summary row returned by `smlib.adaptive_patterns.audit_pattern_registry_stats()`."""

    kind: Literal["token_set", "phrase_tuple", "substring_list"]
    seed_count: StrictInt = Field(ge=0)
    learned_additions: StrictInt = Field(ge=0)
    learned_suppressions: StrictInt = Field(ge=0)
    effective_count: StrictInt = Field(ge=0)

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)


ScaleBudgetMetric = Literal["raw_bytes", "gzip_bytes", "file_count", "dir_total_bytes"]
ScaleBudgetStatus = Literal["ok", "warn", "exceeded", "superseded", "missing_optional"]


class AssetManifestFileEntry(_StrictSchemaModel):
    """Per-file content hash and byte size in `dist/data/asset_manifest.json`."""

    sha256_8: str = Field(pattern=r"^[0-9a-f]{8}$")
    size_bytes: StrictInt = Field(ge=0)


class AssetManifestDocument(_StrictSchemaModel):
    """Top-level build/dev manifest mapping normalized `/data/...` paths to hashes and byte sizes."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=1)
    total_files: StrictInt = Field(ge=0)
    total_bytes: StrictInt = Field(ge=0)
    files: dict[str, AssetManifestFileEntry] = Field(default_factory=dict)


class ScaleBudgetRule(_StrictSchemaModel):
    """Declarative scale threshold and self-triggering sharding playbook for growing data/build artifacts."""

    budget_id: str = Field(min_length=1)
    target_glob: str = Field(min_length=1)
    metric: ScaleBudgetMetric
    warn_threshold: StrictInt = Field(ge=1)
    hard_limit: StrictInt = Field(ge=1)
    optional_target: bool = False
    superseded_when_path_exists: str | None = None
    remediation_skill: str = Field(min_length=1)
    remediation_action: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_threshold_ordering(self) -> ScaleBudgetRule:
        if self.warn_threshold >= self.hard_limit:
            raise ValueError(
                f"ScaleBudgetRule {self.budget_id}: warn_threshold ({self.warn_threshold}) "
                f"must be strictly less than hard_limit ({self.hard_limit})"
            )
        return self


class ScaleBudgetCheckResult(_StrictSchemaModel):
    """Evaluated outcome for one `ScaleBudgetRule` against a concrete path or glob."""

    budget_id: str = Field(min_length=1)
    subject_path: str = Field(min_length=1)
    metric: ScaleBudgetMetric
    status: ScaleBudgetStatus
    measured_value: StrictInt = Field(ge=0)
    warn_threshold: StrictInt = Field(ge=1)
    hard_limit: StrictInt = Field(ge=1)
    remediation_skill: str = Field(min_length=1)
    remediation_action: str = Field(min_length=1)


class ScaleBudgetReport(_StrictSchemaModel):
    """Aggregated scale-budget evaluation report across corpus indexes, learning state, and build outputs."""

    results: tuple[ScaleBudgetCheckResult, ...] = ()
    bundled_corpus_chunks_in_dist_assets: tuple[str, ...] = ()

    @property
    def warnings(self) -> tuple[ScaleBudgetCheckResult, ...]:
        return tuple(r for r in self.results if r.status == "warn")

    @property
    def exceeded(self) -> tuple[ScaleBudgetCheckResult, ...]:
        return tuple(r for r in self.results if r.status == "exceeded")


class OtzariaTargetPreflightReport(_StrictSchemaModel):
    """Step 3 preflight summary verifying registered Otzaria gap targets against `external_segments`."""

    total_targets: StrictInt = Field(ge=0)
    cached_on_disk: StrictInt = Field(ge=0)
    indexed_in_sqlite: StrictInt = Field(ge=0)
    auto_indexed_segments: StrictInt = Field(ge=0)
    missing_uncached_repo_paths: tuple[str, ...] = ()


class GoldOverrideEntry(_StrictSchemaModel):
    """Curated, non-decaying rule entry in read-only `data/gold_overrides.json`."""

    key: str = Field(min_length=1)
    category: Literal[
        "rashei_tevos",
        "homograph_nikud",
        "dynastic_honorific",
        "works_registry_pin",
        "boundary_zone_anchor",
        "pinned_theme",
        "curated_ledger_rule",
    ]
    pipeline: str = Field(min_length=1)
    list_name: str = Field(min_length=1)
    action: Literal["pin", "revoke"] = "pin"
    payload: dict[str, str | int | float | bool | list[str]] = Field(default_factory=dict)
    note: str = ""
    provenance: str = ""


class GoldOverridesDocument(_StrictSchemaModel):
    """Top-level schema for read-only curated `data/gold_overrides.json` overlay."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    updated_at: str = Field(min_length=1)
    entries: dict[str, GoldOverrideEntry] = Field(default_factory=dict)


class LearningQuarantineEntry(_StrictSchemaModel):
    """Non-reproducible legacy learning entry isolated in `local_db/learning_quarantine.json`."""

    pipeline: str = Field(min_length=1)
    list_name: str = Field(min_length=1)
    key: str = Field(min_length=1)
    legacy_status: str = Field(min_length=1)
    accepts: StrictInt = Field(default=0, ge=0)
    rejects: StrictInt = Field(default=0, ge=0)
    distinct_sources: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    payload: dict[str, str | int | float | bool | list[str]] = Field(default_factory=dict)


class LearningQuarantineDocument(_StrictSchemaModel):
    """Top-level schema for `local_db/learning_quarantine.json`."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    updated_at: str = Field(min_length=1)
    quarantined_count: StrictInt = Field(default=0, ge=0)
    entries: tuple[LearningQuarantineEntry, ...] = ()


class SplitLedgerParityReport(_StrictSchemaModel):
    """Pre/post citation & Rashei Tevos span parity diff report for split-ledger migration."""

    checked_shards: StrictInt = Field(ge=0)
    total_citations: StrictInt = Field(ge=0)
    total_rt_spans: StrictInt = Field(ge=0)
    gold_entries_count: StrictInt = Field(ge=0)
    empirical_active_count: StrictInt = Field(ge=0)
    quarantined_count: StrictInt = Field(ge=0)
    promoted_for_parity_count: StrictInt = Field(ge=0)
    citation_span_drifts: StrictInt = Field(ge=0)
    rt_span_drifts: StrictInt = Field(ge=0)
    before_bytes: StrictInt = Field(ge=0)
    after_empirical_bytes: StrictInt = Field(ge=0)


class OfflineAdjudicationRecord(_StrictSchemaModel):
    """Single content-addressed scholarly adjudication decision cached offline."""

    cache_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    task_kind: Literal["citation_gray_zone", "keystone_phrase_bounds", "theme_generalization"]
    consonantal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_ids: tuple[str, ...] = ()
    prompt_schema_version: str = Field(min_length=1)
    selected_id: str = ""
    span_bounds: tuple[StrictInt, StrictInt] | None = None
    generalized_title_he: str = ""
    canonical_slug: str = ""
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    rationale: str = ""
    created_at: str = Field(min_length=1)
    metadata: dict[str, str] = Field(default_factory=dict)


class OfflineAdjudicationCacheDoc(_StrictSchemaModel):
    """Top-level append-only content-addressed adjudication cache (`local_db/offline_adjudication_cache.json`)."""

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    updated_at: str = Field(min_length=1)
    entries: dict[str, OfflineAdjudicationRecord] = Field(default_factory=dict)


class BlueprintTokenSpan(_StrictSchemaModel):
    """Word-token `[start_word_idx, end_word_idx]` span (inclusive) with 3-consonant anchor checksum."""

    word_range: tuple[StrictInt, StrictInt]
    checksum_3cons: str = Field(pattern=r"^[א-ת]{0,3}$")


class BlueprintMoveEntry(_StrictSchemaModel):
    """Intra-paragraph rhetorical sub-move (`ב.1`, `ב.2`, `ב.3`) produced by the Teacher-Student Structural CRF."""

    step_id: str = Field(pattern=r"^p\d+-m\d+$")
    seg_index: StrictInt = Field(ge=1)
    move_index: StrictInt = Field(ge=1)
    sub_label_he: str = Field(min_length=1)
    stage: Literal["opening", "kushya", "mashal", "yesod", "tirutz", "avodah"]
    summary_he: str = Field(min_length=1)
    boundary_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{8,16}$")
    hinge_span: BlueprintTokenSpan | None = None
    phrase_span: BlueprintTokenSpan
    extent_span: BlueprintTokenSpan
    resolves_step_id: str | None = Field(default=None, pattern=r"^p\d+-m\d+$")
    role_marginals: dict[str, float] | None = None
    linked_parallel_ids: tuple[str, ...] | None = None
    linked_citation_ids: tuple[str, ...] | None = None
    linked_self_ref_ids: tuple[str, ...] | None = None
    sugya_dossier_ids: tuple[str, ...] | None = None


class ThemeExemplarEntry(_StrictSchemaModel):
    """Occasion-specific exemplar preserved when a holiday-anchored theme generalizes across sections."""

    section_id: str = Field(pattern=r"^[a-z0-9-]+$")
    section_title_he: str = Field(min_length=1)
    maamar_ids: tuple[str, ...] = ()
    anchor_he: str = ""
    note_he: str = ""


class EditorialSubSegmentDict(TypedDict):
    sub_index: int
    raw_start: int
    raw_end: int
    step_he: str


class SelfRefAnchorDict(TypedDict):
    char_start: int
    char_end: int
    exact_text: str


class SelfRefEntryDict(TypedDict):
    self_ref_id: str
    seg_index: int
    source_anchor: SelfRefAnchorDict
    cue_kind: str
    target_unit_ref: str
    display_ref_he: str
    sefaria_url: NotRequired[str]
    target_excerpt_he: NotRequired[str]
    resolution_method: NotRequired[str]
    confidence: NotRequired[float]
    target_maamar_id: NotRequired[str]
    target_seg_index: NotRequired[int]
    target_same_maamar: NotRequired[bool]
    target_summary_he: NotRequired[str]
    target_step_he: NotRequired[str]
    shared_source_refs: NotRequired[list[str]]


class TextTypoNoteDict(TypedDict):
    char_start: int
    char_end: int
    original_he: str
    suggested_he: str
    suggested_nikud: NotRequired[str]
    kind: str
    note_he: str
    detection_source: NotRequired[str]


ParallelScope = Literal["source", "segment", "maamar"]

RhetoricalStance = Literal[
    "yesod_lineage",
    "oral_ur_source",
    "silent_verbal_source",
    "shared_kushya_divergent_terutz",
    "plugta_counter_thesis",
    "mashal_isomorphism",
    "halachic_aggadic_bridge",
    "longitudinal_evolution",
    "biographical_vignette",
    "complementary_elaboration",
]

BeitMidrashStratum = Literal[
    "chazal_piyyut_midrash",
    "rishonim_supercommentaries",
    "kabbalah_zohar_lurianic",
    "maharal_shelah_ramchal",
    "beshtian_chabad_general",
    "polish_pshischa_kotzk_sochatchov",
    "internal_same_parsha_cross_year",
    "internal_cross_parsha",
    "downstream_reception",
]

ParallelReliability = Literal[
    "primary",
    "oral_tradition",
    "biographical_tradition",
    "downstream_reception",
]

SegmentBiurNoteKind = Literal[
    "sefirotic_symbol",
    "philosophical_term",
    "kiyzua_axiom",
    "enumerated_referent",
    "knal_premise",
]


class SegmentBiurNote(_StrictSchemaModel):
    """Band-2 surgical local elucidation entry (`ביאורי החסידות`) without full-sentence `biur_he` overhead."""

    note_id: str = Field(min_length=1)
    kind: SegmentBiurNoteKind
    anchor_he: str = Field(min_length=1)
    explanation_he: str = Field(min_length=1)
    root_ref: str | None = None
    root_display_he: str | None = None
    musag_id: str | None = None
    target_seg_index: StrictInt | None = Field(default=None, ge=1)


class CompositeSugyaStep(_StrictSchemaModel):
    """One stratum step inside a woven multi-stratum `CompositeSugyaThread` footnote essay."""

    stratum: BeitMidrashStratum
    rhetorical_stance: RhetoricalStance
    display_ref_he: str = Field(min_length=1)
    sefaria_ref: str = Field(min_length=1)
    source_url: str | None = None
    excerpt_he: str | None = None
    note_he: str = Field(min_length=1)
    is_biographical_bracket: StrictBool | None = None


class CompositeSugyaThread(_StrictSchemaModel):
    """Multi-stratum composite sugya footnote synthesis weaving Midrash, supercommentary, Kabbalah/Maharal, Halacha, and Chassidus."""

    thread_id: str = Field(min_length=1)
    seg_index: StrictInt = Field(ge=1)
    blueprint_step_id: str | None = None
    dibur_hamatchil_he: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    synthesis_he: str = Field(min_length=1)
    sugya_dossier_id: str | None = None
    see_dossier_ref_he: str | None = None
    steps: tuple[CompositeSugyaStep, ...] = Field(min_length=2)


class SugyaDossierWitness(_StrictSchemaModel):
    """Canonical witness entry inside a cross-maamar reusable `SugyaDossierEntry`."""

    stratum: BeitMidrashStratum
    rhetorical_stance: RhetoricalStance
    display_ref_he: str = Field(min_length=1)
    sefaria_ref: str = Field(min_length=1)
    source_url: str | None = None
    excerpt_he: str | None = None
    role_note_he: str = Field(min_length=1)


class SugyaDossierOccurrence(_StrictSchemaModel):
    """One maamar occurrence pointing to a shared `SugyaDossierEntry` (`וראה שם הערה` deduplication)."""

    maamar_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    year_he: str = ""
    seg_index: StrictInt = Field(ge=1)
    dibur_hamatchil_he: str | None = None
    local_delta_he: str | None = None
    is_primary_note: StrictBool


class SugyaDossierEntry(_StrictSchemaModel):
    """Reusable cross-maamar sugya dossier preventing duplicate composite footnotes across recurring motifs."""

    dossier_id: str = Field(min_length=1)
    anchor_ref: str = Field(min_length=1)
    anchor_display_he: str = Field(min_length=1)
    title_he: str = Field(min_length=1)
    synthesis_he: str = Field(min_length=1)
    primary_maamar_id: str = Field(min_length=1)
    primary_seg_index: StrictInt = Field(ge=1)
    musag_ids: tuple[str, ...] = ()
    witnesses: tuple[SugyaDossierWitness, ...] = ()
    occurrences: tuple[SugyaDossierOccurrence, ...] = ()


class SugyaDossiersStats(_StrictSchemaModel):
    """Summary counts for `data/indexes/sugya_dossiers.json`."""

    dossier_count: StrictInt = Field(ge=0)
    total_occurrences: StrictInt = Field(ge=0)
    deduplicated_occurrence_count: StrictInt = Field(ge=0)
    multi_stratum_count: StrictInt = Field(ge=0)


class SugyaDossiersDocument(_StrictSchemaModel):
    """Top-level `data/indexes/sugya_dossiers.json` contract."""

    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=1)
    stats: SugyaDossiersStats
    dossiers: tuple[SugyaDossierEntry, ...] = ()


class BlueprintStageAlignment(_StrictSchemaModel):
    """Aligned structural stage pair between two whole discourses (`Opening -> Kushya -> Yesod -> Tirutz`)."""

    stage: Literal["opening", "kushya", "mashal", "yesod", "tirutz", "avodah"]
    source_step_id: str | None = None
    target_step_id: str | None = None
    source_summary_he: str
    target_summary_he: str


class BlueprintMatchPair(_StrictSchemaModel):
    """O(1) whole-piece blueprint and conceptual isomorphism counterpart."""

    match_id: str = Field(min_length=1)
    source_maamar_id: str = Field(min_length=1)
    target_kind: Literal["shem_mishmuel_maamar", "external_discourse"]
    target_id: str = Field(min_length=1)
    target_maamar_id: str | None = None
    target_sefaria_ref: str | None = None
    target_display_he: str = Field(min_length=1)
    is_cross_parsha: StrictBool | None = None
    arc_signature: str = Field(min_length=1)
    arc_similarity: float = Field(ge=0.0, le=1.0)
    concept_similarity: float = Field(ge=0.0, le=1.0)
    combined_score: float = Field(ge=0.0, le=1.0)
    rhetorical_stance: Literal[
        "yesod_lineage",
        "shared_kushya_divergent_terutz",
        "plugta_counter_thesis",
        "halachic_aggadic_bridge",
        "longitudinal_evolution",
        "complementary_elaboration",
    ]
    shared_operators: tuple[str, ...] = ()
    shared_musag_ids: tuple[str, ...] = ()
    stage_alignments: tuple[BlueprintStageAlignment, ...] = ()
    summary_he: str = Field(min_length=1)


class BlueprintMatchesStats(_StrictSchemaModel):
    """Summary counts for `data/indexes/blueprint_matches.json`."""

    total_maamarim_indexed: StrictInt = Field(ge=0)
    pair_count: StrictInt = Field(ge=0)
    cross_parsha_pair_count: StrictInt = Field(ge=0)
    external_piece_pair_count: StrictInt = Field(ge=0)


class BlueprintMatchesDocument(_StrictSchemaModel):
    """Top-level `data/indexes/blueprint_matches.json` contract."""

    schema_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    generated_at: str = Field(min_length=1)
    stats: BlueprintMatchesStats
    matches: tuple[BlueprintMatchPair, ...] = ()
