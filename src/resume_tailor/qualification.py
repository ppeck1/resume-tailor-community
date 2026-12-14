"""Source-bound qualification alternatives and conservative federal routing."""
from dataclasses import dataclass
from hashlib import sha256
import re

# Detect a limited, testable shape. An arbitrary "or" in a list of skills
# isn't an alternative eligibility route.
DEGREE_LEAD = re.compile(
    r"^(?:education:\s*)?(?:requires?\s+|must (?:have|hold|possess)\s+)?(?:an?\s+)?"
    r"(?:bachelor(?:['’]s)?|master(?:['’]s)?|associate(?:['’]s)?|degree|"
    r"as in nursing|bs in nursing|adn|bsn|doctorate|doctoral degree)\b", re.I,
)
EXPERIENCE_LEAD = re.compile(
    r"^(?:(?:an?\s+)?(?:equivalent|comparable|relevant|related|substantial|practical|directly related)\b"
    r"|(?:at least\s+)?(?:\d+\+?|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:years?|months?)\b"
    r"|(?:any |an? )?combination\b|experience\b)", re.I,
)
EXPERIENCE = re.compile(r"\bexperience\b", re.I)
OR = re.compile(r"(?<!/)\bor\b(?!/)", re.I)
PREFIX = re.compile(r"^(?:education:\s*)?(?:requires?\s+|must (?:have|hold|possess)\s+)?(?:an?\s+)?", re.I)
SUFFIX = re.compile(r"\s+(?:is required|required|accepted)\s*[.]?$", re.I)


@dataclass(frozen=True)
class Branch:
    id: str
    kind: str
    start: int
    end: int
    quote: str
    proof_concept: str

    def payload(self) -> dict:
        return dict(id=self.id, kind=self.kind, start=self.start, end=self.end,
                    quote=self.quote, proof_concept=self.proof_concept)


def _top_level_ors(text: str) -> list[re.Match]:
    stack = []
    result = []
    candidates = {match.start(): match for match in OR.finditer(text)}
    for i, char in enumerate(text):
        if char in "([":
            stack.append(char)
        elif char in ")]":
            if not stack or (stack.pop(), char) not in {("(", ")"), ("[", "]")}:
                return []
        elif not stack and i in candidates:
            result.append(candidates[i])
    return [] if stack else result


def education_alternatives(text: str, offset: int = 0) -> tuple[Branch, ...]:
    if not DEGREE_LEAD.match(text) or re.search(r"\b(?:preferred|optional|not required)\b", text, re.I):
        return ()
    ors = _top_level_ors(text)
    if len(ors) != 1:
        return ()
    mark = ors[0]
    left = text[:mark.start()].rstrip(" \t,;:")
    right = text[mark.end():].lstrip()
    if not EXPERIENCE_LEAD.match(right) or not EXPERIENCE.search(right):
        return ()
    # A branch with more than one proof obligation needs an explicit manual review.
    left_complex = bool(EXPERIENCE.search(left) or re.search(r"\b(?:and|and/or)\b|;", left, re.I))
    right_complex = bool(re.search(r"\b(?:combination|and|and/or|must also|provided that)\b|;", right, re.I))
    branches = []
    for kind, part, start in (
        ("manual_compound" if left_complex else "education", left, 0),
        ("manual_compound" if right_complex else "experience", right, len(text) - len(right)),
    ):
        proof = SUFFIX.sub("", PREFIX.sub("", part)).strip(" .")
        # ID ties to the exact group and branch, not only a reusable index.
        tag = sha256(f"{offset}\n{text}\n{start}\n{kind}".encode()).hexdigest()[:16]
        branches.append(Branch(f"branch-{tag}", kind, offset + start, offset + start + len(part), part, proof))
    return tuple(branches)


def federal_reasons(text: str, requested: str) -> list[str]:
    result = []
    if requested == "federal_manual":
        result.append("operator_selected_federal")
    if re.search(r"https?://(?:www\.)?usajobs\.gov/job/\d+|(?m:^\s*(?:USAJOBS|USAJOBS - Job Announcement)\s*$)",
                 text, re.I):
        result.append("usajobs_announcement")
    gs = bool(re.search(r"\bGS[ -]?\d{1,2}\b", text, re.I))
    selection = bool(re.search(r"\b(?:specialized experience|time.in.grade|General Schedule)\b", text, re.I))
    federal = bool(re.search(r"\b(?:federal service|federal employees|selective service|usa hire|"
                             r"conditions of employment|office of personnel management)\b", text, re.I))
    if gs and selection and federal:
        result.append("federal_grade_and_selection_rules")
    return result
