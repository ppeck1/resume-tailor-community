"""Conservative type and subject checks for operator-reviewed eligibility proof."""
import re

from .contracts import Candidate, Coverage, EligibilityReview, JobProfile, Requirement, WorkSample
from .qualification import Branch, education_alternatives

LICENSE = re.compile(r"\blicen[cs](?:e|es|ure)\b", re.I)
DEGREE = re.compile(r"\b(?:degree|diploma|bsn|adn|asn|doctorate)\b|"
                    r"\b(?:bachelor|master|associate)['’]s\b", re.I)
SUBJECTS = {
    "rn": r"\brn\b|\bregistered nurses?\b",
    "lpn": r"\b(?:lpn|lvn)\b|\blicensed (?:practical|vocational) nurse\b",
    "emt": r"\bemt(?:-b)?\b|\bemergency medical technician\b",
    "pharmacist": r"\bpharmacist\b",
    "bsn": r"\bbsn\b|\bbachelor\b.{0,35}\bnursing\b|\bbs in nursing\b",
    "adn": r"\b(?:adn|asn)\b|\bassociate(?:['’]?s)?\b.{0,35}\bnursing\b|"
           r"\ba\.?(?:a\.?)?s\.?\s+in\s+nursing\b",
    "bachelor": r"\bbachelor\b|\bbsn\b|\bb\.?s\.?\b|\bb\.?a\.?\b",
    "associate": r"\b(?:associate(?:['’]?s)?|adn|asn)\b|\ba\.?(?:a\.?)?s\.?\b",
    "master": r"\bmaster\b|\b(?:msn|mba)\b",
    "doctor": r"\b(?:ph\.?d\.?|doctorate|doctoral)\b",
}
STATES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|"
          "idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|"
          "minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
          "new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|"
          "south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|"
          "wisconsin|wyoming|district of columbia")
_STATE_CODES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH"
                " NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
_STATE_NAMES = dict(zip(_STATE_CODES, STATES.split("|"), strict=True))
REGION = re.compile(r"\b(?:" + "|".join(sorted(_STATE_NAMES.values(), key=len, reverse=True)) + r")\b", re.I)
UNREQUIRED_REGION = re.compile(
    r"\b(?:does not have to be|need not be)\s+(?:issued in\s+|in\s+)?(?:"
    + REGION.pattern + r"|\b(?:" + "|".join(_STATE_CODES) + r")\b)", re.I,
)
CODE_CONTEXT = re.compile(r"\b(?:licen[cs]e (?:in|for)|licensed in|in the state of) ([A-Z]{2})\b|"
                          r"\b([A-Z]{2}) (?:RN|LPN|LVN|EMT)\b")


def _regions(text: str) -> set[str]:
    return {m.casefold() for m in REGION.findall(text)} | {
        _STATE_NAMES[code] for head, tail in CODE_CONTEXT.findall(text)
        if (code := head or tail) in _STATE_NAMES
    }
DATED_OR_EMPLOYMENT = re.compile(
    r"\b(?:months?|years?)\s+(?:of\s+)?(?:\w+[- ]+){0,5}experience\b|"
    r"\b(?:paid|professional|full[- ]time|part[- ]time|employment)\s+(?:\w+[- ]+){0,4}experience\b", re.I
)
CONDITIONAL = re.compile(
    r"\b(?:if|when|unless|only for|only in|applicable only)\b|"
    r"\brequired\s+after\s+(?:at least\s+)?(?:\d+|one|two|three|four|five)\s+(?:years?|months?)\b", re.I,
)


def compare(text: str) -> str:
    return " ".join(text.casefold().strip(" .").split())


def _credential_kind(text: str) -> str | None:
    if LICENSE.search(text):
        return "licensure"
    if DEGREE.search(text):
        return "education"
    return None


def _matches_credential(gate: str, concept: str, record: str, kind: str) -> bool:
    desired = {key for key, patt in SUBJECTS.items() if re.search(patt, gate, re.I)}
    actual = {key for key, patt in SUBJECTS.items() if re.search(patt, record, re.I)}
    if desired and not desired.issubset(actual):
        return False
    if not desired and compare(concept) != compare(record):
        return False
    if kind == "education":
        field = re.search(r"\b(?:degree|bachelor['’]s|master['’]s|associate['’]s)\s+in\s+"
                          r"([^.;,]+?)(?:\s+(?:is required|required|or a related field)[.]?$|[.;,]|$)", gate, re.I)
        if field and compare(field[1]) not in compare(record):
            return False
    if kind == "licensure":
        if re.search(r"\b(?:expired|inactive|suspended|revoked|restricted|"
                     r"(?:not (?:currently )?|no longer )(?:current|active|valid))\b", record, re.I):
            return False
        for pattern in (r"\b(?:active|current|valid)\b", r"\bunrestricted\b",
                        r"\b(?:compact|multi[ -]?state)\b"):
            if re.search(pattern, gate, re.I) and not re.search(pattern, record, re.I):
                return False
        regions = _regions(UNREQUIRED_REGION.sub("", gate))
        if regions and not regions.issubset(_regions(record)):
            return False
    return True


def require_credential_match(gate: Requirement, branch: Branch | None, kind: str, text: str) -> None:
    quote = branch.quote if branch else gate.quote
    concept = branch.proof_concept if branch else gate.concept
    subject = "education" if branch and branch.kind == "education" else _credential_kind(quote)
    requirement = concept if branch and branch.requires_rn_license else quote
    if kind == subject and _matches_credential(requirement, concept, text, kind):
        return
    if subject == kind == "licensure" and _matches_credential(requirement, concept, f"Active {text}", kind):
        raise ValueError("The posting asks for a current license. Verify its status and update the saved license record.")
    raise ValueError(f"{gate.id} cites a credential that does not match the gate's subject or scope")


def checked_gates(profile: JobProfile, candidate: Candidate, coverage: Coverage,
                  review: EligibilityReview, registry_stamp: dict | None) -> tuple[str, ...]:
    hard_gates = {r.id: r for r in profile.requirements if r.id in coverage.hard_gates_to_review}
    work_sample_ids = {item.id for item in candidate.roles if isinstance(item, WorkSample)}
    evidence_ids = set((registry_stamp or {}).get("evidence_ids", ()))
    credential_ids = set((registry_stamp or {}).get("credential_ids", ()))
    evidence = {item.id: item for item in candidate.evidence if item.id in evidence_ids
                and item.status == "approved" and "resume" in item.allowed_uses}
    credentials = {item.id: item for item in candidate.credentials if item.id in credential_ids
                   and item.status == "approved" and "resume" in item.allowed_uses}
    resolved = set()
    needs_separate_rn_license = False
    rn_license_verified = False
    for disposition in review.dispositions:
        gate = hard_gates.get(disposition.requirement_id)
        if gate is None:
            raise ValueError(f"{disposition.requirement_id} is not a hard eligibility gate")
        branches = {part.id: part for part in education_alternatives(gate.quote, gate.start)}
        branch = branches.get(disposition.alternative_id)
        if disposition.alternative_id and branch is None:
            raise ValueError(f"{gate.id} cites an alternative outside the approved posting span")
        if branches and disposition.outcome == "met":
            if branch is None:
                raise ValueError(f"{gate.id} requires an explicit supported alternative")
            if branch.kind == "manual_compound":
                raise ValueError(f"{gate.id} compound alternative remains manual and cannot be released")
            if disposition.basis not in {"approved_evidence", "approved_credential"}:
                raise ValueError(f"{gate.id} requires registry-approved evidence for the selected alternative")
        quote = branch.quote if branch else gate.quote
        concept = branch.proof_concept if branch else gate.concept
        subject = _credential_kind(quote)
        if branch and branch.kind == "education":
            subject = "education"
        ref = disposition.basis_reference
        if disposition.outcome == "not_applicable":
            if disposition.basis != "reviewer_assessment" or not CONDITIONAL.search(gate.quote):
                raise ValueError(f"{gate.id} needs an explicit posting condition and reviewer assessment for not_applicable")
            resolved.add(gate.id)
            continue
        if disposition.basis == "approved_evidence":
            proof = evidence.get(ref)
            if proof is None:
                raise ValueError(f"{gate.id} cites unavailable registry-approved evidence")
            if subject:
                raise ValueError(f"{gate.id} requires a typed approved {subject} credential")
            if (disposition.outcome == "met" and proof.role_id in work_sample_ids
                    and DATED_OR_EMPLOYMENT.search(quote)):
                raise ValueError(f"{gate.id} needs separate employment or tenure evidence; a work sample alone is insufficient")
            if compare(concept) not in {compare(clause) for clause in proof.direct_support}:
                raise ValueError(f"{gate.id} cites evidence for a different reviewed concept")
        elif disposition.basis == "approved_credential":
            proof = credentials.get(ref)
            if proof is None:
                raise ValueError(f"{gate.id} cites an unavailable registry-approved credential")
            require_credential_match(gate, branch, proof.kind, proof.text)
            if disposition.outcome == "met" and subject == "licensure" and re.search(SUBJECTS["rn"], quote, re.I):
                rn_license_verified = True
        elif disposition.outcome == "met" and subject:
            raise ValueError(f"{gate.id} requires a typed approved {subject} credential")
        if disposition.outcome == "met":
            resolved.add(gate.id)
            if branch and branch.requires_rn_license:
                needs_separate_rn_license = True
    if needs_separate_rn_license and not rn_license_verified:
        raise ValueError("For the associate nursing degree option, save a separate RN license answer with a matching license record.")
    return tuple(sorted(hard_gates.keys() - resolved))
