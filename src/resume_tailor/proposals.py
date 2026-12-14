"""Inspect local assistant suggestions and copy only the rows the user selects."""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field

from .contracts import Contract, Id, Kind, Line
from .pipeline import digest, encoded
from .workspace import CareerFact, Draft, EvidenceDetails, ManualRequirement, job_profile


class BulletProposal(Contract):
    type: Literal["bullet"]
    subject_title: Line
    organization: Line | None = None
    bullet: EvidenceDetails
    source_label: Line
    source_quote: Line


class TermProposal(Contract):
    type: Literal["requirement"]
    quote: Line
    kind: Kind


class MatchProposal(Contract):
    type: Literal["match"]
    quote: Line
    saved_bullet: Line


Suggestion = Annotated[BulletProposal | TermProposal | MatchProposal, Field(discriminator="type")]


class Proposal(Contract):
    schema_version: Literal[1]
    suggestions: tuple[Suggestion, ...] = Field(min_length=1, max_length=80)


def proposal_version(draft: Draft, proposal: Proposal) -> str:
    return digest(encoded({"draft": draft.version, "proposal": proposal.model_dump(mode="json")}))


def has_unique_quote(posting: str, quote: str) -> bool:
    start = posting.find(quote)
    return start >= 0 and posting.find(quote, start + 1) == -1


def apply_row(draft: Draft, item: Suggestion) -> Draft:
    if isinstance(item, BulletProposal):
        subjects = [role for role in (*draft.roles, *draft.projects)
                    if role.title == item.subject_title and getattr(role, "organization", None) == item.organization]
        if len(subjects) != 1:
            raise ValueError("Use the exact title and organization of one saved role, or one project title without an organization.")
        subject_id = subjects[0].id
        if any(fact.role_id == subject_id and fact.claim() == item.bullet.claim() for fact in draft.facts):
            raise ValueError("This bullet is already saved for that role or project.")
        fact = CareerFact(id=uuid4().hex, role_id=subject_id, **item.bullet.model_dump())
        return draft.model_copy(update={"facts": (*draft.facts, fact)})

    if not has_unique_quote(draft.posting.normalized(), item.quote):
        raise ValueError("Use an exact quote that appears once in the current job posting.")
    profile, _, _ = job_profile(draft)
    existing = [term for term in profile.requirements if term.quote == item.quote]
    if isinstance(item, TermProposal):
        if existing:
            raise ValueError("This quote is already in the keyword bank. Review its type there.")
        term = ManualRequirement(id=uuid4().hex, quote=item.quote, kind=item.kind)
        updated = draft.model_copy(update={"manual_terms": (*draft.manual_terms, term)})
        job_profile(updated)
        return updated

    if len(existing) != 1:
        raise ValueError("Review and add this requirement to the keyword bank before linking a bullet.")
    term = existing[0]
    if term.kind == "hard_gate":
        raise ValueError("Answer this must-meet question yourself in Review & export.")
    if term.id in draft.links:
        raise ValueError("This requirement already has a link. Review it in the keyword bank.")
    facts = [fact for fact in draft.facts if fact.claim() == item.saved_bullet]
    if len(facts) != 1:
        raise ValueError("Copy one exact, unique résumé bullet already saved in Career history.")
    fact_id = facts[0].id
    return draft.model_copy(update={
        "links": {**draft.links, term.id: fact_id},
        "selected": tuple(dict.fromkeys((*draft.selected, fact_id))),
    })


def describe_proposal(draft: Draft, proposal: Proposal) -> dict:
    rows = []
    posting = draft.posting.normalized()
    for item in proposal.suggestions:
        if isinstance(item, BulletProposal):
            target = " · ".join(filter(None, (item.subject_title, item.organization)))
            title, details = f"Add a bullet to {target}", item.bullet.claim()
            source_label, source_quote = item.source_label, item.source_quote
            quote_origin = "assistant"
        else:
            if isinstance(item, TermProposal):
                titles = {"required": "Required", "preferred": "Nice to have", "responsibility": "Job duty",
                          "hard_gate": "Must meet to apply"}
                title, details = f"Add to the keyword bank as “{titles[item.kind]}”", item.quote
            else:
                title, details = "Link and include this saved bullet", item.saved_bullet
            source_label, source_quote = "Current job posting", item.quote
            quote_origin = "posting" if has_unique_quote(posting, item.quote) else "unconfirmed_posting"
        error = ""
        try:
            Draft.model_validate(apply_row(draft, item).model_dump())
        except ValueError as exc:
            error = str(exc).splitlines()[0]
        rows.append({"title": title, "details": details, "source_label": source_label,
                     "source_quote": source_quote, "quote_origin": quote_origin,
                     "adds_gate": isinstance(item, TermProposal) and item.kind == "hard_gate" and not error,
                     "error": error})
    return {"version": proposal_version(draft, proposal), "rows": rows}


def accept_proposal(draft: Draft, proposal: Proposal, version: str, rows: tuple[int, ...]) -> Draft:
    if proposal_version(draft, proposal) != version:
        raise ValueError("The suggestions or workspace changed. Review the file again.")
    if not rows or len(set(rows)) != len(rows) or any(row not in range(len(proposal.suggestions)) for row in rows):
        raise ValueError("Choose the suggestions you want to add.")
    updated = draft
    for row in sorted(rows):
        try:
            updated = apply_row(updated, proposal.suggestions[row])
        except ValueError as exc:
            raise ValueError(f"Suggestion {row + 1}: {exc}") from exc
    return Draft.model_validate(updated.model_dump())
