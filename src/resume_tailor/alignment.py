"""Explain how the selected résumé bullets cover the current job posting."""

import re
from typing import TYPE_CHECKING

from .contracts import JobProfile

if TYPE_CHECKING:
    from .workspace import Draft

# Required items get twice the weight of other resume content.
WEIGHTS = {"required": 2, "preferred": 1, "responsibility": 1}


def words(value: str) -> str:
    return " ".join(re.findall(r"[\w+#]+", value.casefold()))


def job_alignment(draft: "Draft", profile: JobProfile) -> dict:
    selected = set(draft.selected)
    tools = [(fact.id, fact.tool, words(fact.tool)) for fact in draft.facts if fact.tool]
    tools = sorted(tools, key=lambda item: item[0] not in selected)
    rows, gates = [], []
    totals = {kind: {"included": 0, "total": 0} for kind in WEIGHTS}
    for term in profile.requirements:
        if term.kind == "hard_gate":
            answer = draft.gates.get(term.id)
            gates.append({"id": term.id, "quote": term.quote, "outcome": answer.outcome if answer else None})
            continue
        linked = draft.links.get(term.id)
        included = linked in selected
        totals[term.kind]["total"] += 1
        totals[term.kind]["included"] += int(included)
        cues = []
        if not linked:
            context = f" {words(term.quote)} "
            cues = [{"id": item_id, "tool": tool} for item_id, tool, normalized in tools
                    if len(normalized) >= 2 and f" {normalized} " in context][:2]
        rows.append({"id": term.id, "quote": term.quote, "kind": term.kind, "linked": linked,
                     "included": included, "cues": cues})
    available = sum(count["total"] * WEIGHTS[kind] for kind, count in totals.items())
    earned = sum(count["included"] * WEIGHTS[kind] for kind, count in totals.items())
    return {"score": round(100 * earned / available) if available else None,
            "totals": totals, "rows": rows, "gates": gates}
