"""Run the local pipeline and publish complete stages atomically."""

from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import version
from itertools import chain, repeat
from pathlib import Path
import json
import os
import sys
import tempfile
from time import sleep
from uuid import uuid4

from . import __version__
from .contracts import (
    Approval, Candidate, Claim, Coverage, Credential, EligibilityReview, Evidence, Experience,
    FinalCoverage, Identity, IntakeReview, JobProfile,
    Match, Request, Requirement, ResumeContent, RevisionParent, Snapshot, WorkSample, canonical_json_bytes as encoded,
)
from .eligibility import checked_gates
from .intake import analyze, findings
from .qualification import federal_reasons
from .registry import freeze_registry, verify_registry
from .render import (
    DEFAULT_SECTION_ORDER, TEMPLATE_VERSION, canonical_lines, presentation_rows,
    verify_docx, verify_pdf, write_docx, write_pdf,
)
from .resume_style import DEFAULT_RESUME_STYLE, ResumeStyle, font_paths

POLICY_VERSION = "private_sector_general@0.2"
EMPLOYMENT_ORDER = "current_then_end_date"
AUTO_SELECTION_CHARS_PER_PAGE = 1050
WEIGHTS = {"required": 10, "preferred": 5, "responsibility": 4}
INPUT_FILES = [
    "request.json", "candidate.json", "identity.json", "job-source.txt", "job-snapshot.json", "job-profile.json",
]
JOB_REVIEW_FILES = ["job-profile.json", "approval.json", "coverage-report.json"]
PREVIEW_FILES = ["resume-content.json", "resume-plan.json", "resume.txt", "validation-report.json",
                 "final-coverage.json", "eligibility-review.json"]
EXPORT_NAMES = {"txt": "application/resume.txt", "json": "audit/resume-content.json",
                "pdf": "application/resume.pdf", "docx": "application/resume.docx"}
RELEASE_ONLY_FIELDS = {
    "approved_preview_sha256", "job_approval", "final_approval", "required_gap_acknowledgments",
    "visual_review", "docx_pages_attested", "artifact_hashes",
}
def digest(data: bytes) -> str:
    return "sha256:" + sha256(data).hexdigest()


def hash_files(directory: Path, names: list[str]) -> dict[str, str]:
    return {name: digest((directory / name).read_bytes()) for name in names}


def write_json(path: Path, value) -> None:
    path.write_bytes(encoded(value))


def load_candidate_and_identity(candidate_path: Path, identity_path: Path) -> tuple[Candidate, Identity]:
    candidate = load(Candidate, candidate_path)
    identity = load(Identity, identity_path)
    if candidate.id != identity.candidate_id:
        raise ValueError("candidate and identity IDs differ")
    return candidate, identity


def load(model, path: Path):
    return model.model_validate_json(path.read_bytes())


@contextmanager
def new_stage(destination: Path):
    if destination.exists():
        raise ValueError(f"{destination.name} already exists for this build")
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".staging-") as temporary:
        stage = Path(temporary) / destination.name
        stage.mkdir()
        yield stage
        for delay in (0.04, 0.12, 0.3, None):
            try:
                stage.rename(destination)
                break
            except PermissionError as error:
                # Windows may briefly hold a newly written file open.
                if delay is None or getattr(error, "winerror", None) not in {5, 32, 33} or destination.exists():
                    raise
                sleep(delay)


def split_requirements(text: str) -> tuple[Requirement, ...]:
    """Propose requirements from known headings for explicit human review."""
    return scan_requirements(text)[0]


def scan_requirements(text: str) -> tuple[tuple[Requirement, ...], bool]:
    proposals, spans = analyze(text)
    return proposals, any(span.issue == "unclassified_qualification" for span in spans)


def intake_audit(build: Path, profile: JobProfile) -> list[dict]:
    snapshot = load(Snapshot, build / "job-snapshot.json")
    verify_profile(profile, snapshot)
    path = build / "job-review" / "intake-review.json"
    audit = load(IntakeReview, path) if path.is_file() else None
    if audit and audit.job_profile_sha256 != digest(encoded(profile)):
        raise ValueError("the intake review belongs to a different job profile version")
    return findings(snapshot.text, profile, audit.exclusions if audit else None)


def manual_federal_reasons(build: Path) -> list[str]:
    snapshot = load(Snapshot, build / "job-snapshot.json")
    request = load(Request, build / "request.json")
    return federal_reasons(snapshot.text, request.profile)


def require_supported_route(build: Path) -> None:
    input_checksums(build)
    if manual_federal_reasons(build):
        raise ValueError("federal posting requires manual review; private-sector approval, preview, and release are disabled")


def job_review_hashes(build: Path) -> dict[str, str]:
    review = build / "job-review"
    optional = ["intake-review.json"] if (review / "intake-review.json").is_file() else []
    return hash_files(review, JOB_REVIEW_FILES + optional)


def verify_profile(profile: JobProfile, snapshot: Snapshot) -> None:
    if digest(snapshot.text.encode()) != snapshot.text_sha256 or profile.snapshot_sha256 != snapshot.text_sha256:
        raise ValueError("job profile and normalized snapshot hashes do not match")
    spans = set()
    for requirement in profile.requirements:
        span = (requirement.start, requirement.end)
        if span in spans:
            raise ValueError(f"{requirement.id} reuses another requirement's span")
        if requirement.end > len(snapshot.text) or snapshot.text[slice(*span)] != requirement.quote:
            raise ValueError(f"{requirement.id} does not quote its declared source span")
        spans.add(span)


def create_build(
    root: Path, candidate_path: Path, identity_path: Path, job_path: Path,
    title: str, employer: str, request: Request, registry_path: Path | None = None,
    *, previous_review: tuple[JobProfile, Approval, IntakeReview | None] | None = None,
    build_id: str | None = None,
) -> Path:
    candidate, identity = load_candidate_and_identity(candidate_path, identity_path)
    if registry_path is not None:
        request = Request.model_validate({
            **request.model_dump(mode="json"), "registry_file": str(registry_path.resolve(strict=True)),
        })
    if request.registry_file:
        verify_registry(Path(request.registry_file), candidate, identity)
    with job_path.open("rb") as source:
        raw = source.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("pasted job file is larger than 1 MB")
    job_text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    snapshot = Snapshot(raw_sha256=digest(raw), text=job_text, text_sha256=digest(job_text.encode()))
    profile = JobProfile(
        snapshot_sha256=snapshot.text_sha256, title=title, employer=employer,
        requirements=split_requirements(snapshot.text),
    )
    verify_profile(profile, snapshot)
    if previous_review:
        older_profile, older_approval, older_intake = previous_review
        verify_profile(older_profile, snapshot)
        if older_approval.approved_sha256 != digest(encoded(older_profile)):
            raise ValueError("the parent job approval does not match its job profile")
    root.mkdir(parents=True, exist_ok=True)
    build = root / (build_id or uuid4().hex)
    with new_stage(build) as stage:
        (stage / "job-source.txt").write_bytes(raw)
        for name, value in {
            "request": request, "candidate": candidate, "identity": identity,
            "job-snapshot": snapshot, "job-profile": profile,
        }.items():
            write_json(stage / f"{name}.json", value)
        write_json(stage / "input-checksums.json", hash_files(stage, INPUT_FILES))
        if previous_review:
            retained = stage / "job-review"
            retained.mkdir()
            write_json(retained / "job-profile.json", older_profile)
            write_json(retained / "approval.json", older_approval)
            write_json(retained / "coverage-report.json", assess(older_profile, candidate))
            if older_intake:
                write_json(retained / "intake-review.json", older_intake)
    return build


def revise(
    parent: Path, *, candidate: Path | None = None, identity: Path | None = None, job: Path | None = None,
    title: str | None = None, employer: str | None = None, formats: tuple[str, ...] | None = None,
    page_limit: int | None = None, registry: Path | None = None, reopen_job: bool = False,
) -> Path:
    parent = parent.resolve(strict=True)
    inputs = input_checksums(parent)
    previous = load(Request, parent / "request.json")
    initial_profile = load(JobProfile, parent / "job-profile.json")
    has_job_review = (parent / "job-review").is_dir()
    profile, _ = reviewed(parent) if has_job_review else (initial_profile, None)
    if job is not None and (not title or not employer):
        raise ValueError("a replacement job source requires its title and employer")
    previous_review = None
    if has_job_review and not (job or title or employer or reopen_job):
        path = parent / "job-review" / "intake-review.json"
        intake_audit(parent, profile)
        previous_review = (profile, load(Approval, parent / "job-review" / "approval.json"),
                           load(IntakeReview, path) if path.is_file() else None)
    request = Request(
        profile=previous.profile,
        formats=previous.formats if formats is None else formats,
        page_limit=previous.page_limit if page_limit is None else page_limit,
        registry_file=previous.registry_file,
        parent=RevisionParent(build_id=parent.name, input_manifest_sha256=digest(encoded(inputs))),
    )
    return create_build(
        parent.parent, candidate or parent / "candidate.json", identity or parent / "identity.json",
        job or parent / "job-source.txt", title or profile.title, employer or profile.employer,
        request, registry, previous_review=previous_review,
    )


def input_checksums(build: Path) -> dict[str, str]:
    stored = json.loads((build / "input-checksums.json").read_bytes())
    if stored != hash_files(build, INPUT_FILES):
        raise ValueError("a saved input changed. Start a new build to change candidate data or the source listing")
    return stored


def approval(actor: str, subject_sha: str) -> Approval:
    return Approval(actor=actor, approved_at=datetime.now(UTC).isoformat(), approved_sha256=subject_sha)


def concept_key(value: str) -> str:
    return " ".join(value.casefold().split())


def assess(profile: JobProfile, candidate: Candidate) -> Coverage:
    allowed = [item for item in candidate.evidence if item.status == "approved" and "resume" in item.allowed_uses]
    index: dict[str, set[str]] = {}
    for item in allowed:
        for concept in item.direct_support:
            index.setdefault(concept_key(concept), set()).add(item.id)
    rows = []
    required_gaps = []
    hard_gates = []
    for requirement in profile.requirements:
        if requirement.kind == "hard_gate":
            hard_gates.append(requirement.id)
            rows.append(Match(requirement_id=requirement.id, status="manual_review_required", evidence_ids=(),
                              explanation="Eligibility requires a separate human disposition."))
            continue
        ids = tuple(sorted(index.get(concept_key(requirement.concept), ())))
        if not ids and requirement.kind == "required":
            required_gaps.append(requirement.id)
        rows.append(Match(
            requirement_id=requirement.id, status="direct" if ids else "unsupported", evidence_ids=ids,
            explanation="Matches an approved evidence concept." if ids else "No approved evidence for this concept.",
        ))
    return Coverage(rows=tuple(rows), required_gaps=tuple(required_gaps), hard_gates_to_review=tuple(hard_gates))


def approve_job(build: Path, actor: str, expected: str, review_path: Path | None = None,
                intake_review_path: Path | None = None) -> Coverage:
    require_supported_route(build)
    snapshot = load(Snapshot, build / "job-snapshot.json")
    profile = load(JobProfile, review_path or build / "job-profile.json")
    verify_profile(profile, snapshot)
    if not profile.requirements:
        raise ValueError("the reviewed job profile needs at least one source-linked requirement")
    profile_sha = digest(encoded(profile))
    if profile_sha != expected:
        raise ValueError(f"job profile changed or hash does not match. Current hash: {profile_sha}")
    intake_review = load(IntakeReview, intake_review_path) if intake_review_path else None
    if intake_review:
        if intake_review.job_profile_sha256 != profile_sha:
            raise ValueError("the intake review belongs to a different job profile version")
        findings(snapshot.text, profile, intake_review.exclusions)
    candidate, identity = load_candidate_and_identity(build / "candidate.json", build / "identity.json")
    request = load(Request, build / "request.json")
    if request.registry_file:
        verify_registry(Path(request.registry_file), candidate, identity)
    coverage = assess(profile, candidate)
    with new_stage(build / "job-review") as stage:
        write_json(stage / "job-profile.json", profile)
        write_json(stage / "approval.json", approval(actor, profile_sha))
        write_json(stage / "coverage-report.json", coverage)
        if intake_review:
            write_json(stage / "intake-review.json", intake_review)
    return coverage


def reviewed(build: Path) -> tuple[JobProfile, Coverage]:
    input_checksums(build)
    review = build / "job-review"
    profile = load(JobProfile, review / "job-profile.json")
    verify_profile(profile, load(Snapshot, build / "job-snapshot.json"))
    if load(Approval, review / "approval.json").approved_sha256 != digest(encoded(profile)):
        raise ValueError("the reviewed job profile changed after approval")
    coverage = assess(profile, load(Candidate, build / "candidate.json"))
    if coverage != load(Coverage, review / "coverage-report.json"):
        raise ValueError("the saved coverage report changed")
    return profile, coverage


def assemble_content(
    candidate: Candidate, identity: Identity, selected: tuple[Evidence, ...],
    credentials: tuple[Credential, ...], by_claim: dict[str, set[str]],
    *, employment_order: str = EMPLOYMENT_ORDER,
) -> ResumeContent:
    if employment_order not in {EMPLOYMENT_ORDER, "start_date"}:
        raise ValueError("unknown employment ordering in preview")
    role_ids = {item.role_id for item in selected}
    roles = {role.id: role for role in candidate.roles if role.id in role_ids}
    chosen_ids = tuple(dict.fromkeys(item.role_id for item in selected))
    # The selected evidence controls which section leads. Employment dates
    # control the ordering within Experience.
    by_section = {}
    for role_id in chosen_ids:
        role = roles[role_id]
        key = role.kind if isinstance(role, WorkSample) else "employment"
        by_section.setdefault(key, []).append(role)
    if "employment" in by_section:
        employment = by_section["employment"]
        if employment_order == "start_date":
            employment.sort(key=lambda role: (role.start_date, role.id), reverse=True)
        else:
            employment.sort(
                key=lambda role: (role.end_date is None, role.end_date or "", role.start_date, role.id),
                reverse=True,
            )
    ordered_roles = (role for section in by_section.values() for role in section)
    entries = tuple(
        Experience(role=role, claims=tuple(
            Claim(evidence_id=item.id, source_id=item.source_id, locator=item.locator,
                  requirement_ids=tuple(sorted(by_claim.get(item.id, ()))), text=item.claim)
            for item in selected if item.role_id == role.id
        ))
        for role in ordered_roles if role.id in role_ids
    )
    return ResumeContent(candidate_id=candidate.id, display_name=identity.name,
                         contacts=identity.contacts, experience=entries, credentials=credentials)


def compose(
    profile: JobProfile, coverage: Coverage, candidate: Candidate, identity: Identity, page_limit: int,
    verified_credential_ids: tuple[str, ...] = (), included_evidence_ids: tuple[str, ...] = (),
    *, exact_selection: bool = False, employment_order: str = EMPLOYMENT_ORDER,
) -> tuple[ResumeContent, dict]:
    requirements = {requirement.id: requirement for requirement in profile.requirements}
    evidence = {item.id: item for item in candidate.evidence}
    by_claim: dict[str, set[str]] = {}
    for match in coverage.rows:
        for item_id in match.evidence_ids:
            by_claim.setdefault(item_id, set()).add(match.requirement_id)

    if len(set(included_evidence_ids)) != len(included_evidence_ids):
        raise ValueError("explicitly included evidence IDs must be unique")
    for item_id in included_evidence_ids:
        item = evidence.get(item_id)
        if item is None or item.status != "approved" or "resume" not in item.allowed_uses:
            raise ValueError(f"explicitly included evidence {item_id} is unavailable for resume use")
    available = set() if exact_selection else set(by_claim) - set(included_evidence_ids)
    covered: set[str] = set()
    selected = []
    credentials = tuple(item for item in candidate.credentials if item.id in verified_credential_ids)
    credential_cost = sum(len(item.text) + 35 for item in credentials) + 35 * len({item.kind for item in credentials})
    # Exact operator selections use the rendered page limit and layout review.
    remaining = float("inf") if exact_selection else page_limit * AUTO_SELECTION_CHARS_PER_PAGE - credential_cost
    role_ids: set[str] = set()
    used_text: set[str] = set()
    roles = {role.id: role for role in candidate.roles}
    for explicit_id in chain(included_evidence_ids, repeat(None, len(available))):
        if explicit_id is not None:
            item_id = explicit_id
        else:
            score = {
                item_id: sum(WEIGHTS[requirements[req_id].kind] for req_id in by_claim[item_id] - covered)
                for item_id in available
            }
            item_id = min(available, key=lambda value: (-score[value], value))
            available.remove(item_id)
            if score[item_id] <= 0:
                break
        item = evidence[item_id]
        role = roles[item.role_id]
        cost = len(item.claim) + 35
        if role.id not in role_ids:
            cost += (len(role.title) + (35 if role.url else 0) + 35 if isinstance(role, WorkSample)
                     else len(role.official_title) + len(role.organization) + 80)
        if cost > remaining or item.claim in used_text:
            if explicit_id is not None:
                raise ValueError(f"explicitly included evidence {item_id} exceeds the draft budget or duplicates text")
            continue
        selected.append(item)
        role_ids.add(role.id)
        used_text.add(item.claim)
        covered.update(by_claim.get(item_id, ()))
        remaining -= cost

    if not selected:
        raise ValueError("no qualifying approved evidence fits the draft")
    content = assemble_content(candidate, identity, tuple(selected), credentials, by_claim,
                               employment_order=employment_order)
    plan = {
        "policy_version": POLICY_VERSION,
        "page_limit": page_limit,
        "selected_evidence_ids": [item.id for item in selected],
        "presented_requirement_ids": sorted(covered),
        "direct_but_not_presented": sorted({row.requirement_id for row in coverage.rows if row.status == "direct"} - covered),
    }
    if credentials:
        plan["selected_credential_ids"] = [item.id for item in credentials]
    return content, plan


def template_version(content: ResumeContent) -> str:
    work = "+selected-work" if any(isinstance(entry.role, WorkSample) for entry in content.experience) else ""
    return TEMPLATE_VERSION + ("+credentials" if content.credentials else "") + work


def resume_content_payload(content: ResumeContent) -> dict:
    # Keep credential-free artifacts byte-compatible with older releases.
    return content.model_dump(mode="json", exclude=None if content.credentials else {"credentials"})


def final_coverage(profile: JobProfile, assessment: Coverage, presented: list[str]) -> FinalCoverage:
    represented = set(presented)
    gaps = set(assessment.required_gaps)
    return FinalCoverage(
        required_gaps=tuple(sorted(gaps)),
        required_omissions=tuple(sorted(
            requirement.id for requirement in profile.requirements
            if requirement.kind == "required" and requirement.id not in represented | gaps
        )),
        preferred_omissions=tuple(sorted(
            requirement.id for requirement in profile.requirements
            if requirement.kind == "preferred" and requirement.id not in represented
        )),
        presented_requirements=tuple(sorted(represented)),
    )


def check_eligibility(
    profile: JobProfile, candidate: Candidate, coverage: Coverage, review: EligibilityReview,
    registry_stamp: dict | None = None,
) -> tuple[str, ...]:
    if review.job_profile_sha256 != digest(encoded(profile)):
        raise ValueError("the eligibility review belongs to a different job profile version")
    return checked_gates(profile, candidate, coverage, review, registry_stamp)


def document_versions(formats: tuple[str, ...]) -> dict[str, str]:
    packages = {"pdf": ("reportlab", "pypdf"), "docx": ("python-docx",)}
    return {package: version(package) for form in formats for package in packages.get(form, ())}


def default_font() -> Path:
    return font_paths("Arial")[0]


def default_bold_font() -> Path | None:
    bold = default_font().with_name("arialbd.ttf")
    return bold if bold.is_file() else None


def pdf_font_path(font: Path | None) -> Path:
    path = font if font is not None else default_font()
    if not path.is_file():
        if font is None:
            raise ValueError("Arial is missing. Install it on Windows or use the CLI with --pdf-font and a TrueType font.")
        raise ValueError("The --pdf-font file was not found. Choose an existing TrueType font.")
    return path


def preview(
    build: Path, accepted_gaps: list[str], font: Path | None, eligibility_path: Path | None = None,
    *, included_evidence_ids: tuple[str, ...] = (), selected_credential_ids: tuple[str, ...] | None = None,
    section_order: tuple[str, ...] = DEFAULT_SECTION_ORDER, style: ResumeStyle = DEFAULT_RESUME_STYLE,
) -> str:
    require_supported_route(build)
    profile, coverage = reviewed(build)
    request = load(Request, build / "request.json")
    candidate, identity = load_candidate_and_identity(build / "candidate.json", build / "identity.json")
    registry_stamp = verify_registry(Path(request.registry_file), candidate, identity) if request.registry_file else None
    credential_ids = tuple(registry_stamp.get("credential_ids", ())) if registry_stamp else ()
    if selected_credential_ids is not None:
        if not set(selected_credential_ids).issubset(credential_ids):
            raise ValueError("the review selection includes an unapproved credential")
        credential_ids = selected_credential_ids
    content, plan = compose(
        profile, coverage, candidate, identity, request.page_limit, credential_ids, included_evidence_ids,
        exact_selection=selected_credential_ids is not None,
    )
    evidence_in_draft = final_coverage(profile, coverage, plan["presented_requirement_ids"])
    ordinary_gaps = set(evidence_in_draft.required_gaps + evidence_in_draft.required_omissions)
    if set(accepted_gaps) - ordinary_gaps:
        raise ValueError("--accept-gap only applies to required gaps or omissions in the draft")
    eligibility = load(EligibilityReview, eligibility_path) if eligibility_path else EligibilityReview(
        job_profile_sha256=digest(encoded(profile)),
    )
    unresolved = check_eligibility(profile, candidate, coverage, eligibility, registry_stamp)
    intake = intake_audit(build, profile)
    versions = document_versions(request.formats)
    lines = canonical_lines(content, section_order=section_order)
    rows = presentation_rows(content, section_order=section_order)
    font_sha = bold_font_sha = None
    with new_stage(build / "preview") as stage:
        write_json(stage / "resume-content.json", resume_content_payload(content))
        write_json(stage / "resume-plan.json", plan)
        write_json(stage / "final-coverage.json", evidence_in_draft)
        write_json(stage / "eligibility-review.json", eligibility)
        (stage / "resume.txt").write_bytes(("\n".join(lines) + "\n").encode())
        filenames = PREVIEW_FILES.copy()
        checks = {"claim_fidelity": "verbatim approved evidence", "docx_layout": "not requested"}
        if "pdf" in request.formats:
            if font is None and style.font != "Arial":
                font_path, bold_path = font_paths(style.font)
                if not font_path.is_file():
                    raise ValueError(f"{style.font} is unavailable. Choose an installed font under résumé layout.")
                bold_path = bold_path if bold_path.is_file() else None
            else:
                font_path = pdf_font_path(font)
                bold_path = default_bold_font() if font is None else None
            font_bytes = font_path.read_bytes()
            font_sha = digest(font_bytes)
            local_font = stage / "render-font.ttf"
            local_font.write_bytes(font_bytes)
            local_bold = None
            if bold_path:
                bold_bytes = bold_path.read_bytes()
                bold_font_sha = digest(bold_bytes)
                local_bold = stage / "render-font-bold.ttf"
                local_bold.write_bytes(bold_bytes)
            write_pdf(rows, stage / "resume.pdf", local_font, bold_font=local_bold, style=style)
            local_font.unlink()
            if local_bold:
                local_bold.unlink()
            checks["pdf_pages"] = verify_pdf(rows, stage / "resume.pdf", request.page_limit)
            filenames.append("resume.pdf")
        if "docx" in request.formats:
            write_docx(rows, stage / "resume.docx", style=style)
            verify_docx(rows, stage / "resume.docx", style=style)
            checks["docx_layout"] = "requires manual pagination and visual review"
            filenames.append("resume.docx")
        checks["text_order"] = "passed"
        checks["intake_spans"] = intake
        write_json(stage / "validation-report.json", checks)
        metadata = {
            "build_id": build.name,
            "requested_formats": request.formats,
            "parent": request.parent.model_dump(mode="json") if request.parent else None,
            "input_hashes": input_checksums(build),
            "job_review_hashes": job_review_hashes(build),
            "unresolved_intake_span_ids": [item["id"] for item in intake if item["status"] == "unresolved"],
            "evidence_registry": registry_stamp,
            "acknowledged_required_gaps": sorted(set(accepted_gaps)),
            "unresolved_hard_gates": unresolved,
            "policy_version": POLICY_VERSION,
            "employment_order": EMPLOYMENT_ORDER,
            "template_version": template_version(content),
            "pipeline_version": __version__,
            "python_version": sys.version.split()[0],
            "document_versions": versions,
            "pdf_font_sha256": font_sha,
            "pdf_bold_font_sha256": bold_font_sha,
            "preview_files": hash_files(stage, filenames),
            "render_receipt_version": 1,
        }
        if included_evidence_ids:
            metadata["included_evidence_ids"] = included_evidence_ids
        if selected_credential_ids is not None:
            metadata["selected_credential_ids"] = selected_credential_ids
        if section_order != DEFAULT_SECTION_ORDER:
            metadata["section_order"] = section_order
        if style != DEFAULT_RESUME_STYLE:
            metadata["style"] = style.model_dump(mode="json")
        write_json(stage / "preview-manifest.json", metadata)
        write_json(stage / "render-receipt.json", {"preview_sha256": digest(encoded(metadata))})
    return digest(encoded(metadata))


def release(
    build: Path, actor: str, expected: str, visual_review: bool, docx_pages: int | None,
    accepted_gaps: list[str] | None = None,
) -> Path:
    require_supported_route(build)
    profile, coverage = reviewed(build)
    request = load(Request, build / "request.json")
    draft = build / "preview"
    metadata = json.loads((draft / "preview-manifest.json").read_bytes())
    preview_sha = digest(encoded(metadata))
    if metadata.get("build_id") != build.name:
        raise ValueError("preview belongs to a different build")
    if "requested_formats" in metadata and tuple(metadata["requested_formats"]) != request.formats:
        raise ValueError("preview formats differ from the requested formats")
    if not request.registry_file or not metadata.get("evidence_registry"):
        raise ValueError("this preview lacks verified evidence approval. Start a new build with --registry before release")
    names = PREVIEW_FILES.copy()
    names.extend(f"resume.{form}" for form in request.formats if form in {"pdf", "docx"})
    if preview_sha != expected or hash_files(draft, names) != metadata["preview_files"]:
        raise ValueError("preview changed or approval hash does not match")
    verify_render_receipt(draft, metadata)
    if input_checksums(build) != metadata["input_hashes"] or (
        job_review_hashes(build) != metadata["job_review_hashes"]
    ):
        raise ValueError("approved inputs or job review changed after preview")
    if {"pdf", "docx"}.intersection(request.formats) and not visual_review:
        raise ValueError("review the output layout and pass --visual-reviewed before release")
    if "docx" in request.formats and not (docx_pages and 1 <= docx_pages <= request.page_limit):
        raise ValueError(f"report the inspected DOCX page count with --docx-pages (1 to {request.page_limit})")
    if "docx" not in request.formats and docx_pages is not None:
        raise ValueError("DOCX page count was supplied for a build without DOCX")
    candidate, identity = load_candidate_and_identity(build / "candidate.json", build / "identity.json")
    registry_path = Path(request.registry_file)
    registry_stamp = verify_registry(registry_path, candidate, identity)
    if registry_stamp != metadata["evidence_registry"]:
        raise ValueError("the evidence registry changed after preview. Review a new preview before release")
    credential_ids = tuple(metadata.get("selected_credential_ids", registry_stamp.get("credential_ids", ())))
    if not set(credential_ids).issubset(registry_stamp.get("credential_ids", ())):
        raise ValueError("preview contains an unapproved credential")
    included_evidence_ids = tuple(metadata.get("included_evidence_ids", ()))
    canonical_content, canonical_plan = compose(
        profile, coverage, candidate, identity, request.page_limit, credential_ids, included_evidence_ids,
        exact_selection="selected_credential_ids" in metadata,
        employment_order=metadata.get("employment_order", "start_date"),
    )
    if (metadata.get("policy_version"), metadata.get("template_version")) != (
        POLICY_VERSION, template_version(canonical_content),
    ):
        raise ValueError("the policy or template changed after preview. Review a new preview before release")
    if canonical_content != load(ResumeContent, draft / "resume-content.json") or (
        canonical_plan != json.loads((draft / "resume-plan.json").read_bytes())
    ):
        raise ValueError("draft content or plan differs from the selected approved evidence")
    canonical_coverage = final_coverage(profile, coverage, canonical_plan["presented_requirement_ids"])
    if canonical_coverage != load(FinalCoverage, draft / "final-coverage.json"):
        raise ValueError("the final coverage report differs from the selected evidence")
    eligibility = load(EligibilityReview, draft / "eligibility-review.json")
    unresolved_intake = [item["id"] for item in intake_audit(build, profile)
                         if item["status"] == "unresolved"]
    if unresolved_intake:
        raise ValueError("draft only. Unresolved job intake spans: " + ", ".join(unresolved_intake))
    unresolved = check_eligibility(profile, candidate, coverage, eligibility, registry_stamp)
    if unresolved:
        raise ValueError("draft only. Unmet or unresolved hard gates: " + ", ".join(unresolved))
    required_ack = set(canonical_coverage.required_gaps + canonical_coverage.required_omissions)
    acknowledged = set(metadata["acknowledged_required_gaps"]) | set(accepted_gaps or ())
    if acknowledged != required_ack:
        raise ValueError("acknowledge these required gaps or omissions: " + ", ".join(sorted(required_ack)))
    destination = build / "release"
    with freeze_registry(registry_path), new_stage(destination) as stage:
        if verify_registry(registry_path, candidate, identity) != registry_stamp:
            raise ValueError("the evidence registry changed before publication")
        artifact_hashes = {}
        for form in request.formats:
            path = EXPORT_NAMES[form]
            name = Path(path).name
            content = (draft / name).read_bytes()
            artifact_hash = digest(content)
            if artifact_hash != metadata["preview_files"][name]:
                raise ValueError(f"{name} changed before publication")
            output = stage / path
            output.parent.mkdir(exist_ok=True)
            output.write_bytes(content)
            artifact_hashes[path] = artifact_hash
        verify_application_content(
            stage, canonical_content, request.page_limit, artifact_hashes,
            section_order=tuple(metadata.get("section_order", DEFAULT_SECTION_ORDER)),
            style=ResumeStyle.model_validate(metadata.get("style", {})),
        )
        write_json(stage / "build-manifest.json", {
            **metadata,
            "approved_preview_sha256": preview_sha,
            "job_approval": load(Approval, build / "job-review" / "approval.json").model_dump(mode="json"),
            "final_approval": approval(actor, preview_sha).model_dump(mode="json"),
            "required_gap_acknowledgments": {req_id: actor for req_id in sorted(acknowledged)},
            "visual_review": visual_review,
            "docx_pages_attested": docx_pages,
            "artifact_hashes": artifact_hashes,
        })
        if verify_registry(registry_path, candidate, identity) != registry_stamp:
            raise ValueError("the evidence registry changed while preparing the release")
    return destination


def verify_render_receipt(draft: Path, metadata: dict) -> None:
    path = draft / "render-receipt.json"
    if metadata.get("render_receipt_version") == 1 or path.exists():
        if not path.is_file() or json.loads(path.read_bytes()) != {"preview_sha256": digest(encoded(metadata))}:
            raise ValueError("the preview differs from its original render receipt")


def verify_application_content(output: Path, content: ResumeContent, page_limit: int, names, *,
                               section_order: tuple[str, ...] = DEFAULT_SECTION_ORDER,
                               style: ResumeStyle = DEFAULT_RESUME_STYLE) -> None:
    from .render import PRIVATE_LABEL

    rows = presentation_rows(content, section_order=section_order)
    if any(PRIVATE_LABEL.casefold() in row.text.casefold() for row in rows):
        raise ValueError("a private review label appears in the application content")
    if EXPORT_NAMES["pdf"] in names:
        verify_pdf(rows, output / EXPORT_NAMES["pdf"], page_limit, clean=True)
    if EXPORT_NAMES["docx"] in names:
        verify_docx(rows, output / EXPORT_NAMES["docx"], clean=True, style=style)
    if EXPORT_NAMES["txt"] in names:
        expected = "\n".join(canonical_lines(content, section_order=section_order)) + "\n"
        if (output / EXPORT_NAMES["txt"]).read_bytes() != expected.encode():
            raise ValueError("released text differs from the selected content")


def approved_preview(manifest: dict) -> dict:
    preview = {name: value for name, value in manifest.items() if name not in RELEASE_ONLY_FIELDS}
    approved_sha = digest(encoded(preview))
    approval = Approval.model_validate(manifest.get("final_approval"))
    if approved_sha != manifest.get("approved_preview_sha256") or approved_sha != approval.approved_sha256:
        raise ValueError("release manifest differs from the approved preview")
    return preview


def approved_artifact_names(build: Path, preview: dict) -> tuple[set[str] | None, str]:
    if "requested_formats" in preview:
        request = Request.model_validate({"formats": preview["requested_formats"]})
        return {EXPORT_NAMES[form] for form in request.formats}, "approved_preview"
    # Older approvals bind formats through the original request bytes.
    request_path = build / "request.json"
    if request_path.is_file():
        raw = request_path.read_bytes()
        if digest(raw) == preview["input_hashes"]["request.json"]:
            request = Request.model_validate_json(raw)
            return {EXPORT_NAMES[form] for form in request.formats}, "retained_request"
    return None, "unavailable"


def verify_release(build: Path) -> dict:
    """Verify exported bytes independently of retained private replay material."""
    output = (build / "release").resolve()
    manifest = json.loads((output / "build-manifest.json").read_bytes())
    if not isinstance(manifest, dict):
        raise ValueError("release manifest must be an object")
    artifacts = manifest.get("artifact_hashes")
    if not isinstance(artifacts, dict) or not set(artifacts) <= set(EXPORT_NAMES.values()):
        raise ValueError("release manifest contains invalid artifact paths")
    preview = approved_preview(manifest)
    if preview.get("build_id") != build.name or preview.get("unresolved_intake_span_ids") or preview.get("unresolved_hard_gates"):
        raise ValueError("release manifest is for a different build or contains unresolved requirements")
    formats = set(artifacts)
    if formats.intersection({EXPORT_NAMES["pdf"], EXPORT_NAMES["docx"]}) and manifest.get("visual_review") is not True:
        raise ValueError("release has no recorded visual review")
    if EXPORT_NAMES["docx"] in formats and manifest.get("docx_pages_attested") not in {1, 2}:
        raise ValueError("release has no valid Word page-count attestation")
    expected_names, inventory_source = approved_artifact_names(build, preview)
    tracked_names = set(artifacts) if expected_names is None else expected_names
    approved_files = preview["preview_files"]

    actual_names = set()
    for folder in ("application", "audit"):
        directory = output / folder
        if directory.is_dir() and directory.resolve().is_relative_to(output):
            actual_names.update(f"{folder}/{entry.name}" for entry in directory.iterdir())
        elif directory.exists() or directory.is_symlink():
            actual_names.add(folder)
    unexpected = sorted((set(artifacts) | actual_names) - tracked_names)

    changed = []
    for name in sorted(tracked_names):
        path = output / name
        approved_digest = approved_files.get(path.name)
        if (
            name not in artifacts
            or not approved_digest
            or approved_digest != artifacts[name]
            or not path.is_file()
            or not path.resolve().is_relative_to(output)
            or digest(path.read_bytes()) != approved_digest
        ):
            changed.append(name)
    artifact_status = "failed" if changed or unexpected else "verified"
    if artifact_status == "verified" and expected_names is None:
        artifact_status = "unverified"
    preview_names = PREVIEW_FILES + [name for name in ("resume.pdf", "resume.docx") if name in approved_files]
    replay_paths = [*INPUT_FILES, "input-checksums.json",
                    *(f"job-review/{name}" for name in JOB_REVIEW_FILES),
                    *(f"preview/{name}" for name in preview_names), "preview/preview-manifest.json"]
    missing = [name for name in replay_paths if not (build / name).is_file()]
    result = {
        "artifact_integrity": artifact_status,
        "artifact_inventory_source": inventory_source,
        "changed_or_missing_artifacts": changed,
        "unexpected_artifacts": unexpected,
        "canonical_replay": "partial" if missing else "unverified",
        "missing_replay_material": missing,
        "current_evidence_sources": "unverified",
    }
    if missing:
        return result

    profile, coverage = reviewed(build)
    request = load(Request, build / "request.json")
    candidate, identity = load_candidate_and_identity(build / "candidate.json", build / "identity.json")
    retained_registry = manifest.get("evidence_registry") or {}
    credential_ids = tuple(manifest.get("selected_credential_ids", retained_registry.get("credential_ids", ())))
    included_evidence_ids = tuple(manifest.get("included_evidence_ids", ()))
    content, plan = compose(
        profile, coverage, candidate, identity, request.page_limit, credential_ids, included_evidence_ids,
        exact_selection="selected_credential_ids" in manifest,
        employment_order=manifest.get("employment_order", "start_date"),
    )
    draft = build / "preview"
    verify_render_receipt(draft, preview)
    observed = hash_files(draft, preview_names)
    final = load(FinalCoverage, draft / "final-coverage.json")
    section_order = tuple(manifest.get("section_order", DEFAULT_SECTION_ORDER))
    if (
        manifest["input_hashes"] == input_checksums(build)
        and manifest["job_review_hashes"] == job_review_hashes(build)
        and observed == approved_files
        and not any(item["status"] == "unresolved" for item in intake_audit(build, profile))
        and not check_eligibility(profile, candidate, coverage,
                                  load(EligibilityReview, draft / "eligibility-review.json"), retained_registry)
        and final == final_coverage(profile, coverage, plan["presented_requirement_ids"])
        and set(manifest.get("required_gap_acknowledgments", {})) == set(final.required_gaps + final.required_omissions)
        and digest(encoded(resume_content_payload(content))) == observed["resume-content.json"]
        and digest(encoded(plan)) == observed["resume-plan.json"]
        and digest(("\n".join(canonical_lines(content, section_order=section_order)) + "\n").encode()) == observed["resume.txt"]
    ):
        result["canonical_replay"] = "verified"
    if result["canonical_replay"] == "verified" and artifact_status == "verified":
        try:
            if EXPORT_NAMES["docx"] in artifacts and manifest["docx_pages_attested"] > request.page_limit:
                raise ValueError("Word page-count attestation exceeds the requested limit")
            verify_application_content(output, content, request.page_limit, artifacts, section_order=section_order,
                                       style=ResumeStyle.model_validate(manifest.get("style", {})))
        except (OSError, ValueError):
            result["artifact_integrity"] = "failed"
    if request.registry_file:
        try:
            live = verify_registry(Path(request.registry_file), candidate, identity)
        except (OSError, ValueError):
            result["current_evidence_sources"] = "unavailable_or_superseded"
        else:
            result["current_evidence_sources"] = "verified" if live == manifest.get("evidence_registry") else "superseded"
    if result["artifact_integrity"] == result["canonical_replay"] == result["current_evidence_sources"] == "verified":
        result["application_files"] = [
            str(output / name) for name in sorted(artifacts) if name.startswith("application/")
        ]
    return result
