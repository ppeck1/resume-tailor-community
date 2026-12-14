"""Read-only checks for source bundles and matching line locators."""

from bisect import bisect_right
from pathlib import Path

from .contracts import Candidate, Identity
from .pipeline import digest
from .registry import SourceBinding, anchored_excerpt, read_source, record_matches_excerpt, source_bytes


def locate_source(source: Path, quote: str) -> dict:
    needle = " ".join(quote.split())
    if not needle:
        raise ValueError("Enter a nonempty quote to look up.")
    raw = source_bytes(source, "source file")
    positions, line_numbers, parts = [], [], []
    position = 0
    for number, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        text = " ".join(line.split())
        if text:
            positions.append(position)
            line_numbers.append(number)
            parts.append(text)
            position += len(text) + 1
    document = " ".join(parts)
    matches = {}
    offset = document.find(needle)
    while offset != -1:
        start = line_numbers[bisect_right(positions, offset) - 1]
        end = line_numbers[bisect_right(positions, offset + len(needle) - 1) - 1]
        if end - start <= 100:
            locator = f"line {start}" if start == end else f"line {start}-{end}"
            matches[locator] = None
        offset = document.find(needle, offset + 1)
    locators = list(matches)
    return {"sha256": digest(raw), "locators": locators,
            "state": "missing" if not locators else "found" if len(locators) == 1 else "ambiguous"}


def doctor(candidate: Candidate, identity: Identity, root: Path, bindings: dict[str, SourceBinding],
           registry_candidate: str | None = None) -> dict:
    problems = []
    if candidate.id != identity.candidate_id:
        problems.append({"code": "identity_mismatch", "message": "Candidate and identity IDs differ."})
    if registry_candidate and registry_candidate != candidate.id:
        problems.append({"code": "registry_mismatch", "message": "The registry belongs to a different candidate."})
    retained = {}
    for source in candidate.sources:
        binding = bindings.get(source.id)
        if binding is None:
            problems.append({"source_id": source.id, "code": "missing_binding",
                             "message": "Add this source ID and its retained file to the selection or registry."})
            continue
        try:
            retained[source.id] = read_source(root, binding, source.sha256, source.id)
        except (OSError, UnicodeError, ValueError) as error:
            if isinstance(error, OSError):
                message = "Open the source path from the selection or registry and check that it is readable."
            elif isinstance(error, UnicodeError):
                message = "Save the retained source as UTF-8 text."
            else:
                message = str(error)
            problems.append({"source_id": source.id, "code": "source_check_failed", "message": message})
    records = (*candidate.roles, *candidate.evidence, *candidate.credentials)
    checked = 0
    for record in records:
        lines = retained.get(record.source_id)
        if lines is None:
            continue
        details = {"id": record.id, "source_id": record.source_id, "locator": record.locator}
        try:
            excerpt = anchored_excerpt(lines, record.locator, f"record {record.id}")
        except ValueError as error:
            problems.append({**details, "code": "invalid_locator", "message": str(error)})
            continue
        checked += 1
        if not record_matches_excerpt(record, excerpt):
            problems.append({**details, "code": "text_mismatch",
                             "message": "The display text does not match this span. Check the wording or look up the correct line."})
    return {"state": "needs_attention" if problems else "ready_for_review", "findings": problems,
            "sources_checked": len(retained), "locators_checked": checked}
