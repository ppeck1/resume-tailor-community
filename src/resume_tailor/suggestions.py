"""Conservative cues for human evidence review, never approval or coverage."""

import re
from .contracts import Candidate, JobProfile


def _normalize(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9+#]+", text.casefold()))


def evidence_suggestions(profile: JobProfile, candidate: Candidate) -> list[dict]:
    # Match literal whole phrases, not token similarity, to avoid inferring
    # that an unrelated project proves an entire job requirement.
    candidates = [(item, [(concept, _normalize(concept)) for concept in item.direct_support])
                  for item in candidate.evidence if item.status != "revoked"
                  and set(item.allowed_uses).intersection({"resume", "reference"})]
    results = []
    for req in profile.requirements:
        if req.kind == "hard_gate":
            continue
        context = " " + _normalize(req.quote) + " "
        hits = []
        for item, concepts in candidates:
            matched = list(dict.fromkeys(tag for tag, normalized in concepts
                                         if len(normalized) >= 3 and (" " + normalized + " ") in context))
            if matched:
                hits.append({"evidence_id": item.id, "overlapping_concepts": matched})
        if hits:
            results.append({"requirement_id": req.id, "state": "review_suggestion_only", "candidates": hits})
    return results
