import http.client
from importlib.util import find_spec
import json
from threading import Thread

import pytest
from pydantic import ValidationError

from resume_tailor.desktop import LocalServer
from resume_tailor.pipeline import default_font
from resume_tailor.workspace import Draft, ReleaseConfirmation, ReviewConfirmation, Workspace


POSTING = """Fictional Orchid Cooperative is seeking an operations coordinator for its supply team.

Required qualifications:
- Prepare weekly inventory reports in Excel.
- Administer database permissions.

Hard gates:
- Available to work onsite three days per week.
"""


def sample(workspace, *, outcome="met"):
    initial = workspace.draft()
    draft = Draft.model_validate({
        "posting": {"title": "Operations Coordinator", "employer": "Orchid Cooperative", "text": POSTING},
        "name": "Morgan Example",
        "contacts": ["morgan@example.test"],
        "roles": [{"id": "role", "title": "Inventory Assistant", "organization": "Fictional Company",
                   "start": "2022-09", "end": None}],
        "facts": [{"id": "reports", "role_id": "role", "action": "Prepared weekly reports", "tool": "Excel"}],
        "selected": ["reports"],
    })
    workspace.save(initial.version, draft)
    draft = workspace.draft()
    return workspace.save(draft.version, draft.model_copy(update={
        "links": {"req-1": "reports"},
        "gates": Draft.model_validate({"gates": {"req-3": {
            "outcome": outcome, "basis": "candidate_attestation", "rationale": "Fictional schedule answer.",
        }}}).gates,
    }))


@pytest.mark.skipif(
    not default_font().is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")),
    reason="document export dependencies or Windows Arial unavailable",
)
def test_browser_workspace_exact_preview_and_export(tmp_path):
    workspace = Workspace(tmp_path)
    draft_state = sample(workspace)
    version = draft_state["version"]
    assert workspace.state()["review"] is None
    with pytest.raises(ValidationError):
        ReviewConfirmation(version=version, reviewed_job=True, reviewed_evidence=False)
    preview_state = workspace.make_preview(ReviewConfirmation(
        version=version, reviewed_job=True, reviewed_evidence=True, reviewed_eligibility=True,
    ))["review"]
    identifier = preview_state["id"]
    assert preview_state["pdf_pages"] == 1
    assert preview_state["required_gaps"] == ["Administer database permissions."]
    preview_pdf = workspace.file("preview", identifier, "pdf")

    restarted = Workspace(tmp_path)
    assert restarted.state()["review"] == preview_state
    assert b"Prepared weekly reports using Excel." in restarted.file("preview", identifier, "txt")
    with pytest.raises(FileNotFoundError):
        restarted.file("release", identifier, "pdf")
    decision = ReleaseConfirmation(
        version=version, preview_sha256=preview_state["preview_sha256"], approved_layout=True, word_pages=1,
    )
    with pytest.raises(ValueError, match="required gaps"):
        restarted.publish(decision)
    with pytest.raises(ValueError, match="preview changed"):
        restarted.publish(decision.model_copy(update={"preview_sha256": "wrong"}))
    assert restarted.publish(decision.model_copy(update={"acknowledged_gaps": True}))["review"]["state"] == "released"
    assert restarted.file("release", identifier, "pdf") == preview_pdf
    assert restarted.file("release", identifier, "docx").startswith(b"PK")

    updated = restarted.draft().model_copy(update={"name": "Morgan Updated"})
    assert restarted.save(version, updated)["review"] is None
    with pytest.raises(ValueError, match="workspace changed"):
        restarted.publish(decision)
    with pytest.raises(FileNotFoundError):
        restarted.file("release", identifier, "pdf")


def test_eligibility_block_and_posting_edits(tmp_path):
    workspace = Workspace(tmp_path)
    state = sample(workspace, outcome="unmet")
    with pytest.raises(ValueError, match="Eligibility still needs"):
        workspace.make_preview(ReviewConfirmation(
            version=state["version"], reviewed_job=True, reviewed_evidence=True, reviewed_eligibility=True,
        ))
    assert not (tmp_path / "runs").exists()
    draft = workspace.draft()
    edited = draft.model_copy(update={"posting": draft.posting.model_copy(update={"text": POSTING + "\nApply by Friday."})})
    state = workspace.save(state["version"], edited)
    assert state["draft"]["links"] == state["draft"]["gates"] == {}
    assert state["draft"]["selected"] == ["reports"]


def test_local_http_session_checks(tmp_path):
    with LocalServer(Workspace(tmp_path)) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            client.request("GET", "/")
            response = client.getresponse()
            assert response.status == 200 and server.token.encode() in response.read()
            assert response.getheader("Cache-Control") == "no-store"
            client.request("GET", "/api/state", headers={"Host": "example.test"})
            response = client.getresponse()
            assert response.status == 403
            response.read()
            client.request("POST", "/api/draft", body=b"{}", headers={"Content-Type": "application/json"})
            response = client.getresponse()
            assert response.status == 403
            response.read()
            headers = {"Content-Type": "application/json", "X-Resume-Tailor-Session": server.token}
            client.request("POST", "/api/draft", body=b"{}", headers={**headers, "Origin": "https://example.test"})
            response = client.getresponse()
            assert response.status == 403
            response.read()
            payload = {"version": Draft().version, "draft": {"name": "Morgan Example"}}
            client.request("POST", "/api/draft", body=json.dumps(payload), headers=headers)
            response = client.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["draft"]["name"] == "Morgan Example"
        finally:
            client.close()
            server.shutdown()
            worker.join(timeout=3)
