"""Conservative intake proposals and review coverage for a retained posting."""
from dataclasses import dataclass
import re

from .contracts import JobProfile, Requirement
from .qualification import education_alternatives

HEADINGS = {
    "requirements": "required", "required qualifications": "required", "minimum qualifications": "required",
    "minimum qualifications and requirements": "required", "required qualifications and experience": "required",
    "minimum requirements": "required", "basic qualifications": "required", "must-haves": "required",
    "minimum education and experience": "required", "hard gates": "hard_gate",
    "preferred qualifications": "preferred", "preferred qualifications and experience": "preferred",
    "preferred skills, capabilities and experiences": "preferred", "nice to have": "preferred",
    "not required, but nice to have": "preferred", "a plus if you have": "preferred", "responsibilities": "responsibility",
    "primary responsibilities": "responsibility", "key responsibilities": "responsibility",
    "primary duties may include but are not limited to": "responsibility",
    "what you'll do": "responsibility", "what you’ll do": "responsibility",
    "essential functions of work": "responsibility", "essential functions": "responsibility",
    "essential duties": "responsibility",
}
MIXED = {
    "qualifications", "qualifications & experience", "qualifications and experience", "experience you bring",
    "experience and skills", "ai, technical, and collaborative skills", "what you'll bring", "what you’ll bring",
    "what you bring", "what you need", "you should have", "who you are", "you should get in touch if you",
    "conditions of employment", "skills & competencies", "education substitution", "about you",
    "what we look for", "what we’re looking for", "what we're looking for",
    "experience", "knowledge, skills and abilities", "knowledge, skills, and abilities",
    "knowledge skills and abilities", "knowledge, skills & abilities", "qualifications and skills",
}
TEAM_QUALIFICATIONS = {"what you'll bring to the team", "what you’ll bring to the team"}
TEAM_MINIMUM = re.compile(r"^(?:at least\s+|minimum (?:of )?)?\d+(?:\+)?\s+(?:years?|months?)\s+of\b.*\bexperience\b", re.I)
TEAM_LICENSE = re.compile(r"\b(?:active|current|unrestricted)\b.*\b(?:registered nurse|rn)\b.*\blicen[cs]e\b", re.I)
WORK_LOCATION_HEADING = re.compile(r"^where you(?:['’]ll| will) work(?:\b|:)", re.I)
ENDINGS = {
    "about us", "about the role", "about the company", "benefits", "perks", "compensation", "salary", "how to apply",
    "job purpose", "the opportunity", "additional information", "who we are", "how we work", "required documents",
    "how you will be evaluated", "about this opportunity", "equal opportunity", "our benefits", "perks & benefits",
}
# Do not let the preceding section's priority flow into duties or performance goals.
POST_HIRE_SECTIONS = {"success in this role", "what success looks like", "first 90 days", "first 30, 60, and 90 days"}
ASPIRATIONAL_SECTIONS = {"ideal attributes", "ideal candidate attributes"}
NON_QUAL_SECTIONS = {"duties", "specific responsibilities include", "location and travel", "benefits and compensation",
                     "compensation and benefits", "notice", "equal opportunity employer"}
DUTY_CONTAINER = re.compile(r"^(?:specific |key |primary )?(?:responsibilities|duties)(?: include)?\s*:?[.!]?$", re.I)
DUTY_PROSE = re.compile(
    r"^(?:manage|serve|develop|coordinate|assist|identify|research|recommend|respond|maintain|"
    r"perform|ensure|teach|train|document|build|design|review|organize|prepare|support|partner|"
    r"lead|oversee|track|create|monitor|evaluate|implement|contribute|collaborate)\b", re.I
)
DISCRETIONARY = re.compile(
    r"^(?:an?\s+|any\s+)?(?:equivalent|comparable)\s+combination\b.*\b(?:educat\w+|train\w+|experien\w+)\b"
    r".*\b(?:may be considered|may substitute|may be accepted|will be considered)\b", re.I
)
MIXED_TENURE = re.compile(
    r"^(?P<minimum>(?:at least\s+)?\d+(?:[–-]\d+|\+)?\s+years? of professional experience)"
    r"\s*,\s*(?P<preference>preferably\s+.+)$", re.I
)
QUALIFICATION_HEADING = re.compile(r"^(?:[\w ,&/'’-]+ )?(?:qualifications?|eligibility|prerequisites?|requirements?)"
                                   r"(?: (?:and|&) [\w ,&/'’-]+)?(?: for (?:this|the) (?:role|position|opening))?$")
PRIORITY = re.compile(r"(?:\bprefer(?:red|able)\b|\boptional\b|\bnice to have\s*:|\b(?:is |a )?plus[.)]?\s*$|\bis a plus[;,.])", re.I)
MANDATORY = re.compile(r"^\(?required\)?$|\b(?:is required|are required|must hold|must have)\b|\(required\)\s*[.]?\s*$|(?<!not )\brequired[.)]?\s*$", re.I)
EXTERNAL_GATE = re.compile(
    r"\blicen[cs](?:e|es|ure)\b|\bmust (?:be|hold|have|possess|reside|live|work|pass)\b|"
    r"\bwill not be considered\b|\bno (?:visa )?sponsorship\b|\bconditions? of employment\b|"
    r"\b(?:this role requires|skills are required|requires flexibility to travel|required in-person training)\b|"
    r"^\s*(?:schedule|travel|work authorization)\s*:", re.I,
)
BULLET = re.compile(r"[^\S\r\n]*(?:[-*•▪‣]|\d+[.)])[^\S\r\n]+(?P<quote>.*?\S)[^\S\r\n]*$")
NESTED = re.compile(r"^(?:gs[- ]\d+|[a-z][.)])\s*:?\s*$", re.I)
NUMBERED_GROUP_LABELS = {
    "project management", "clinical and pharmacy integration and workflow design",
    "stakeholder engagement and relationship building", "operations support and systems integration",
    "internal projects and innovation", "training and development", "compliance and quality assurance",
    "additional responsibilities", "communication and interpersonal skills", "analytical and problem-solving skills",
    "adaptability and learning agility", "leadership and initiative", "industry knowledge",
}
APPLICANT_CONDITION = re.compile(r"\b(?:applicants?|candidates?)\s+must\b|^must (?:hold|reside|live|be|work)\b"
                                 r"|\bno (?:visa )?sponsorship\b", re.I)
POST_HIRE = re.compile(r"\b(?:after hire|post.hire|within .{0,35}(?:hire|start|employment))\b", re.I)


@dataclass(frozen=True)
class Clause:
    start: int
    end: int
    quote: str
    kind: str | None
    issue: str | None
    group: str
    group_start: int

    @property
    def id(self) -> str:
        return f"span-{self.start}-{self.end}"


def analyze(text: str) -> tuple[tuple[Requirement, ...], tuple[Clause, ...]]:
    proposals, clauses = [], []
    offset = 0
    section = None
    duty_subheading = False
    fallback = "Posting conditions outside qualification sections"
    group, group_start = fallback, 0
    parent_group = None
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        stripped = body.strip()
        label = " ".join(stripped.strip("#*_ :").casefold().split())
        match = BULLET.fullmatch(body)
        start = offset + (match.start("quote") if match else len(body) - len(body.lstrip()))
        quote = match["quote"] if match else stripped
        offset += len(line)
        if not stripped:
            continue
        if inline_group := re.match(r"^[a-c][.)]\s+(Specialized Experience|Education Substitution|Combination)\s*:",
                                    stripped, re.I):
            parent_group = inline_group[1]
            group, group_start = parent_group, start
        if match and re.match(r"^\d+[.)]\s", stripped) and quote.casefold() in NUMBERED_GROUP_LABELS:
            group, group_start = quote, start
            continue
        if not match:
            if re.match(r"^(?:for candidates working .*?salary|the annual salary|compensation is based|we offer .*benefits)", label):
                section = None
                duty_subheading = False
                continue
            if label in HEADINGS or DUTY_CONTAINER.fullmatch(label):
                section = HEADINGS.get(label, "responsibility")
                duty_subheading = section == "responsibility"
                group, group_start = stripped.strip('#*_ :'), start
                continue
            if label in POST_HIRE_SECTIONS or label in ASPIRATIONAL_SECTIONS:
                section = "post_hire" if label in POST_HIRE_SECTIONS else "aspirational"
                duty_subheading = False
                group, group_start = stripped.strip('#*_ :'), start
                continue
            if label in ENDINGS or label in NON_QUAL_SECTIONS:
                section = None
                duty_subheading = False
                group, group_start = fallback, start
                parent_group = None
                continue
            if WORK_LOCATION_HEADING.match(label):
                section = "work_conditions"
                duty_subheading = False
                group, group_start = "Work location and schedule", start
                heading, separator, description = stripped.partition(":")
                if separator and description.strip():
                    value = description.strip()
                    a = start + len(heading) + 1 + len(description) - len(description.lstrip())
                    is_condition = bool(EXTERNAL_GATE.search(value) or APPLICANT_CONDITION.search(value))
                    kind = None if is_condition else "work_context"
                    issue = "condition_outside_qualification_section" if is_condition else None
                    clauses.append(Clause(a, a + len(value), value, kind, issue, group, group_start))
                continue
            if label in TEAM_QUALIFICATIONS:
                section = "team_qualifications"
                duty_subheading = False
                group, group_start = stripped.strip("#*_ :"), start
                continue
            if label in MIXED or (len(label) <= 80 and QUALIFICATION_HEADING.fullmatch(label)
                                  and not EXTERNAL_GATE.search(stripped)):
                section = "mixed"
                duty_subheading = False
                group, group_start = stripped.strip("#*_ :"), start
                continue
            if NESTED.fullmatch(stripped):
                grade = stripped.strip(" :")
                group, group_start = (f"{parent_group} / {grade}" if parent_group else grade), start
                continue
            if stripped.startswith("#"):
                # Markdown heading labels cannot inherit "preferred" into new content.
                # Inside named duties, nested headings group duties rather than end them.
                if duty_subheading and section == "responsibility":
                    group, group_start = stripped.strip("#*_ :"), start
                elif section in {"required", "preferred", "hard_gate", "mixed"} or QUALIFICATION_HEADING.search(label):
                    section = "mixed"
                    group, group_start = stripped.strip("#*_ :"), start
                continue

        if re.match(r"^(?:california residents employed|by providing your mobile number|"
                    r"we provide equal employment|equal employment opportunity employer)\b", label):
            section = None
            duty_subheading = False
            group, group_start = fallback, start
            parent_group = None
            continue
        if section in {"post_hire", "aspirational"}:
            # Context is retained separately. An expressly mandatory applicant condition
            # still falls through for review, even if it is under one of these headings.
            if not APPLICANT_CONDITION.search(quote) or POST_HIRE.search(quote):
                clauses.append(Clause(start, start + len(quote), quote, section, None, group, group_start))
                continue
        if section in {"required", "mixed", "hard_gate"} and DISCRETIONARY.search(quote):
            clauses.append(Clause(start, start + len(quote), quote, "discretionary_equivalence",
                                  None, group, group_start))
            continue
        if section in {"required", "mixed"} and (parts := MIXED_TENURE.fullmatch(quote)):
            for part, priority in (("minimum", "required"), ("preference", "preferred")):
                value = parts[part]
                a, z = start + parts.start(part), start + parts.end(part)
                issue = "proposal_limit_reached" if len(proposals) >= 120 else (
                    "qualification_needs_source_split" if len(value) > 400 or any(ord(c) < 32 or ord(c) == 127 for c in value) else None
                )
                clauses.append(Clause(a, z, value, priority, issue, group, group_start))
                if issue is None:
                    proposals.append(Requirement(id=f"req-{len(proposals) + 1}", kind=priority, quote=value,
                                                 start=a, end=z, concept=value.rstrip(".")))
            continue
        # Employer HTML often displays duties as paragraphs, not explicit bullets.
        kind = section if match or section != "responsibility" or DUTY_PROSE.match(quote) else None
        if kind in {"post_hire", "aspirational"}:
            kind = None
        routes = education_alternatives(quote, start)
        if kind == "team_qualifications":
            kind = "required" if TEAM_MINIMUM.search(quote) or TEAM_LICENSE.search(quote) else "mixed"
        if kind == "work_conditions":
            kind = None
        if kind is None and section != "work_conditions" and not (EXTERNAL_GATE.search(quote) or routes):
            continue
        if kind == "responsibility" and (routes or re.match(
                r"^(?:(?:you|applicants?|candidates?)\s+)?must (?:be|hold|have|possess|reside|live|work|pass)\b",
                quote, re.I)):
            kind = None  # do not down-classify an explicit candidate condition as a duty
        elif kind == "responsibility":
            # Preserve traditional numbered/bulleted duties separately from release gates.
            pass
        elif PRIORITY.search(quote) and kind != "hard_gate" and not re.search(r"\bnot preferred\b", quote, re.I):
            kind = None if MANDATORY.search(quote) else "preferred"
        elif kind == "mixed" and MANDATORY.search(quote):
            kind = "required"
        elif kind in {"mixed", None}:
            kind = None

        if (kind == "required" and re.search(r"\blicen[cs](?:e|es|ure)\b", quote, re.I)
                and not re.search(r"\b(?:or|and/or)\b", quote, re.I) and not POST_HIRE.search(quote)):
            kind = "hard_gate"
        if kind == "required" and routes:
            kind = "hard_gate"
        issue = None
        if kind is None:
            issue = ("unclassified_qualification" if section in {"mixed", "team_qualifications"}
                     else "condition_outside_qualification_section")
        elif len(quote) > 400 or any(ord(c) < 32 or ord(c) == 127 for c in quote):
            issue = "qualification_needs_source_split"
        elif len(proposals) >= 120:
            issue = "proposal_limit_reached"
        issue_group = group if not (section == "responsibility" and kind is None) else fallback
        clauses.append(Clause(start, start + len(quote), quote, kind, issue, issue_group, group_start))
        if kind and not issue:
            proposals.append(Requirement(id=f"req-{len(proposals) + 1}", kind=kind, quote=quote, start=start,
                                         end=start + len(quote), concept=quote.rstrip(".") or quote))
    return tuple(proposals), tuple(clauses)


CONTEXT_KINDS = {"post_hire", "aspirational", "discretionary_equivalence", "work_context"}


def _covered(clause: Clause, profile: JobProfile) -> bool:
    if clause.kind in CONTEXT_KINDS:
        return False
    if education_alternatives(clause.quote, clause.start):
        # Never let independent rows or a partial mapping turn an OR into an AND
        # or promote a single branch to the full requirement.
        return any(r.kind == "hard_gate" and (r.start, r.end) == (clause.start, clause.end)
                   for r in profile.requirements)
    scopes = {
        "hard_gate": {"hard_gate"}, "required": {"required", "hard_gate"},
        "preferred": {"preferred", "required", "hard_gate"}, "responsibility": {"responsibility"},
        None: {"required", "preferred", "hard_gate"},
    }
    matching = sorted((r.start, r.end) for r in profile.requirements if r.kind in scopes[clause.kind]
                      and r.end > clause.start and r.start < clause.end)
    cursor = clause.start
    for start, end in matching:
        if start > cursor and profile_chars(clause, cursor, start):
            return False
        cursor = max(cursor, end)
    return bool(matching) and not profile_chars(clause, cursor, clause.end)


def profile_chars(clause: Clause, start: int, end: int) -> bool:
    return any(not (c.isspace() or c in ".,;:()") for c in clause.quote[start - clause.start:end - clause.start])


def _display_group(clause: Clause) -> tuple[str, str]:
    if clause.kind is None and EXTERNAL_GATE.search(clause.quote):
        for key, label, pattern in (
            ("schedule", "Schedule and availability", r"^schedule\s*:|\b(?:work shifts|every other weekend)\b"),
            ("location", "Location, travel and attendance", r"\b(?:commut\w*|(?:be )?based in|reside|travel|in-person training|hub locations?)\b"),
            ("credential", "Credential and practice scope", r"\blicen[cs](?:e|es|ure)\b"),
            ("work-auth", "Work authorization", r"\b(?:sponsorship|work authorization|u\.s\. citizen)\b"),
            ("tools", "Skills or tooling outside the main qualifications", r"\bskills are required\b"),
        ):
            if re.search(pattern, clause.quote, re.I):
                return "condition-" + key, label
    return f"section-{clause.group_start}", clause.group


def findings(text: str, profile: JobProfile, exclusions: dict[str, str] | None = None) -> list[dict]:
    _, clauses = analyze(text)
    excluded = exclusions or {}
    unknown = set(excluded) - {c.id for c in clauses}
    if unknown:
        raise ValueError("unknown intake span ID: " + ", ".join(sorted(unknown)))
    if any(c.id in excluded and (c.kind == "hard_gate" or education_alternatives(c.quote, c.start)) for c in clauses):
        raise ValueError("a hard eligibility span cannot be excluded; map it to a reviewed hard gate")
    result = []
    mapped = {}
    for clause in clauses:
        if _covered(clause, profile):
            mapped.setdefault((clause.group_start, clause.kind, " ".join(clause.quote.split())), clause.id)
    for clause in clauses:
        covered = _covered(clause, profile)
        equivalent = mapped.get((clause.group_start, clause.kind, " ".join(clause.quote.split())))
        # A heading with ambiguous priority requires a reviewed classification, never a duty.
        # Normal duties inform drafting, but never add a release gate. If a duty
        # was too large to propose, leave it visible as a drafting warning.
        status = ("retained_context" if clause.kind in CONTEXT_KINDS else "mapped" if covered
                  else "excluded" if clause.id in excluded else "mapped_duplicate" if equivalent
                  else "duty_review" if clause.kind == "responsibility" else "unresolved")
        group_id, group_label = _display_group(clause)
        result.append({
            "id": clause.id, "start": clause.start, "end": clause.end, "quote": clause.quote,
            "source_kind": clause.kind, "issue": clause.issue, "status": status,
            "group_id": group_id, "group_label": group_label,
            **({"mapped_to": equivalent} if status == "mapped_duplicate" else {}),
            **({"alternative_branches": [b.payload() for b in paths], "operator": "any_of"}
               if (paths := education_alternatives(clause.quote, clause.start)) else {}),
            **({"exclusion_reason": excluded[clause.id]} if clause.id in excluded else {}),
        })
    return result


def review_groups(open_spans: list[dict]) -> list[dict]:
    """Group the review queue for presentation; keep each raw span actionable."""
    panels: dict[str, dict] = {}
    for span in open_spans:
        key = span["group_id"]
        group = panels.setdefault(key, {"id": key, "label": span["group_label"], "members": []})
        group["members"].append(span["id"])
    return list(panels.values())


def qualification_routes(text: str, profile: JobProfile) -> list[dict]:
    """Report cross-line equivalency as discretionary, not as a matched gate."""
    _, clauses = analyze(text)
    groups = []
    for clause in clauses:
        if clause.kind != "discretionary_equivalence":
            continue
        earlier = [item for item in clauses if item.group_start == clause.group_start
                   and item.start < clause.start and item.kind in {"required", "hard_gate"}]
        def span(item: Clause) -> dict:
            return {"id": item.id, "start": item.start, "end": item.end, "quote": item.quote}
        groups.append({
            "operator": "standard_or_employer_discretion",
            "state": "not_evaluated",
            "standard": [span(item) for item in earlier],
            "discretionary": span(clause),
            "standard_requirement_ids": [r.id for r in profile.requirements if any(
                r.start >= item.start and r.end <= item.end for item in earlier
            )],
        })
    return groups
