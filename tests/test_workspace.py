import http.client
from importlib.resources import files
from importlib.util import find_spec
import json
from threading import Thread

import pytest
from pydantic import ValidationError

from resume_tailor.desktop import LocalServer
from resume_tailor.pipeline import default_font, digest, encoded
from resume_tailor.workspace import Draft, HistoryImport, Posting, ReleaseConfirmation, ReviewConfirmation, WordFitUpdate, Workspace, download_name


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
    word_fit = WordFitUpdate(version=version, preview_sha256=preview_state["preview_sha256"], pages=2)
    with pytest.raises(ValueError, match="preview changed"):
        restarted.update_word_fit(word_fit.model_copy(update={"preview_sha256": "other"}))
    over = restarted.update_word_fit(word_fit)["review"]
    assert over["state"] == "word_too_long" and over["word_pages"] == 2
    restarted = Workspace(tmp_path)
    assert restarted.state()["review"] == over and restarted.draft().version == version
    assert restarted.file("preview", identifier, "pdf") == preview_pdf
    with pytest.raises(ValueError, match="Word preview is over"):
        restarted.publish(decision.model_copy(update={"acknowledged_gaps": True}))
    assert restarted.update_word_fit(word_fit.model_copy(update={"pages": None}))["review"] == preview_state
    with pytest.raises(ValueError, match="required gaps"):
        restarted.publish(decision)
    with pytest.raises(ValueError, match="preview changed"):
        restarted.publish(decision.model_copy(update={"preview_sha256": "wrong"}))
    released = restarted.publish(decision.model_copy(update={"acknowledged_gaps": True}))["review"]
    assert released["state"] == "released"
    assert released["pdf_name"] == "Orchid-Cooperative-Operations-Coordinator-Resume.pdf"
    assert restarted.file("release", identifier, "pdf") == preview_pdf
    assert restarted.file("release", identifier, "docx").startswith(b"PK")

    updated = restarted.draft().model_copy(update={"name": "Morgan Updated"})
    assert restarted.save(version, updated)["review"] is None
    with pytest.raises(ValueError, match="workspace changed"):
        restarted.publish(decision)
    assert restarted.file("release", identifier, "pdf") == preview_pdf


def test_download_names_distinguish_review_copies_and_practice():
    posting = Posting(employer="Orquídea Health", title="RN / Clinical Review")
    assert download_name(posting, "release", "pdf", practice=False) == "Orquidea-Health-RN-Clinical-Review-Resume.pdf"
    assert download_name(posting, "preview", "docx", practice=False) == "Orquidea-Health-RN-Clinical-Review-Resume-Preview.docx"
    assert download_name(posting, "release", "pdf", practice=True) == "practice-resume.pdf"
    assert download_name(Posting(employer="??", title="..."), "release", "pdf", practice=False) == "Application-Resume.pdf"


@pytest.mark.skipif(
    not default_font().is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")),
    reason="document export dependencies or Windows Arial unavailable",
)
def test_alternative_credential_pdf_only_and_verified_download_history(tmp_path):
    workspace = Workspace(tmp_path)
    sample(workspace)
    prior = workspace.draft()
    posting = prior.posting.model_copy(update={"text": (
        "Fictional Orchid Cooperative is seeking an operations coordinator for its supply team.\n\n"
        "Required qualifications:\n- Prepare weekly inventory reports in Excel.\n"
        "- Bachelor's degree in health information management or an associate degree in nursing is required."
    )})
    draft = Draft.model_validate({**prior.model_dump(), "posting": posting,
        "credentials": [{"id": "adn", "kind": "education", "text": "Associate Degree in Nursing (ADN)"}],
        "selected_credentials": ["adn"],
    })
    saved = workspace.save(prior.version, draft)
    required, gate = saved["job"]["terms"]
    bachelor, associate = gate["alternatives"]
    assert gate["kind"] == "hard_gate"
    assert [bachelor["kind"], associate["kind"]] == ["education", "education"]
    assert all(posting.normalized()[route["start"]:route["end"]] == route["quote"]
               for route in (bachelor, associate))
    answer = {"outcome": "met", "basis": "approved_credential", "reference": "adn",
              "rationale": "I reviewed the fictional degree.", "alternative_id": bachelor["id"]}
    draft = Draft.model_validate({**workspace.draft().model_dump(),
        "links": {required["id"]: "reports"}, "gates": {gate["id"]: answer},
    })
    with pytest.raises(ValueError, match="does not match"):
        workspace.save(saved["version"], draft)
    assert workspace.state()["version"] == saved["version"]
    draft = Draft.model_validate({**draft.model_dump(),
        "gates": {gate["id"]: {**answer, "alternative_id": associate["id"]}},
    })
    workspace.save(saved["version"], draft)
    review = ReviewConfirmation(version=draft.version, reviewed_job=True, reviewed_evidence=True,
                                reviewed_eligibility=True)
    both = workspace.make_preview(review)["review"]
    with pytest.raises(ValueError, match="Word preview"):
        workspace.publish(ReleaseConfirmation(version=draft.version, preview_sha256=both["preview_sha256"],
                                              approved_layout=True))

    pdf_draft = draft.model_copy(update={"export_mode": "pdf"})
    assert workspace.save(draft.version, pdf_draft)["review"] is None
    pdf_preview = workspace.make_preview(review.model_copy(update={"version": pdf_draft.version}))["review"]
    assert pdf_preview["preview_sha256"] != both["preview_sha256"]
    assert pdf_preview["formats"] == ("pdf",)
    assert pdf_preview["pdf_pages"] == 1
    assert workspace.recent_releases() == []
    preview_pdf = workspace.file("preview", pdf_preview["id"], "pdf")
    with pytest.raises(FileNotFoundError):
        workspace.file("preview", pdf_preview["id"], "docx")
    with pytest.raises(FileNotFoundError):
        workspace.file("release", pdf_preview["id"], "pdf")
    decision = ReleaseConfirmation(version=pdf_draft.version, preview_sha256=both["preview_sha256"],
                                   approved_layout=True)
    with pytest.raises(ValueError, match="preview changed"):
        workspace.publish(decision)
    workspace = Workspace(tmp_path)
    decision = decision.model_copy(update={"preview_sha256": pdf_preview["preview_sha256"]})
    with pytest.raises(ValueError, match="without a Word page count"):
        workspace.publish(decision.model_copy(update={"word_pages": 1}))
    assert workspace.publish(decision)["review"]["formats"] == ("pdf",)

    run = workspace.active_run(pdf_draft)
    identifier = run.build.name
    pdf = workspace.file("release", identifier, "pdf")
    assert pdf == preview_pdf
    next_state = workspace.start_application(pdf_draft.version)
    assert not next_state["draft"]["posting"]["text"]
    assert next_state["review"] is None
    recent, = workspace.recent_releases()
    assert (recent["id"], recent["employer"], recent["formats"]) == (identifier, "Orchid Cooperative", ("pdf",))
    assert workspace.attachment_name("release", identifier, "pdf") == "Orchid-Cooperative-Operations-Coordinator-Resume.pdf"
    assert workspace.file("release", identifier, "pdf") == pdf
    with pytest.raises(FileNotFoundError):
        workspace.file("release", identifier, "docx")
    assert Workspace(tmp_path / "practice", practice=True).recent_releases() == []
    (run.target / "release/application/resume.pdf").write_bytes(b"Outside PDF")
    assert workspace.recent_releases() == []
    with pytest.raises(FileNotFoundError):
        workspace.file("release", identifier, "pdf")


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


def test_credential_status_is_checked_when_the_answer_is_saved(tmp_path):
    workspace = Workspace(tmp_path)
    draft = Draft.model_validate({
        "posting": {"title": "Fictional RN", "employer": "Example Hospital",
                    "text": "Required qualifications:\n- Current RN license required."},
        "credentials": [{"id": "rn", "kind": "licensure", "text": "Ohio RN license"}],
    })
    saved = workspace.save(workspace.draft().version, draft)
    gate, = saved["job"]["terms"]
    answer = {"outcome": "met", "basis": "approved_credential", "reference": "rn",
              "rationale": "I checked the selected credential against the posting."}
    proposed = Draft.model_validate({**workspace.draft().model_dump(), "gates": {gate["id"]: answer}})
    with pytest.raises(ValueError, match="Verify its status and update the saved license record"):
        workspace.save(saved["version"], proposed)
    assert workspace.state()["draft"]["gates"] == {}
    corrected = Draft.model_validate({**proposed.model_dump(),
        "credentials": [{"id": "rn", "kind": "licensure", "text": "Active Ohio RN license"}],
    })
    assert workspace.save(saved["version"], corrected)["draft"]["gates"][gate["id"]] == {**answer, "alternative_id": None}


def test_bulk_history_merge_leaves_application_and_selection_intact(tmp_path):
    workspace = Workspace(tmp_path)
    initial = sample(workspace)
    template = files("resume_tailor").joinpath("web", "history-template.json").read_bytes()
    profile = HistoryImport.model_validate_json(template)
    result = workspace.import_history(initial["version"], profile)
    draft = result["draft"]
    assert [role["title"] for role in draft["roles"]] == ["Inventory Assistant", "Inventory Assistant", "Customer Support Lead"]
    for field in ("posting", "links", "selected", "gates", "selected_credentials"):
        assert draft[field] == initial["draft"][field]
    assert len(draft["facts"]) == 5 and len(draft["credentials"]) == 1
    assert draft["projects"][0]["title"] == "Stockroom Checklist"
    assert draft["portfolio"] == "https://example.org/morgan"
    assert workspace.import_history(result["version"], profile) == result
    with pytest.raises(ValueError, match="different name"):
        workspace.import_history(result["version"], profile.model_copy(update={"name": "Other Example"}))
    assert workspace.state() == result


def test_invalid_bulk_history_is_all_or_nothing(tmp_path):
    workspace = Workspace(tmp_path)
    profile = HistoryImport(
        schema_version=1, name="Fictional Applicant",
        roles=[
            {"title": "Past Role", "organization": "Example", "start": "2020-03", "end": "2020-09"},
            {"title": "Invalid Role", "organization": "Example", "start": "2021-03", "end": "2020"},
        ],
    )
    with pytest.raises(ValidationError, match="earlier than start_date"):
        workspace.import_history(Draft().version, profile)
    assert not (tmp_path / "draft.json").exists()


@pytest.mark.skipif(
    not default_font().is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")),
    reason="document export dependencies or Windows Arial unavailable",
)
def test_layout_order_survives_release_and_layout_changes_need_a_new_preview(tmp_path):
    from io import BytesIO
    from docx import Document
    from pypdf import PdfReader

    workspace = Workspace(tmp_path)
    sample(workspace)
    original = workspace.draft()
    assert original.version == digest(encoded(original.model_dump(
        mode="json", exclude={"section_order", "projects", "portfolio", "application_id", "style", "export_mode"},
    )))
    backup = workspace.history_backup()
    assert [role.title for role in backup.roles] == ["Inventory Assistant"]
    assert backup.roles[0].evidence[0].tool == "Excel"
    assert "posting" not in backup.model_dump()
    with pytest.raises(ValidationError, match="exactly once"):
        Draft(section_order=("experience", "experience", "education"))
    incoming = HistoryImport(
        schema_version=1, name=original.name,
        credentials=[
            {"kind": "education", "text": "Example College Associate Degree"},
            {"kind": "licensure", "text": "Fictional State License"},
        ],
    )
    workspace.import_history(original.version, incoming)
    draft = workspace.draft()
    updated = Draft.model_validate({
        **draft.model_dump(), "selected_credentials": [item.id for item in draft.credentials],
        "section_order": ["experience", "education", "licensure"],
    })
    version = workspace.save(draft.version, updated)["version"]
    preview = workspace.make_preview(ReviewConfirmation(
        version=version, reviewed_job=True, reviewed_evidence=True, reviewed_eligibility=True,
    ))["review"]
    decision = ReleaseConfirmation(
        version=version, preview_sha256=preview["preview_sha256"], approved_layout=True,
        word_pages=1, acknowledged_gaps=True,
    )
    result = workspace.publish(decision)
    assert result["review"]["state"] == "released"
    identifier = preview["id"]
    ordered = ["Inventory Assistant", "Example College Associate Degree", "Fictional State License"]
    pdf = PdfReader(BytesIO(workspace.file("release", identifier, "pdf")))
    doc = Document(BytesIO(workspace.file("release", identifier, "docx")))
    for exported in (
        workspace.file("release", identifier, "txt").decode(),
        "\n".join(page.extract_text() for page in pdf.pages),
        "\n".join(paragraph.text for paragraph in doc.paragraphs),
    ):
        assert [exported.index(phrase) for phrase in ordered] == sorted(exported.index(phrase) for phrase in ordered)

    other = updated.model_copy(update={"section_order": ("education", "experience", "licensure")})
    assert workspace.save(version, other)["review"] is None
    with pytest.raises(ValueError, match="workspace changed"):
        workspace.publish(decision)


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
            saved = json.loads(response.read())
            assert saved["draft"]["name"] == "Morgan Example"
            client.request("GET", "/history-template.json")
            response = client.getresponse()
            assert response.status == 200 and "attachment" in response.getheader("Content-Disposition")
            profile = json.loads(response.read())
            client.request("POST", "/api/history/import",
                           body=json.dumps({"version": saved["version"], "profile": profile}), headers=headers)
            response = client.getresponse()
            assert response.status == 200
            imported = json.loads(response.read())
            assert len(imported["draft"]["roles"]) == 2
            assert not imported["draft"]["selected"]
            client.request("GET", "/history-backup.json")
            response = client.getresponse()
            assert response.status == 200 and "attachment" in response.getheader("Content-Disposition")
            backup = HistoryImport.model_validate_json(response.read())
            assert backup.name == "Morgan Example" and len(backup.roles) == 2
            assert backup.projects[0].title == "Stockroom Checklist"
            client.request("GET", "/practice/api/state")
            response = client.getresponse()
            assert response.status == 200
            practice = json.loads(response.read())
            assert practice["practice"] and practice["draft"]["posting"]["employer"] == "Fictional Northfield Co-op"
            client.request("POST", "/practice/api/new-application", body=json.dumps({"version": imported["version"]}),
                           headers=headers)
            response = client.getresponse()
            assert response.status == 400
            response.read()
            client.request("GET", "/api/state")
            response = client.getresponse()
            assert response.status == 200 and json.loads(response.read()) == imported
        finally:
            client.close()
            server.shutdown()
            worker.join(timeout=3)


def test_start_application_keeps_history_but_resets_posting_and_review(tmp_path):
    workspace = Workspace(tmp_path)
    original = sample(workspace)
    empty = workspace.start_application(original["version"])
    assert not empty["review"] and not empty["draft"]["posting"]["text"]
    assert not any(empty["draft"][key] for key in ("gates", "links", "selected", "classifications"))
    assert empty["draft"]["facts"] == original["draft"]["facts"]
    draft = workspace.draft()
    workspace.save(draft.version, Draft.model_validate({**draft.model_dump(), "selected": ["reports"]}))
    new = workspace.start_application(workspace.draft().version, keep_selection=True)
    assert new["draft"]["selected"] == ["reports"]
    assert new["version"] != empty["version"]


@pytest.mark.skipif(
    not default_font().is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")),
    reason="document export dependencies or Windows Arial unavailable",
)
def test_page_fit_recovers_after_restart_and_releases_links_in_the_approved_order(tmp_path):
    from io import BytesIO
    from docx import Document
    from pypdf import PdfReader

    workspace = Workspace(tmp_path)
    sample(workspace)
    draft = workspace.draft()
    additional = [{
        "id": f"sample-{i}", "role_id": "role",
        "action": f"Fictional example {i} tracked weekly inventory counts and reconciled receiving records for office supplies",
        "tool": "a sample inventory workbook",
        "result": "helping the fictional team review discrepancies in its warehouse records",
    } for i in range(26)]
    updated = Draft.model_validate({
        **draft.model_dump(),
        "portfolio": "https://example.org/portfolio",
        "projects": [{"id": "checklist", "title": "Stockroom Checklist", "url": "https://example.org/checklist"}],
        "facts": (*draft.model_dump()["facts"], *additional,
                  {"id": "project-bullet", "role_id": "checklist", "action": "Created a stockroom checklist"}),
        "selected": (*draft.selected, *(item["id"] for item in additional), "project-bullet"),
        "section_order": ("projects", "experience", "education", "licensure"),
    })
    workspace.save(draft.version, updated)
    review = ReviewConfirmation(version=updated.version, reviewed_job=True, reviewed_evidence=True, reviewed_eligibility=True)
    blocked = workspace.make_preview(review)["review"]
    assert blocked["state"] == "too_long" and blocked["pdf_pages"] > 2
    restarted = Workspace(tmp_path)
    assert restarted.state()["review"] == blocked and restarted.draft() == updated
    decision = ReleaseConfirmation(version=updated.version, preview_sha256="placeholder", approved_layout=True,
                                   acknowledged_gaps=True, word_pages=1)
    with pytest.raises(ValueError, match="preview changed"):
        restarted.publish(decision)
    shorter = updated.model_copy(update={"selected": ("reports", "project-bullet")})
    restarted.save(updated.version, shorter)
    exact = restarted.make_preview(review.model_copy(update={"version": shorter.version}))["review"]
    assert exact["state"] == "preview" and exact["pdf_pages"] == 1
    assert restarted.publish(decision.model_copy(update={
        "version": shorter.version, "preview_sha256": exact["preview_sha256"],
    }))["review"]["state"] == "released"
    identifier = exact["id"]
    pdf_file = restarted.file("release", identifier, "pdf")
    doc = Document(BytesIO(restarted.file("release", identifier, "docx")))
    pdf = PdfReader(BytesIO(pdf_file))
    for text in (pdf.pages[0].extract_text(), "\n".join(row.text for row in doc.paragraphs)):
        assert text.index("Selected Projects") < text.index("Experience")
        assert "PRIVATE REVIEW DRAFT" not in text
    expected = {"https://example.org/portfolio", "https://example.org/checklist"}
    assert expected <= {item.get_object()["/A"]["/URI"] for item in pdf.pages[0]["/Annots"]}
    assert expected <= {rel.target_ref for rel in doc.part.rels.values() if rel.is_external}
    path = restarted.active_run(shorter).target / "release/application/resume.pdf"
    restarted.start_application(shorter.version)
    assert path.read_bytes() == pdf_file
    assert restarted.file("release", identifier, "pdf") == pdf_file


def test_assistant_proposals_require_review_and_cannot_answer_a_gate(tmp_path):
    from resume_tailor.proposals import Proposal, accept_proposal, describe_proposal

    workspace = Workspace(tmp_path)
    sample(workspace)
    draft = workspace.draft()
    proposal = Proposal.model_validate({"schema_version": 1, "suggestions": [
        {"type": "bullet", "subject_title": "Inventory Assistant", "organization": "Fictional Company",
         "bullet": {"action": "Checked receiving records"}, "source_label": "Current job posting",
         "source_quote": "I checked receiving records each week."},
        {"type": "match", "quote": "Available to work onsite three days per week.",
         "saved_bullet": "Prepared weekly reports using Excel."},
        {"type": "requirement", "quote": "A made-up phrase", "kind": "preferred"},
        {"type": "requirement", "kind": "hard_gate",
         "quote": "Fictional Orchid Cooperative is seeking an operations coordinator for its supply team."},
    ]})
    report = describe_proposal(draft, proposal)
    assert not report["rows"][0]["error"]
    assert report["rows"][0]["source_label"] == "Current job posting"
    assert report["rows"][0]["quote_origin"] == "assistant"
    assert report["rows"][1]["quote_origin"] == "posting"
    assert not report["rows"][1]["adds_gate"]
    assert report["rows"][2]["quote_origin"] == "unconfirmed_posting"
    assert "yourself" in report["rows"][1]["error"]
    assert "exact quote" in report["rows"][2]["error"]
    assert report["rows"][3]["adds_gate"] and report["rows"][3]["quote_origin"] == "posting"
    assert workspace.draft() == draft
    with pytest.raises(ValueError, match="workspace changed"):
        accept_proposal(draft.model_copy(update={"name": "Changed Example"}), proposal, report["version"], (0,))
    with pytest.raises(ValueError, match="Suggestion 2"):
        accept_proposal(draft, proposal, report["version"], (0, 1))
    updated = accept_proposal(draft, proposal, report["version"], (0, 3))
    assert updated.facts[-1].claim() == "Checked receiving records."
    assert updated.facts[-1].id not in updated.selected
    assert updated.gates == draft.gates and updated.links == draft.links
    assert updated.manual_terms[-1].kind == "hard_gate"
    assert updated.manual_terms[-1].id not in updated.gates
    assert not workspace.save(draft.version, updated)["review"]


def test_alignment_recalculates_only_for_selected_links_and_leaves_gates_separate(tmp_path):
    workspace = Workspace(tmp_path)
    original = sample(workspace)
    draft = workspace.draft()
    assert original["job"]["alignment"]["score"] == 50
    assert original["job"]["alignment"]["gates"][0]["outcome"] == "met"
    deselected = draft.model_copy(update={"selected": (), "gates": {}})
    current = workspace.save(draft.version, deselected)
    alignment = current["job"]["alignment"]
    assert alignment["score"] == 0
    assert alignment["rows"][0]["linked"] == "reports"
    assert not alignment["rows"][0]["included"]
    assert alignment["gates"][0]["outcome"] is None
    unlinked = deselected.model_copy(update={"links": {}})
    current = workspace.save(deselected.version, unlinked)
    assert current["job"]["alignment"]["rows"][0]["cues"] == [{"id": "reports", "tool": "Excel"}]
    assert current["job"]["alignment"]["score"] == 0
    linked = draft.model_copy(update={"gates": {}})
    current = workspace.save(unlinked.version, linked)
    assert current["job"]["alignment"]["score"] == 50
    assert current["job"]["alignment"]["gates"][0]["outcome"] is None
    assert current["review"] is None


@pytest.mark.skipif(
    not default_font().is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")),
    reason="document export dependencies or Windows Arial unavailable",
)
def test_custom_style_is_bound_to_the_reviewed_pdf_and_word(tmp_path):
    from io import BytesIO

    from docx import Document
    from pypdf import PdfReader

    from resume_tailor.resume_style import ResumeStyle, installed_fonts

    if "Georgia" not in installed_fonts():
        pytest.skip("Windows Georgia font unavailable")
    workspace = Workspace(tmp_path)
    sample(workspace)
    draft = workspace.draft()
    review = ReviewConfirmation(version=draft.version, reviewed_job=True, reviewed_evidence=True, reviewed_eligibility=True)
    original = workspace.make_preview(review)["review"]
    before = ReleaseConfirmation(version=draft.version, preview_sha256=original["preview_sha256"], approved_layout=True,
                                 acknowledged_gaps=True, word_pages=1)
    with pytest.raises(ValidationError, match="darker"):
        ResumeStyle(heading_color="#FFFFFF")
    style = ResumeStyle(font="Georgia", heading_color="#6a2156", body_color="#203246")
    updated = draft.model_copy(update={"style": style})
    saved = workspace.save(draft.version, updated)
    assert saved["review"] is None and saved["version"] != draft.version
    with pytest.raises(ValueError, match="workspace changed"):
        workspace.publish(before)
    new = workspace.make_preview(review.model_copy(update={"version": updated.version}))["review"]
    assert new["preview_sha256"] != original["preview_sha256"]
    decision = before.model_copy(update={"version": updated.version, "preview_sha256": new["preview_sha256"]})
    assert workspace.publish(decision)["review"]["state"] == "released"
    identifier = new["id"]
    doc = Document(BytesIO(workspace.file("release", identifier, "docx")))
    assert doc.styles["Heading 1"].font.name == "Georgia"
    assert str(doc.styles["Heading 1"].font.color.rgb) == "6A2156"
    assert str(doc.styles["Resume Claim"].font.color.rgb) == "203246"
    pdf = PdfReader(BytesIO(workspace.file("release", identifier, "pdf")))
    page = pdf.pages[0]
    fonts = [str(font.get_object()["/BaseFont"]) for font in page["/Resources"]["/Font"].values()]
    assert any("Georgia" in name for name in fonts)
    colors = {tuple(round(float(number), 3) for number in operands)
              for operands, action in page.get_contents().operations if action == b"rg"}
    assert {(0.416, 0.129, 0.337), (0.125, 0.196, 0.275)} <= colors
