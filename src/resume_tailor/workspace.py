"""Private workspace and human review actions for the browser interface."""

import json
import re
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints, model_validator

from .alignment import job_alignment
from .contracts import (
    Candidate, Contract, Credential, EligibilityDisposition, EligibilityReview, Evidence, FinalCoverage,
    Id, Identity, IntakeReview, JobProfile, Kind, Line, Request, Requirement, Role, Source, WorkSample,
    public_work_url, subject_fields,
)
from .eligibility import CONDITIONAL, _credential_kind, require_credential_match
from .intake import analyze, findings
from .operator_review import ReviewRun, _materialize, _save, prepare_review, verified_status
from .pipeline import (
    assess, check_eligibility, create_build, digest, encoded, load, preview, release, write_json,
)
from .qualification import education_alternatives, federal_reasons
from .render import DEFAULT_SECTION_ORDER, PageLimitExceeded, validate_section_order
from .resume_style import DEFAULT_RESUME_STYLE, ResumeStyle, installed_fonts
from .review_draft import ReviewSelection

LocalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)]
FORMATS = ("pdf", "docx", "txt")
DEFAULT_EXPORT_MODE = "pdf_word"


class Posting(Contract):
    title: LocalText = ""
    employer: LocalText = ""
    text: Annotated[str, StringConstraints(max_length=250_000)] = ""

    def normalized(self) -> str:
        return self.text.replace("\r\n", "\n").replace("\r", "\n")


class Classification(Contract):
    kind: Literal["required", "preferred", "responsibility", "hard_gate", "context"]
    reason: LocalText = ""


class ManualRequirement(Contract):
    id: Id
    quote: Line
    kind: Kind


class RoleDetails(Contract):
    title: Line
    organization: Line
    start: Line
    end: Line | None


class CareerRole(RoleDetails):
    id: Id

    def record(self, locator: str) -> Role:
        return Role(id=self.id, official_title=self.title, organization=self.organization,
                    start_date=self.start, end_date=self.end, source_id="career", locator=locator)

    @model_validator(mode="after")
    def valid_dates(self):
        self.record("line 1")
        return self


class ProjectDetails(Contract):
    title: Line
    kind: Literal["project", "community"] = "project"
    url: Line | None = None

    @model_validator(mode="after")
    def valid_url(self):
        if self.url:
            public_work_url(self.url)
        return self


class CareerProject(ProjectDetails):
    id: Id

    def record(self, locator: str) -> WorkSample:
        return WorkSample(id=self.id, title=self.title, kind=self.kind, url=self.url,
                          source_id="career", locator=locator)


class EvidenceDetails(Contract):
    action: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=170)]
    tool: Annotated[str, StringConstraints(strip_whitespace=True, max_length=75)] = ""
    result: Annotated[str, StringConstraints(strip_whitespace=True, max_length=125)] = ""

    def claim(self) -> str:
        main = self.action.rstrip(".")
        if self.tool:
            main += " using " + self.tool.rstrip(".")
        if self.result:
            main += ", " + self.result.rstrip(".")
        return main + "."


class CareerFact(EvidenceDetails):
    id: Id
    role_id: Id


class CredentialDetails(Contract):
    kind: Literal["education", "licensure"]
    text: Line


class CareerCredential(CredentialDetails):
    id: Id


class ImportedRole(RoleDetails):
    evidence: tuple[EvidenceDetails, ...] = Field(default=(), max_length=400)


class ImportedProject(ProjectDetails):
    evidence: tuple[EvidenceDetails, ...] = Field(default=(), max_length=400)


class HistoryImport(Contract):
    schema_version: Literal[1]
    name: Line
    contacts: tuple[Line, ...] = Field(default=(), max_length=6)
    roles: tuple[ImportedRole, ...] = Field(default=(), max_length=100)
    credentials: tuple[CredentialDetails, ...] = Field(default=(), max_length=40)
    projects: tuple[ImportedProject, ...] = Field(default=(), max_length=60)
    portfolio: Line | None = None


class GateAnswer(Contract):
    outcome: Literal["met", "unmet", "unknown", "not_applicable"]
    basis: Literal["candidate_attestation", "approved_evidence", "approved_credential", "reviewer_assessment"]
    reference: LocalText = ""
    rationale: LocalText = ""
    alternative_id: Id | None = None


class Draft(Contract):
    posting: Posting = Posting()
    name: LocalText = ""
    contacts: tuple[Line, ...] = Field(default=(), max_length=6)
    roles: tuple[CareerRole, ...] = Field(default=(), max_length=100)
    projects: tuple[CareerProject, ...] = Field(default=(), max_length=60)
    portfolio: Line | None = None
    application_id: Id | None = None
    facts: tuple[CareerFact, ...] = Field(default=(), max_length=400)
    credentials: tuple[CareerCredential, ...] = Field(default=(), max_length=40)
    links: dict[Id, Id] = Field(default_factory=dict, max_length=120)
    classifications: dict[Id, Classification] = Field(default_factory=dict, max_length=120)
    manual_terms: tuple[ManualRequirement, ...] = Field(default=(), max_length=120)
    selected: tuple[Id, ...] = Field(default=(), max_length=100)
    selected_credentials: tuple[Id, ...] = Field(default=(), max_length=40)
    gates: dict[Id, GateAnswer] = Field(default_factory=dict, max_length=120)
    page_limit: Literal[1, 2] = 1
    export_mode: Literal["pdf", "pdf_word"] = DEFAULT_EXPORT_MODE
    section_order: tuple[str, ...] = DEFAULT_SECTION_ORDER
    style: ResumeStyle = DEFAULT_RESUME_STYLE

    @property
    def version(self) -> str:
        # Default layouts share the exact version of pre-layout workspaces.
        # Omit new, empty fields so old previews retain their original versions.
        omit = {key for key in ("projects", "portfolio", "application_id") if not getattr(self, key)}
        if self.section_order == DEFAULT_SECTION_ORDER:
            omit.add("section_order")
        if self.style == DEFAULT_RESUME_STYLE:
            omit.add("style")
        if self.export_mode == DEFAULT_EXPORT_MODE:
            omit.add("export_mode")
        return digest(encoded(self.model_dump(mode="json", exclude=omit)))

    @model_validator(mode="after")
    def valid_references(self):
        validate_section_order(self.section_order)
        subjects = (*self.roles, *self.projects)
        roles = {role.id for role in subjects}
        facts = {fact.id for fact in self.facts}
        credentials = {record.id for record in self.credentials}
        if (len(roles), len(facts), len(credentials)) != (len(subjects), len(self.facts), len(self.credentials)):
            raise ValueError("Timeline records must have distinct IDs.")
        if any(fact.role_id not in roles for fact in self.facts):
            raise ValueError("Every résumé bullet needs a role or project.")
        if self.portfolio:
            public_work_url(self.portfolio)
            if self.portfolio not in self.contacts and len(self.contacts) == 6:
                raise ValueError("Use up to six contact lines, including the portfolio link.")
        if set(self.selected) - facts or set(self.links.values()) - facts:
            raise ValueError("A selected or linked evidence bullet is missing.")
        if set(self.selected_credentials) - credentials:
            raise ValueError("A selected credential is missing.")
        if len(self.selected) != len(set(self.selected)) or len(self.selected_credentials) != len(set(self.selected_credentials)):
            raise ValueError("Select each evidence item only once.")
        return self


class ReviewConfirmation(Contract):
    version: Line
    reviewed_job: Literal[True]
    reviewed_evidence: Literal[True]
    reviewed_eligibility: bool = False


class ReleaseConfirmation(Contract):
    version: Line
    preview_sha256: Line
    approved_layout: Literal[True]
    acknowledged_gaps: bool = False
    word_pages: Literal[1, 2] | None = None


class WordFitUpdate(Contract):
    version: Line
    preview_sha256: Line
    pages: Literal[2, 3] | None


def download_name(posting: Posting, stage: str, format_: str, *, practice: bool) -> str:
    def slug(text: str) -> str:
        ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
        return re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-")[:36].rstrip("-")

    if practice:
        stem = "practice-resume"
    else:
        parts = [part for part in (slug(posting.employer), slug(posting.title)) if part]
        stem = "-".join((*parts, "Resume")) if parts else "Application-Resume"
    suffix = "-Preview" if stage == "preview" else ""
    return f"{stem}{suffix}.{format_}"


def merge_history(draft: Draft, incoming: HistoryImport) -> Draft:
    if draft.name and " ".join(draft.name.casefold().split()) != " ".join(incoming.name.casefold().split()):
        raise ValueError("This file has a different name. Open a separate workspace to import another person's history.")
    contacts = tuple(dict.fromkeys((*draft.contacts, *incoming.contacts)))
    if len(contacts) > 6:
        raise ValueError("The combined profile has more than six contact lines. Review them before importing.")

    roles = {(role.title, role.organization, role.start, role.end): role for role in draft.roles}
    facts = {(fact.role_id, fact.action, fact.tool, fact.result) for fact in draft.facts}
    credentials = {(item.kind, item.text) for item in draft.credentials}
    projects = {(entry.title, entry.kind, entry.url): entry for entry in draft.projects}
    added_facts, added_credentials = [], []

    def add_bullets(subject_id, entry):
        for entry_fact in entry.evidence:
            fact = CareerFact(id=uuid4().hex, role_id=subject_id, **entry_fact.model_dump())
            key_fact = (subject_id, fact.action, fact.tool, fact.result)
            if key_fact not in facts:
                facts.add(key_fact)
                added_facts.append(fact)

    for entry in incoming.roles:
        key = (entry.title, entry.organization, entry.start, entry.end)
        if key not in roles:
            roles[key] = CareerRole(id=uuid4().hex, **entry.model_dump(exclude={"evidence"}))
        add_bullets(roles[key].id, entry)
    for entry in incoming.projects:
        key = (entry.title, entry.kind, entry.url)
        if key not in projects:
            projects[key] = CareerProject(id=uuid4().hex, **entry.model_dump(exclude={"evidence"}))
        add_bullets(projects[key].id, entry)
    for entry in incoming.credentials:
        key = (entry.kind, entry.text)
        if key not in credentials:
            credentials.add(key)
            added_credentials.append(CareerCredential(id=uuid4().hex, **entry.model_dump()))
    if draft.portfolio and incoming.portfolio and draft.portfolio != incoming.portfolio:
        raise ValueError("This history has a different portfolio link. Review it in your contact details first.")
    return Draft.model_validate({
        **draft.model_dump(), "name": draft.name or incoming.name, "contacts": contacts,
        "roles": tuple(roles.values()), "projects": tuple(projects.values()),
        "portfolio": draft.portfolio or incoming.portfolio, "facts": (*draft.facts, *added_facts),
        "credentials": (*draft.credentials, *added_credentials),
    })


def job_profile(draft: Draft) -> tuple[JobProfile, dict, list[dict]]:
    raw = draft.posting.normalized()
    proposals, _ = analyze(raw)
    profile = JobProfile(
        snapshot_sha256=digest(raw.encode()), title=draft.posting.title or "Untitled role",
        employer=draft.posting.employer or "Unspecified employer", requirements=proposals,
    )
    source_rows = {row["id"]: row for row in findings(raw, profile)}
    by_span = {(item.start, item.end): item for item in proposals}
    exclusions = {}
    for key, choice in draft.classifications.items():
        row = source_rows.get(key)
        if not row:
            raise ValueError("A classification belongs to a different posting. Reopen the posting and review its spans.")
        span = row["start"], row["end"]
        if choice.kind == "context":
            if row["source_kind"] in {"hard_gate", "required"} or row.get("alternative_branches"):
                raise ValueError("Keep the required condition or eligibility gate in the job profile.")
            if not choice.reason:
                raise ValueError("Give a reason for treating a posting span as context.")
            exclusions[key] = choice.reason
            by_span.pop(span, None)
            continue
        kind: Kind = choice.kind
        if row["source_kind"] in {"hard_gate", "required"} and kind not in {"hard_gate", row["source_kind"]}:
            raise ValueError("Keep the required condition or eligibility gate in the job profile.")
        if (row["source_kind"] == "hard_gate" or row.get("alternative_branches")) and kind != "hard_gate":
            raise ValueError("Keep this eligibility gate in the job profile.")
        if row["source_kind"] is None and kind == "responsibility":
            exclusions[key] = "The operator classified this passage as a job duty."
        existing = by_span.get(span)
        by_span[span] = Requirement(id=existing.id if existing else key, kind=kind,
                                   quote=row["quote"], concept=row["quote"].rstrip(".") or row["quote"],
                                   start=span[0], end=span[1])
    for item in draft.manual_terms:
        start = raw.find(item.quote)
        if start < 0 or raw.find(item.quote, start + 1) >= 0:
            raise ValueError("Copy a unique, exact passage from the posting for each manually added term.")
        end = start + len(item.quote)
        if (start, end) in by_span:
            raise ValueError("That exact passage already appears in the keyword bank.")
        by_span[start, end] = Requirement(id=item.id, quote=item.quote, kind=item.kind, start=start, end=end,
                                        concept=item.quote.rstrip(".") or item.quote)
    profile = JobProfile.model_validate({
        **profile.model_dump(), "requirements": sorted(by_span.values(), key=lambda item: item.start),
    })
    return profile, exclusions, findings(raw, profile, exclusions)


def job_view(draft: Draft) -> dict:
    profile, _, source_rows = job_profile(draft)
    terms = []
    for term in profile.requirements:
        branches = education_alternatives(term.quote, term.start)
        row = {
            **term.model_dump(), "source_id": f"span-{term.start}-{term.end}",
            "credential_kind": _credential_kind(term.quote) if term.kind == "hard_gate" and not branches else None,
            "alternatives": [branch.payload() for branch in branches],
        }
        terms.append(row)
    return {
        "terms": terms,
        "alignment": job_alignment(draft, profile),
        "unresolved": [row for row in source_rows if row["status"] == "unresolved"],
        "federal": federal_reasons(draft.posting.normalized(), "private_sector_general"),
    }


def candidate_bundle(draft: Draft, profile: JobProfile) -> tuple[Candidate, Identity, str]:
    lines = []
    roles, evidence, credentials = [], [], []
    for role in (*draft.roles, *draft.projects):
        record = role.record(f"line {len(lines) + 1}")
        lines.append(" | ".join(subject_fields(record)))
        roles.append(record)

    direct_support = defaultdict(list)
    by_id = {item.id: item for item in profile.requirements}
    for requirement_id, evidence_id in draft.links.items():
        requirement = by_id.get(requirement_id)
        if not requirement:
            continue
        if requirement.kind != "hard_gate":
            direct_support[evidence_id].append(requirement.concept)
            continue
        answer = draft.gates.get(requirement_id)
        if answer and answer.basis == "approved_evidence" and answer.reference == evidence_id:
            branches = education_alternatives(requirement.quote, requirement.start)
            branch = next((part for part in branches if part.id == answer.alternative_id), None)
            direct_support[evidence_id].append(branch.proof_concept if branch else requirement.concept)

    for fact in draft.facts:
        claim = fact.claim()
        evidence.append(Evidence(
            id=fact.id, role_id=fact.role_id, claim=claim, direct_support=tuple(direct_support[fact.id]),
            source_id="career", locator=f"line {len(lines) + 1}", status="review", allowed_uses=("reference",),
        ))
        lines.append(claim)
    for item in draft.credentials:
        credentials.append(Credential(
            id=item.id, kind=item.kind, text=item.text, source_id="career", locator=f"line {len(lines) + 1}",
            status="review", allowed_uses=("reference",),
        ))
        lines.append(item.text)
    source = "\n".join(lines) + "\n"
    candidate = Candidate(schema_version="0.1", id="local-candidate", roles=tuple(roles), evidence=tuple(evidence),
                          credentials=tuple(credentials), sources=(Source(id="career", sha256=digest(source.encode())),))
    contacts = (*draft.contacts, draft.portfolio) if draft.portfolio and draft.portfolio not in draft.contacts else draft.contacts
    return candidate, Identity(candidate_id=candidate.id, name=draft.name, contacts=contacts), source


def eligibility_review(draft: Draft, profile: JobProfile, actor: str, confirmed: bool) -> EligibilityReview:
    gates = [row for row in profile.requirements if row.kind == "hard_gate"]
    if gates and not confirmed:
        raise ValueError("Confirm your eligibility answers before generating the final preview.")
    decisions = []
    now = datetime.now(UTC)
    for gate in gates:
        answer = draft.gates.get(gate.id)
        if not answer or answer.outcome not in {"met", "not_applicable"}:
            raise ValueError(f"Eligibility still needs to be resolved: {gate.quote}")
        if answer.basis == "approved_evidence" and draft.links.get(gate.id) != answer.reference:
            raise ValueError(f"Link the supporting experience to: {gate.quote}")
        if answer.basis == "approved_credential" and answer.reference not in {item.id for item in draft.credentials}:
            raise ValueError(f"Select a saved education or license record for: {gate.quote}")
        if not answer.rationale:
            raise ValueError(f"Add a short explanation for: {gate.quote}")
        decisions.append(EligibilityDisposition(
            requirement_id=gate.id, outcome=answer.outcome, reviewed_by=actor, reviewed_at=now,
            rationale=answer.rationale, basis=answer.basis, alternative_id=answer.alternative_id,
            basis_reference=answer.reference or ("Local candidate attestation" if answer.basis == "candidate_attestation"
                                                 else "Operator assessment of this posting"),
        ))
    return EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=tuple(decisions))


def validate_changed_gate_answers(current: Draft, updated: Draft, profile: JobProfile) -> None:
    for gate in profile.requirements:
        answer = updated.gates.get(gate.id)
        if (gate.kind != "hard_gate" or answer is None or answer == current.gates.get(gate.id)
                or answer.outcome not in {"met", "not_applicable"}):
            continue
        if not answer.rationale:
            raise ValueError(f"Add a short explanation for: {gate.quote}")
        if answer.outcome == "not_applicable":
            if answer.basis != "reviewer_assessment" or not CONDITIONAL.search(gate.quote):
                raise ValueError("Choose “not applicable” only when the posting states a condition you can review.")
            continue
        alternatives = education_alternatives(gate.quote, gate.start)
        branch = next((item for item in alternatives if item.id == answer.alternative_id), None)
        if (alternatives or answer.alternative_id) and (branch is None or branch.kind == "manual_compound"):
            raise ValueError("Choose a supported option from the posting or leave the question open for review.")
        if branch and branch.kind == "experience" and answer.basis != "approved_evidence":
            raise ValueError("Choose a career evidence bullet for this experience option.")
        quote = branch.quote if branch else gate.quote
        if (branch and branch.kind == "education" or _credential_kind(quote)) and answer.basis != "approved_credential":
            raise ValueError("Choose a saved education or license record for this requirement.")
        if answer.basis == "approved_credential":
            credential = next((item for item in updated.credentials if item.id == answer.reference), None)
            if credential is None:
                raise ValueError("Choose a saved education or license record for this requirement.")
            require_credential_match(gate, branch, credential.kind, credential.text)


class Workspace:
    def __init__(self, root: Path, *, practice: bool = False):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.practice = practice

    def draft(self) -> Draft:
        path = self.root / "draft.json"
        return load(Draft, path) if path.is_file() else Draft()

    def import_history(self, version: str, profile: HistoryImport) -> dict:
        draft = self.require_version(version)
        return self.save(version, merge_history(draft, profile))

    def history_backup(self) -> HistoryImport:
        draft = self.draft()
        if not draft.name:
            raise ValueError("Save your name in Career history before making a backup.")
        by_role = defaultdict(list)
        for item in draft.facts:
            by_role[item.role_id].append(EvidenceDetails(action=item.action, tool=item.tool, result=item.result))
        return HistoryImport(
            schema_version=1, name=draft.name, contacts=draft.contacts,
            roles=tuple(ImportedRole(title=role.title, organization=role.organization,
                                     start=role.start, end=role.end, evidence=tuple(by_role[role.id]))
                        for role in draft.roles),
            credentials=tuple(CredentialDetails(kind=item.kind, text=item.text) for item in draft.credentials),
            projects=tuple(ImportedProject(title=project.title, kind=project.kind, url=project.url,
                                           evidence=tuple(by_role[project.id])) for project in draft.projects),
            portfolio=draft.portfolio,
        )

    def start_application(self, version: str, keep_selection: bool = False) -> dict:
        current = self.require_version(version)
        if self.practice:
            from .practice import practice_draft
            _save(self.root / "draft.json", practice_draft())
            return self.state()
        draft = current.model_copy(update={
            "posting": Posting(), "application_id": uuid4().hex,
            "selected": current.selected if keep_selection else (),
            "selected_credentials": current.selected_credentials if keep_selection else (),
            "links": {}, "gates": {}, "classifications": {}, "manual_terms": (),
        })
        return self.save(version, draft)

    def save(self, version: str, updated: Draft) -> dict:
        current = self.require_version(version)
        if current.posting != updated.posting:
            # Posting-specific decisions only stay attached to the exact same posting.
            updated = updated.model_copy(update={"links": {}, "gates": {}, "classifications": {}, "manual_terms": ()})
        profile, _, _ = job_profile(updated)
        validate_changed_gate_answers(current, updated, profile)
        _save(self.root / "draft.json", updated)
        return self.state()

    def require_version(self, version: str) -> Draft:
        draft = self.draft()
        if version != draft.version:
            raise ValueError("This workspace changed. Reload the page before continuing.")
        return draft

    def active_run(self, draft: Draft) -> ReviewRun | None:
        record = self.root / "active.json"
        if not record.is_file():
            return None
        active = json.loads(record.read_bytes())
        if active["version"] != draft.version:
            return None
        return self.load_run(active["id"])

    def load_run(self, identifier: str) -> ReviewRun:
        if not valid_run_id(identifier):
            raise ValueError("The local review record has an invalid ID.")
        anchor = self.root / "runs" / identifier / "builds" / identifier
        if anchor.resolve() != anchor:
            raise ValueError("The local review folder moved outside its expected path.")
        run = ReviewRun(anchor)
        if not run.target.resolve().is_relative_to(anchor):
            raise ValueError("The local release folder moved outside its review.")
        return run

    def state(self) -> dict:
        draft = self.draft()
        return {
            "draft": draft.model_dump(mode="json"), "version": draft.version,
            "job": job_view(draft), "review": self.review_state(draft),
            "fact_text": {fact.id: fact.claim() for fact in draft.facts},
            "storage_folder": str(self.root),
            "practice": self.practice,
            "font_choices": installed_fonts(),
        }

    def attachment_name(self, stage: str, identifier: str, format_: str) -> str:
        profile = self.load_run(identifier).profile
        posting = Posting(title=profile.title, employer=profile.employer)
        return download_name(posting, stage, format_, practice=self.practice)

    def release_state(self, run: ReviewRun) -> dict:
        status = verified_status(run.target)
        result = {"id": run.build.name, "state": status["state"]}
        if status["state"] == "released":
            formats = load(Request, run.target / "request.json").formats
            posting = Posting(title=run.profile.title, employer=run.profile.employer)
            result.update(formats=formats, pdf_name=download_name(posting, "release", "pdf", practice=self.practice))
        return result

    def recent_releases(self) -> list[dict]:
        if self.practice:
            return []
        manifests = []
        for anchor in (self.root / "runs").glob("*/builds/*"):
            identifier = anchor.name
            if not valid_run_id(identifier) or anchor.parents[1].name != identifier:
                continue
            for manifest in anchor.glob("operator-review/runs/*/release/build-manifest.json"):
                try:
                    manifests.append((manifest.stat().st_mtime_ns, identifier, manifest))
                except OSError:
                    continue
        releases = []
        for _, identifier, manifest in sorted(manifests, reverse=True):
            try:
                run = self.load_run(identifier)
                if manifest != run.target / "release" / "build-manifest.json":
                    continue
                verified = self.release_state(run)
                if verified["state"] != "released":
                    continue
                approval = json.loads(manifest.read_bytes())["final_approval"]
                releases.append({**verified, "title": run.profile.title, "employer": run.profile.employer,
                                 "approved_at": approval["approved_at"]})
            except (KeyError, ValueError, OSError):
                continue
            if len(releases) == 10:
                break
        return releases

    def review_state(self, draft: Draft) -> dict | None:
        try:
            run = self.active_run(draft)
            if not run:
                return None
            if (run.target / "release").is_dir():
                return self.release_state(run)
            folder = run.target / "preview"
            if not folder.is_dir():
                fit = run.folder / "page-fit.json"
                if fit.is_file():
                    return {"state": "too_long", **json.loads(fit.read_bytes())}
                return None
            manifest = run.check_preview(run.stamp(run.eligible_candidate()))
            preview_sha = digest(encoded(manifest))
            final = load(FinalCoverage, folder / "final-coverage.json")
            labels = {item.id: item.quote for item in run.profile.requirements}
            result = {
                "id": run.build.name, "state": "preview",
                "preview_sha256": preview_sha,
                "formats": run.request.formats,
                "required_gaps": [labels[key] for key in sorted(set(final.required_gaps + final.required_omissions))],
                "preferred_gaps": [labels[key] for key in final.preferred_omissions],
                "pdf_pages": json.loads((folder / "validation-report.json").read_bytes())["pdf_pages"],
            }
            word_fit = run.folder / "word-fit.json"
            if "docx" in run.request.formats and word_fit.is_file():
                observation = json.loads(word_fit.read_bytes())
                pages = observation["pages"]
                if observation["preview_sha256"] == preview_sha and pages in {2, 3} and pages > draft.page_limit:
                    result.update(state="word_too_long", word_pages=pages, page_limit=draft.page_limit)
            return result
        except (KeyError, ValueError, OSError):
            return {"state": "unavailable"}

    def prepare(self, draft: Draft, review: ReviewConfirmation) -> ReviewRun:
        if not draft.posting.title or not draft.posting.employer or len(draft.posting.normalized().strip()) < 100:
            raise ValueError("Add the role, employer, and full job posting before preparing a preview.")
        profile, exclusions, spans = job_profile(draft)
        if federal_reasons(draft.posting.normalized(), "private_sector_general"):
            raise ValueError("This federal posting needs manual review.")
        if not profile.requirements or any(row["status"] == "unresolved" for row in spans):
            raise ValueError("Review the posting and resolve the open passages in the keyword bank.")
        if not draft.name or not draft.selected:
            raise ValueError("Add your name and select at least one experience bullet.")
        candidate, identity, source = candidate_bundle(draft, profile)
        eligibility = eligibility_review(draft, profile, identity.name, review.reviewed_eligibility)
        identifier = uuid4().hex
        base = self.root / "runs" / identifier
        base.mkdir(parents=True)
        (base / "career.txt").write_bytes(source.encode())
        (base / "posting.txt").write_bytes(draft.posting.normalized().encode())
        for name, value in {
            "candidate.json": candidate, "identity.json": identity, "profile.json": profile,
            "selection.json": ReviewSelection(
                evidence_ids=draft.selected, credential_ids=draft.selected_credentials, sources={"career": "career.txt"},
            ),
            "eligibility.json": eligibility,
            "intake.json": IntakeReview(job_profile_sha256=digest(encoded(profile)), exclusions=exclusions),
        }.items():
            write_json(base / name, value)
        anchor = create_build(
            base / "builds", base / "candidate.json", base / "identity.json", base / "posting.txt",
            profile.title, profile.employer,
            Request(formats=("pdf",) if draft.export_mode == "pdf" else FORMATS, page_limit=draft.page_limit),
            build_id=identifier,
        )
        prepare_review(anchor, profile_path=base / "profile.json", selection_path=base / "selection.json",
                       eligibility_path=base / "eligibility.json", intake_path=base / "intake.json")
        _save(self.root / "active.json", {"id": identifier, "version": draft.version})
        return ReviewRun(anchor)

    def make_preview(self, review: ReviewConfirmation) -> dict:
        draft = self.require_version(review.version)
        run = self.active_run(draft) or self.prepare(draft, review)
        actor = run.identity.name
        # These are two distinct attestations from the operator's review form.
        if not run.job_is_recorded():
            run.save("job", actor)
        if not run.record("evidence"):
            run.save("evidence", actor)
        candidate = run.eligible_candidate()
        stamp = run.establish_registry(candidate)
        _materialize(run, candidate)
        gate_review = eligibility_review(draft, run.profile, actor, review.reviewed_eligibility)
        unresolved = check_eligibility(run.profile, candidate, assess(run.profile, candidate), gate_review, stamp)
        if unresolved:
            raise ValueError("One or more eligibility gates need valid proof.")
        if not run.check_preview(stamp):
            proof = run.folder / "eligibility-for-preview.json"
            _save(proof, gate_review)
            run.save("eligibility", actor, version=run.eligibility_scope(candidate, stamp),
                     review=gate_review.model_dump(mode="json"))
            section_order = draft.section_order
            if draft.projects and "projects" not in section_order:
                section_order = (*section_order, "projects")
            try:
                preview(run.target, [], None, proof, included_evidence_ids=run.selection.evidence_ids,
                        selected_credential_ids=run.selection.credential_ids, section_order=section_order,
                        style=draft.style)
            except PageLimitExceeded as error:
                _save(run.folder / "page-fit.json", {"pdf_pages": error.pages, "page_limit": error.limit})
        return self.state()

    def publish(self, decision: ReleaseConfirmation) -> dict:
        draft = self.require_version(decision.version)
        run = self.active_run(draft)
        state = self.review_state(draft)
        if not run or not state:
            raise ValueError("Generate and review the exact preview before exporting.")
        if state["state"] == "word_too_long":
            raise ValueError("The Word preview is over the page limit. Shorten the résumé or check Word again.")
        if state["state"] == "released":
            manifest = (run.target / "release" / "build-manifest.json").read_bytes()
            if json.loads(manifest)["approved_preview_sha256"] == decision.preview_sha256:
                return self.state()
        if state["state"] != "preview" or decision.preview_sha256 != state.get("preview_sha256"):
            raise ValueError("The preview changed. Review the current files before exporting.")
        if "docx" in run.request.formats and decision.word_pages is None:
            raise ValueError("Check the Word preview and report its page count before exporting.")
        if "docx" not in run.request.formats and decision.word_pages is not None:
            raise ValueError("This preview is PDF only. Approve it without a Word page count.")
        final = load(FinalCoverage, run.target / "preview" / "final-coverage.json")
        gaps = sorted(set(final.required_gaps + final.required_omissions))
        if gaps and not decision.acknowledged_gaps:
            raise ValueError("Acknowledge the listed required gaps before exporting.")
        release(run.target, run.identity.name, decision.preview_sha256, True, decision.word_pages, gaps)
        return self.state()

    def update_word_fit(self, update: WordFitUpdate) -> dict:
        draft = self.require_version(update.version)
        run = self.active_run(draft)
        state = self.review_state(draft)
        if (not run or not state or state["state"] not in {"preview", "word_too_long"}
                or state["preview_sha256"] != update.preview_sha256):
            raise ValueError("The preview changed. Open the current Word preview and check again.")
        if "docx" not in run.request.formats:
            raise ValueError("This preview is PDF only.")
        if update.pages is not None and update.pages <= draft.page_limit:
            raise ValueError("The reported Word page count is within this résumé's limit.")
        _save(run.folder / "word-fit.json", {"preview_sha256": update.preview_sha256, "pages": update.pages})
        return self.state()

    def file(self, stage: str, identifier: str, format_: str) -> bytes:
        if stage not in {"preview", "release"} or format_ not in FORMATS or not valid_run_id(identifier):
            raise FileNotFoundError
        if stage == "preview":
            draft = self.draft()
            run = self.active_run(draft)
            state = self.review_state(draft)
            if not run or run.build.name != identifier or not state or state["state"] not in {"preview", "word_too_long"}:
                raise FileNotFoundError
        else:
            run = self.load_run(identifier)
            state = self.release_state(run)
            if state["state"] != "released":
                raise FileNotFoundError
        if format_ not in state["formats"]:
            raise FileNotFoundError
        directory = run.target / "preview" if stage == "preview" else run.target / "release" / "application"
        path = (directory / f"resume.{format_}").resolve(strict=True)
        if not path.is_relative_to(self.root):
            raise FileNotFoundError
        return path.read_bytes()


def valid_run_id(value) -> bool:
    return isinstance(value, str) and len(value) == 32 and all(char in "0123456789abcdef" for char in value)
