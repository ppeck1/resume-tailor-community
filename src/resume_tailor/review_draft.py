"""Render a source-linked review copy without advancing the release workflow."""

from pathlib import Path

from pydantic import Field

from .contracts import Contract, Credential, Id, JobProfile, Line, Request, Snapshot, subject_matches_excerpt, unique
from .pipeline import (
    assemble_content, default_bold_font, default_font, digest, encoded, hash_files, input_checksums,
    load, load_candidate_and_identity, new_stage, require_supported_route, template_version, verify_profile, write_json,
)
from .suggestions import evidence_suggestions
from .registry import SourceBinding, anchored_excerpt, read_source
from .render import PRIVATE_LABEL, canonical_lines, presentation_rows, verify_docx, verify_pdf, write_docx, write_pdf


class ReviewSelection(Contract):
    evidence_ids: tuple[Id, ...] = Field(min_length=1)
    credential_ids: tuple[Id, ...] = ()
    sources: dict[Id, Line]


def review_draft(
    build: Path, profile_path: Path, candidate_path: Path, selection_path: Path,
    output: Path, font: Path | None = None,
) -> dict:
    build = build.resolve(strict=True)
    output = output.resolve()
    if output.is_relative_to(build) or any(
        (parent / "input-checksums.json").is_file() for parent in output.parents
    ):
        raise ValueError("choose an output directory outside the controlled build stages")
    require_supported_route(build)
    original_inputs = input_checksums(build)
    profile = load(JobProfile, profile_path)
    snapshot = load(Snapshot, build / "job-snapshot.json")
    verify_profile(profile, snapshot)
    candidate, identity = load_candidate_and_identity(candidate_path, build / "identity.json")
    selection = load(ReviewSelection, selection_path)
    unique(selection.evidence_ids, "selected evidence ID")
    unique(selection.credential_ids, "selected credential ID")

    evidence_by_id = {item.id: item for item in candidate.evidence}
    credential_by_id = {item.id: item for item in candidate.credentials}
    if set(selection.evidence_ids) - evidence_by_id.keys() or set(selection.credential_ids) - credential_by_id.keys():
        raise ValueError("the review selection contains an unknown evidence or credential ID")
    evidence = tuple(evidence_by_id[id_] for id_ in selection.evidence_ids)
    credentials = tuple(credential_by_id[id_] for id_ in selection.credential_ids)
    unique([item.claim for item in evidence], "selected evidence text")
    source_hashes = {source.id: source.sha256 for source in candidate.sources}
    source_root = selection_path.resolve().parent
    retained: dict[str, tuple[str, ...]] = {}

    def excerpt(source_id: str, locator: str, label: str) -> str:
        if source_id not in retained:
            path = selection.sources.get(source_id)
            if path is None:
                raise ValueError(f"{label} has no retained source binding")
            binding = SourceBinding(path=path, kind="retained_text")
            retained[source_id] = read_source(source_root, binding, source_hashes[source_id], source_id)
        return anchored_excerpt(retained[source_id], locator, label)

    roles = {role.id: role for role in candidate.roles}
    for role_id in sorted({item.role_id for item in evidence}):
        role = roles[role_id]
        source_text = excerpt(role.source_id, role.locator, role_id)
        if not subject_matches_excerpt(role, source_text):
            raise ValueError(f"role {role_id} differs from its retained source")
    for item in (*evidence, *credentials):
        proposed_reference = item.status == "review" and "reference" in item.allowed_uses
        if item.status == "revoked" or ("resume" not in item.allowed_uses and not proposed_reference):
            raise ValueError(f"{item.id} is unavailable for resume review")
        source_text = excerpt(item.source_id, item.locator, item.id)
        text = item.text if isinstance(item, Credential) else item.claim
        normalized = " ".join(text.split())
        if normalized not in source_text or (isinstance(item, Credential) and normalized != source_text):
            raise ValueError(f"{item.id} differs from its retained source")

    content = assemble_content(candidate, identity, evidence, credentials, {})
    suggestions = evidence_suggestions(profile, candidate)
    unused = {hit["evidence_id"] for row in suggestions for hit in row["candidates"]} - set(selection.evidence_ids)
    request = load(Request, build / "request.json")
    lines = canonical_lines(content)
    lines.insert(1, PRIVATE_LABEL)
    rows = presentation_rows(content, private=True)
    resume_files = ["resume.txt", "resume.pdf", "resume.docx"]
    with new_stage(output) as stage:
        (stage / "resume.txt").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        write_pdf(rows, stage / "resume.pdf", font or default_font(),
                  bold_font=default_bold_font() if font is None else None)
        write_docx(rows, stage / "resume.docx")
        pages = verify_pdf(rows, stage / "resume.pdf", request.page_limit)
        verify_docx(rows, stage / "resume.docx")
        if input_checksums(build) != original_inputs:
            raise ValueError("build inputs changed while preparing the review draft")
        result = {
            "state": "private_review_draft",
            "next_action": "human_review_job_evidence_and_draft",
            "build_id": build.name,
            "job_profile_sha256": digest(encoded(profile)),
            "candidate_sha256": digest(encoded(candidate)),
            "selection_sha256": digest(encoded(selection)),
            "selected_evidence_ids": selection.evidence_ids,
            "selected_credential_ids": selection.credential_ids,
            "verified_source_hashes": {id_: source_hashes[id_] for id_ in sorted(retained)},
            "pdf_pages": pages,
            "template_version": template_version(content),
            "review_only_evidence_suggestions": suggestions,
            "unselected_suggestion_count": len(unused),
            "layout_warnings": (["consider_more_relevant_source_linked_evidence"]
                                if unused and sum(len(item.claim.split()) for item in evidence) < 150 else []),
            "artifact_hashes": hash_files(stage, resume_files),
        }
        write_json(stage / "draft-manifest.json", result)
    return result
