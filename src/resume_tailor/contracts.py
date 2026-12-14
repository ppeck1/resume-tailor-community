"""Data exchanged between pipeline stages."""

from calendar import monthrange
from datetime import date
from ipaddress import ip_address
import json
import re
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400, pattern=r"^[^\x00-\x1f\x7f]+$")]
Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
Kind = Literal["required", "preferred", "responsibility", "hard_gate"]
ExportFormat = Literal["txt", "json", "pdf", "docx"]


def date_bounds(value: str) -> tuple[date, date]:
    components = [int(component) for component in value.split("-")]
    year = components[0]
    if len(components) == 1:
        return date(year, 1, 1), date(year, 12, 31)
    month = components[1]
    if len(components) == 2:
        return date(year, month, 1), date(year, month, monthrange(year, month)[1])
    exact = date(*components)
    return exact, exact


def validate_career_date(value: str) -> str:
    date_bounds(value)
    return value


CareerDate = Annotated[str, StringConstraints(pattern=r"^\d{4}(?:-\d{2}(?:-\d{2})?)?$"),
                       AfterValidator(validate_career_date)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def canonical_json_bytes(value) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def unique(values, label: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate {label}")


class Source(Contract):
    id: Id
    sha256: Digest


class Identity(Contract):
    candidate_id: Id
    name: Line
    contacts: tuple[Line, ...] = Field(default=(), max_length=6)


class Role(Contract):
    id: Id
    organization: Line
    official_title: Line
    start_date: CareerDate
    end_date: CareerDate | None = None
    source_id: Id
    locator: Line

    @model_validator(mode="after")
    def date_order(self) -> Self:
        if self.end_date and date_bounds(self.end_date)[1] < date_bounds(self.start_date)[0]:
            raise ValueError("end_date is earlier than start_date")
        return self


def public_work_url(value: str) -> str:
    try:
        url = urlsplit(value)
        hostname = (url.hostname or "").rstrip(".").lower()
        valid = (url.scheme == "https" and "." in hostname and not url.username and not url.password
                 and not hostname.endswith((".localhost", ".local", ".internal"))
                 and url.port in (None, 443)
                 and not any(c.isspace() or c == chr(92) for c in value))
        try:
            valid = valid and ip_address(hostname).is_global
        except ValueError:
            pass
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("work sample links require an uncredentialed HTTPS URL")
    return value


class WorkSample(Contract):
    """An independent project or unpaid community contribution, not a staff job."""

    id: Id
    kind: Literal["project", "community"]
    title: Line
    source_id: Id
    locator: Line
    url: Annotated[Line, AfterValidator(public_work_url)] | None = None


EvidenceSubject = Role | WorkSample


def subject_fields(subject: EvidenceSubject) -> tuple[str, ...]:
    """All displayed subject facts, including links, must be source-bound."""
    if isinstance(subject, WorkSample):
        return (subject.title,) + ((subject.url,) if subject.url else ())
    return (subject.organization, subject.official_title, subject.start_date, subject.end_date or "Present")


def subject_matches_excerpt(subject: EvidenceSubject, source_text: str) -> bool:
    if isinstance(subject, WorkSample):
        if subject.title not in source_text:
            return False
        if subject.url:
            # Match full URL tokens. A prefix of a different path, domain or
            # tracking URL is not sufficient proof for an employer-facing link.
            tokens = re.findall(r"https://[^\s<>\"']+", source_text)
            return any(subject.url in {token, token.rstrip(").,]}")} for token in tokens)
        return True
    return all(" ".join(field.split()) in source_text for field in subject_fields(subject))


class Evidence(Contract):
    id: Id
    role_id: Id
    claim: Line
    direct_support: tuple[Line, ...]
    source_id: Id
    locator: Line
    status: Literal["approved", "review", "revoked"]
    allowed_uses: tuple[Literal["resume", "reference"], ...]


class Credential(Contract):
    id: Id
    kind: Literal["licensure", "education"]
    text: Line
    source_id: Id
    locator: Line
    status: Literal["approved", "review", "revoked"]
    allowed_uses: tuple[Literal["resume", "reference"], ...]


class Candidate(Contract):
    schema_version: Literal["0.1"]
    id: Id
    sources: tuple[Source, ...] = Field(min_length=1)
    roles: tuple[EvidenceSubject, ...] = Field(min_length=1)
    evidence: tuple[Evidence, ...] = Field(min_length=1)
    credentials: tuple[Credential, ...] = ()

    @model_validator(mode="after")
    def references(self) -> Self:
        source_ids = [source.id for source in self.sources]
        role_ids = [role.id for role in self.roles]
        unique(source_ids, "source ID")
        unique(role_ids, "role ID")
        unique([claim.id for claim in self.evidence], "evidence ID")
        unique([credential.id for credential in self.credentials], "credential ID")
        for item in (*self.roles, *self.evidence, *self.credentials):
            if item.source_id not in source_ids:
                raise ValueError(f"record {item.id} refers to missing source ID {item.source_id}")
        for claim in self.evidence:
            if claim.role_id not in role_ids:
                raise ValueError(f"evidence {claim.id} refers to missing role ID {claim.role_id}")
        return self


class Snapshot(Contract):
    source_type: Literal["pasted_text"] = "pasted_text"
    raw_sha256: Digest
    text: Annotated[str, StringConstraints(min_length=100, max_length=250_000)]
    text_sha256: Digest


class Requirement(Contract):
    id: Id
    kind: Kind
    quote: Line
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    concept: Line


class JobProfile(Contract):
    snapshot_sha256: Digest
    title: Line
    employer: Line
    requirements: tuple[Requirement, ...] = Field(max_length=120)

    @model_validator(mode="after")
    def identifiers(self) -> Self:
        unique([requirement.id for requirement in self.requirements], "requirement ID")
        return self


class IntakeReview(Contract):
    job_profile_sha256: Digest
    exclusions: dict[Id, Line] = Field(default_factory=dict, max_length=120)


class Match(Contract):
    requirement_id: Id
    status: Literal["direct", "unsupported", "manual_review_required"]
    evidence_ids: tuple[Id, ...]
    explanation: Line


class Coverage(Contract):
    rows: tuple[Match, ...]
    required_gaps: tuple[Id, ...]
    hard_gates_to_review: tuple[Id, ...]


class EligibilityDisposition(Contract):
    requirement_id: Id
    outcome: Literal["met", "unmet", "unknown", "not_applicable"]
    reviewed_by: Line
    reviewed_at: AwareDatetime
    rationale: Line
    basis: Literal["approved_evidence", "approved_credential", "candidate_attestation", "reviewer_assessment"]
    basis_reference: Line
    alternative_id: Id | None = None

    @model_validator(mode="after")
    def supported_outcome(self) -> Self:
        if self.outcome == "met" and self.basis == "reviewer_assessment":
            raise ValueError("met requires approved evidence, an approved credential, or a recorded candidate attestation")
        return self


class EligibilityReview(Contract):
    job_profile_sha256: Digest
    dispositions: tuple[EligibilityDisposition, ...] = ()

    @model_validator(mode="after")
    def unique_reviews(self) -> Self:
        unique([item.requirement_id for item in self.dispositions], "eligibility disposition")
        return self


class FinalCoverage(Contract):
    required_gaps: tuple[Id, ...]
    required_omissions: tuple[Id, ...]
    preferred_omissions: tuple[Id, ...]
    presented_requirements: tuple[Id, ...]


class Claim(Contract):
    evidence_id: Id
    source_id: Id
    locator: Line
    requirement_ids: tuple[Id, ...]
    text: Line


class Experience(Contract):
    role: EvidenceSubject
    claims: tuple[Claim, ...] = Field(min_length=1)


class ResumeContent(Contract):
    candidate_id: Id
    display_name: Line
    contacts: tuple[Line, ...]
    experience: tuple[Experience, ...] = Field(min_length=1)
    credentials: tuple[Credential, ...] = ()


class Approval(Contract):
    actor: Line
    approved_at: Annotated[str, StringConstraints(min_length=1)]
    approved_sha256: Digest


class RevisionParent(Contract):
    build_id: Id
    input_manifest_sha256: Digest


class Request(Contract):
    profile: Literal["private_sector_general", "federal_manual"] = "private_sector_general"
    formats: tuple[ExportFormat, ...] = Field(min_length=1)
    page_limit: int = Field(default=1, ge=1, le=2)
    registry_file: Line | None = None
    parent: RevisionParent | None = None

    @model_validator(mode="after")
    def formats_unique(self) -> Self:
        unique(list(self.formats), "format")
        return self


SCHEMAS = {
    "build-request": Request,
    "candidate-identity": Identity,
    "candidate-evidence": Candidate,
    "job-snapshot": Snapshot,
    "job-profile": JobProfile,
    "intake-review": IntakeReview,
    "coverage-report": Coverage,
    "final-coverage": FinalCoverage,
    "eligibility-review": EligibilityReview,
    "resume-content": ResumeContent,
    "approval-record": Approval,
}
