"""A fictional application for learning the same workflow in a separate workspace."""

from uuid import uuid4

from .workspace import Draft


def practice_draft() -> Draft:
    return Draft.model_validate({
        "application_id": uuid4().hex,
        "posting": {
            "title": "Operations Coordinator", "employer": "Fictional Northfield Co-op",
            "text": (
                "Northfield Co-op is looking for an Operations Coordinator to support our inventory team.\n\n"
                "Required qualifications:\n- Prepare weekly inventory reports in Excel.\n\n"
                "Preferred qualifications:\n- Experience with SQL.\n\n"
                "Hard gates:\n- Available to work onsite three days per week.\n"
            ),
        },
        "name": "Morgan Example (Practice)",
        "contacts": ["morgan@example.test", "Example City, OH"],
        "roles": [{"id": "inventory", "title": "Inventory Assistant", "organization": "Fictional Harbor Supply",
                   "start": "2023-06", "end": None}],
        "projects": [{"id": "checklist", "title": "Stockroom Checklist", "url": "https://example.org/checklist"}],
        "facts": [
            {"id": "inventory-reports", "role_id": "inventory", "action": "Prepared weekly inventory reports",
             "tool": "Excel", "result": "helping the team spot stock discrepancies"},
            {"id": "stockroom-checklist", "role_id": "checklist", "action": "Created a stockroom checklist"},
        ],
        "credentials": [{"id": "business-degree", "kind": "education",
                         "text": "Associate Degree in Business, Fictional Community College"}],
    })
