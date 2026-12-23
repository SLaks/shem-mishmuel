#!/usr/bin/env python3
"""
Automated validator for Shem MiShmuel engineering documentation.

Enforces:
  1. `docs/engineering-fixes/INDEX.md` exists and links to every numbered
     `[0-9][0-9]-*.md` fix note without orphans or broken links.
  2. Every numbered note in `docs/engineering-fixes/` starts with `# `,
     contains `## Summary` strictly before `## Details`, has substantive
     content in both sections, and has valid local file links.
  3. Plain-text/Markdown Rule (`AGENTS.md` Rule 1): zero unescaped `$...$`
     or `$$...$$` LaTeX math delimiters across `README.md`, `AGENTS.md`,
     `docs/**/*.md`, and `.agents/**/*.md` outside code spans/fences.
  4. Ongoing maintenance cross-links exist in `AGENTS.md`, `README.md`,
     and `.agents/skills/shem-mishmuel-pipeline/SKILL.md`.
"""

from __future__ import annotations

import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXES_DIR = ROOT / "docs" / "engineering-fixes"
INDEX_PATH = FIXES_DIR / "INDEX.md"

FENCED_CODE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+(?:\s+[^)\s]+)?)\)")
NUMBERED_NOTE_RE = re.compile(r"^\d{2,3}-[a-z0-9-]+\.md$")


def strip_code_blocks_and_spans(text: str) -> str:
    no_fences = FENCED_CODE_RE.sub("", text)
    return INLINE_CODE_RE.sub("", no_fences)


def resolve_local_link(source_md: Path, raw_target: str) -> Path | None:
    target = raw_target.strip().strip("<>")
    if not target or target.startswith(("#", "http://", "https://", "mailto:")):
        return None
    target_no_frag = target.split("#", 1)[0]
    if not target_no_frag:
        return None
    if target_no_frag.lower().startswith("file:///"):
        parsed_url = urllib.parse.urlparse(target_no_frag)
        literal_path = Path(urllib.request.url2pathname(parsed_url.path))
        if literal_path.exists():
            return literal_path
        url_path = urllib.parse.unquote(parsed_url.path)
        marker = f"/{ROOT.name}/"
        if marker in url_path:
            rel_part = url_path.rsplit(marker, 1)[1].lstrip("/")
            if rel_part:
                return (ROOT / rel_part).resolve()
        return literal_path
    return (source_md.parent / urllib.parse.unquote(target_no_frag)).resolve()


def main() -> int:
    errors: list[str] = []

    if not FIXES_DIR.is_dir():
        print(f"DOCS CHECK FAILED: missing directory {FIXES_DIR}")
        return 1
    if not INDEX_PATH.is_file():
        print(f"DOCS CHECK FAILED: missing index {INDEX_PATH}")
        return 1

    note_files = sorted(p for p in FIXES_DIR.glob("*.md") if p.name != "INDEX.md")
    errors.extend(
        f"[docs/engineering-fixes/{nf.name}] Filename must match NN-kebab-case.md"
        for nf in note_files
        if not NUMBERED_NOTE_RE.match(nf.name)
    )
    prefix_buckets: dict[str, list[str]] = {}
    for nf in note_files:
        if NUMBERED_NOTE_RE.match(nf.name):
            num_pref = nf.name.split("-", 1)[0]
            prefix_buckets.setdefault(num_pref, []).append(nf.name)
    grandfathered_dup_prefixes = {"70", "74"}
    for num_pref, names in sorted(prefix_buckets.items()):
        if len(names) > 1 and num_pref not in grandfathered_dup_prefixes:
            errors.append(f"[docs/engineering-fixes] Duplicate numeric prefix {num_pref!r} on notes: {names}")

    index_text = INDEX_PATH.read_text(encoding="utf-8")
    index_links_seen: set[Path] = set()
    for m in MD_LINK_RE.finditer(strip_code_blocks_and_spans(index_text)):
        resolved = resolve_local_link(INDEX_PATH, m.group(1))
        if resolved is None:
            continue
        if not resolved.exists():
            errors.append(f"[INDEX.md] Broken link target: {m.group(1)} -> {resolved}")
        else:
            index_links_seen.add(resolved.resolve())

    for nf in note_files:
        if nf.resolve() not in index_links_seen:
            errors.append(f"[INDEX.md] Missing index link to {nf.name}")

        text = nf.read_text(encoding="utf-8")
        lines = text.splitlines()
        if not lines or not lines[0].startswith("# "):
            errors.append(f"[{nf.name}] Must start with level-1 '# ' heading")

        m_sum = re.search(r"^##\s+Summary\s*$", text, re.MULTILINE)
        m_det = re.search(r"^##\s+Details\s*$", text, re.MULTILINE)
        if not m_sum:
            errors.append(f"[{nf.name}] Missing '## Summary' heading")
        if not m_det:
            errors.append(f"[{nf.name}] Missing '## Details' heading")
        if m_sum and m_det:
            if m_sum.start() >= m_det.start():
                errors.append(f"[{nf.name}] '## Summary' must appear before '## Details'")
            sum_body = text[m_sum.end() : m_det.start()].strip()
            det_body = text[m_det.end() :].strip()
            if len(sum_body) < 80:
                errors.append(f"[{nf.name}] '## Summary' section too short ({len(sum_body)} chars)")
            if len(det_body) < 200:
                errors.append(f"[{nf.name}] '## Details' section too short ({len(det_body)} chars)")

        for lm in MD_LINK_RE.finditer(strip_code_blocks_and_spans(text)):
            resolved = resolve_local_link(nf, lm.group(1))
            if resolved is not None and not resolved.exists():
                errors.append(f"[{nf.name}] Broken link target: {lm.group(1)} -> {resolved}")

    # Check LaTeX math delimiter rule & link integrity across repository Markdown docs
    doc_candidates: list[Path] = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "local_db" / "AUTHOR_SPEC.md"]
    doc_candidates.extend(sorted((ROOT / "docs").rglob("*.md")))
    doc_candidates.extend(sorted((ROOT / ".agents").rglob("*.md")))
    if (ROOT / "local_db" / "logs").is_dir():
        doc_candidates.extend(sorted((ROOT / "local_db" / "logs").glob("*.md")))

    for md_path in doc_candidates:
        if not md_path.exists():
            continue
        prose = strip_code_blocks_and_spans(md_path.read_text(encoding="utf-8"))
        for fm in MD_LINK_RE.finditer(prose):
            raw_t = fm.group(1).strip().strip("<>")
            if raw_t.lower().startswith("file:///"):
                errors.append(
                    f"[{md_path.relative_to(ROOT)}] Non-portable file:/// link forbidden (use relative path): {raw_t}"
                )
        # Ignore escaped \$ literals
        prose_unescaped = prose.replace(r"\$", "")
        if "$$" in prose_unescaped:
            errors.append(f"[{md_path.relative_to(ROOT)}] Contains forbidden '$$' LaTeX display-math delimiter")
        for para_idx, para in enumerate(prose_unescaped.split("\n\n"), 1):
            if para.count("$") >= 2:
                errors.append(
                    f"[{md_path.relative_to(ROOT)} para {para_idx}] Contains multiple unescaped '$' characters (LaTeX math risk)"
                )

    # Check maintenance wiring in AGENTS.md, README.md, and SKILL.md
    agents_txt = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    readme_txt = (ROOT / "README.md").read_text(encoding="utf-8")
    skill_txt = (ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "SKILL.md").read_text(encoding="utf-8")
    for label, txt in [("AGENTS.md", agents_txt), ("README.md", readme_txt), ("SKILL.md", skill_txt)]:
        if "docs/engineering-fixes/INDEX.md" not in txt:
            errors.append(f"[{label}] Missing reference to docs/engineering-fixes/INDEX.md")

    # Check declarative pipeline manifest DAG & SKILL.md entrypoint parity
    import sys

    scripts_dir = str(ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from smlib.pipeline_manifest import (
        MANUAL_UTILITIES,
        PIPELINE_STAGES,
        validate_manifest_dag,
        validate_script_classification,
    )

    errors.extend(validate_manifest_dag(repo_root=ROOT))
    errors.extend(validate_script_classification(repo_root=ROOT))
    for st in PIPELINE_STAGES:
        ep_name = Path(st.entrypoint).name
        if ep_name not in skill_txt:
            errors.append(
                f"[SKILL.md] Missing pipeline manifest stage {st.stage_id!r} ({st.step_label}): {st.entrypoint}"
            )
    combined_ops_docs = "\n".join([skill_txt, agents_txt])
    for mu in MANUAL_UTILITIES:
        ep_name = Path(mu.entrypoint).name
        if ep_name not in combined_ops_docs:
            errors.append(
                f"[SKILL.md / AGENTS.md] Missing manual_utility documentation for {mu.utility_id!r}: {mu.entrypoint}"
            )

    if errors:
        print(f"DOCS CHECK FAILED ({len(errors)} error(s)):")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        f"DOCS CHECK PASSED! {len(note_files)} engineering-fix notes indexed in INDEX.md, "
        f"all links verified, and {len(doc_candidates)} Markdown docs checked for AGENTS.md Rule 1 & Rule 4."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
