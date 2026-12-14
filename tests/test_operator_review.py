import json
from pathlib import Path
from shutil import copyfile
import sys

import pytest

from resume_tailor import operator_review as op
from resume_tailor.cli import main
from resume_tailor.contracts import EligibilityReview, JobProfile, Request
from resume_tailor.pipeline import create_build, digest, encoded, load, release, revise, verify_release, write_json
from resume_tailor.render import PRIVATE_LABEL
from resume_tailor.review_draft import review_draft

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"


def answers(*values):
    values = iter(values)
    prompts = []
    def ask(prompt):
        prompts.append(prompt)
        try:
            return next(values)
        except StopIteration:
            raise EOFError from None
    return ask, prompts


@pytest.fixture
def prepared(tmp_path):
    retained = tmp_path / "attestation.txt"
    source = (FIXTURE / retained.name).read_bytes()
    retained.write_bytes(source + b"Associate Degree in Nursing, Example College\n")
    payload = json.loads((FIXTURE / "candidate.json").read_bytes())
    payload["sources"][0]["sha256"] = digest(retained.read_bytes())
    for claim in payload["evidence"]:
        claim.update(status="review", allowed_uses=["reference"])
    payload["credentials"] = [{
        "id": "education-adn", "kind": "education", "text": "Associate Degree in Nursing, Example College",
        "source_id": "sample-attestation", "locator": "line 6", "status": "review", "allowed_uses": ["reference"],
    }]
    candidate = tmp_path / "candidate.json"
    write_json(candidate, payload)
    request = Request(formats=("pdf", "docx", "txt", "json"))
    build = create_build(
        tmp_path / "runs", candidate, FIXTURE / "identity.json", FIXTURE / "job.txt",
        "Operations Analyst", "Example Health Cooperative", request,
    )
    profile = build / "job-profile.json"
    selection = tmp_path / "selection.json"
    write_json(selection, {"evidence_ids": ["incident", "dashboard"], "credential_ids": ["education-adn"],
                           "sources": {"sample-attestation": retained.name}})
    draft = tmp_path / "private-draft"
    review_draft(build, profile, candidate, selection, draft)
    eligibility = tmp_path / "gate-proposals.json"
    copyfile(FIXTURE / "eligibility-review.example.json", eligibility)
    return build, profile, candidate, selection, eligibility, draft


def prepare(data):
    build, profile, candidate, selection, eligibility, draft = data
    op.prepare_review(
        build, profile_path=profile, candidate_path=candidate, selection_path=selection,
        eligibility_path=eligibility, draft_path=draft,
    )
    return build


def create_preview(build):
    ask, prompts = answers("yes", "yes", "yes")
    queue = op.run_review(build, "Fictional operator", ask)
    assert [item["state"] for item in queue["items"]] == ["done", "done", "done", "pending", "pending"]
    assert len(prompts) == 3
    return Path(queue["target_build"]), queue["preview_sha256"]


def test_review_handoff_resumes_and_releases_exact_clean_files(prepared, capsys):
    from pypdf import PdfReader
    from docx import Document

    build = prepare(prepared)
    initial = op.prepared_queue(op.ReviewRun(build))
    assert initial["private_draft"].endswith("resume.pdf")
    assert initial["preview_sha256"] is None
    assert "candidate.json" in " ".join(initial["items"][1]["inspect"])
    assert any(item["locator"] == "line 6" for item in initial["items"][1]["details"])

    ask, prompts = answers("yes")
    with pytest.raises(EOFError):
        op.run_review(build, "Fictional operator", ask)
    assert "exact job profile" in prompts[0]
    assert op.prepared_queue(op.ReviewRun(build))["items"][0]["state"] == "done"

    ask, prompts = answers("yes", "yes")
    pending = op.run_review(build, "Fictional operator", ask)
    assert len(prompts) == 2 and all("exact job profile" not in p for p in prompts)
    target = Path(pending["target_build"])
    assert (target / "preview" / "resume.pdf").is_file() and not (target / "release").exists()
    assert (build / "job-review").exists() is False
    assert json.loads((target / "preview" / "resume-plan.json").read_bytes())["selected_evidence_ids"] == [
        "incident", "dashboard",
    ]
    capsys.readouterr()
    assert main(["status", "--build", str(build), "--json"]) == 0
    machine = json.loads(capsys.readouterr().out)
    assert machine["operator_review"]["preview_sha256"] == pending["preview_sha256"]
    assert machine["state"] == "needs_resume_review" and machine["eligibility_state"] == "reviewed"
    assert main(["status", "--build", str(build)]) == 0
    assert "Acknowledge required gaps" in capsys.readouterr().out

    ask, _ = answers("yes")
    with pytest.raises(EOFError):
        op.run_review(build, "Fictional operator", ask)
    ask, prompts = answers("1")
    with pytest.raises(EOFError):
        op.run_review(build, "Fictional operator", ask)
    assert all("gaps" not in p for p in prompts)
    ask, prompts = answers("yes")
    complete = op.run_review(build, "Fictional operator", ask)
    assert len(prompts) == 1 and "Approve the displayed preview" in prompts[0]
    assert complete["next_action"] == "use_verified_application_files"
    delivery = complete["delivery"]["verification"]
    assert delivery["artifact_integrity"] == delivery["canonical_replay"] == "verified"
    doc = target / "release" / "application"
    pdf = PdfReader(doc / "resume.pdf")
    assert len(pdf.pages) == 1
    extracted = pdf.pages[0].extract_text()
    assert PRIVATE_LABEL not in extracted and "Associate Degree in Nursing" in extracted
    assert extracted.index("incident review workflow") < extracted.index("audit dashboards")
    assert any(a.get_object()["/A"]["/URI"] == "mailto:morgan@example.test"
               for a in pdf.pages[0]["/Annots"])
    assert PRIVATE_LABEL not in "\n".join(p.text for p in Document(doc / "resume.docx").paragraphs)
    for name in ("resume.pdf", "resume.docx", "resume.txt"):
        assert (doc / name).read_bytes() == (target / "preview" / name).read_bytes()
    assert str(doc / "resume.pdf") in delivery["application_files"]
    capsys.readouterr()
    assert main(["verify-release", "--build", str(build), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["application_files"] == delivery["application_files"]
    assert main(["status", "--build", str(build), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["application_files"] == delivery["application_files"]

    # An outside PDF in the application folder cannot be advertised as a verified release.
    copyfile(prepared[-1] / "resume.pdf", doc / "resume.pdf")
    unverified = op.prepared_queue(op.ReviewRun(build))["delivery"]
    assert unverified["state"] == "release_unverified" and not unverified["verification"]["application_files"]


@pytest.mark.parametrize("change", ["registry_revision", "revocation", "source", "preview"])
def test_changed_evidence_or_preview_blocks_publication(prepared, change):
    build = prepare(prepared)
    target, before = create_preview(build)
    run = op.ReviewRun(build)
    if change == "source":
        (Path(run.plan["source_root"]) / "attestation.txt").write_text("Fictional changed source", encoding="utf-8")
    elif change == "preview":
        manifest = target / "preview" / "preview-manifest.json"
        saved = json.loads(manifest.read_bytes())
        external = (prepared[-1] / "resume.pdf").read_bytes()
        (target / "preview" / "resume.pdf").write_bytes(external)
        saved["preview_files"]["resume.pdf"] = digest(external)
        write_json(manifest, saved)
        before = digest(encoded(saved))
    else:
        registry = Path(run.registry_path)
        saved = json.loads(registry.read_bytes())
        saved["revision"] += 1
        if change == "revocation":
            saved["evidence"]["dashboard"]["status"] = "revoked"
        write_json(registry, saved)
    state = op.prepared_queue(op.ReviewRun(build))
    assert state["next_action"] in {"resolve_stale_or_revoked_evidence", "revise_changed_preview"}
    with pytest.raises(ValueError):
        release(target, "Fictional operator", before, True, 1, ["req-3"])
    assert not (target / "release").exists()


def test_unmet_gate_remains_visible_after_restart(prepared):
    eligibility = prepared[4]
    content = json.loads(eligibility.read_bytes())
    content["dispositions"][0]["outcome"] = "unmet"
    write_json(eligibility, content)
    build = prepare(prepared)
    ask, _ = answers("yes", "yes", "yes")
    blocked = op.run_review(build, "Fictional operator", ask)
    reloaded = op.prepared_queue(op.ReviewRun(build))
    assert blocked == reloaded
    assert reloaded["items"][2]["details"][0]["recorded"] == "unmet"
    assert reloaded["preview_sha256"] is None
    assert not (Path(reloaded["target_build"]) / "release").exists()


def test_layout_revision_reuses_verified_job_sources_and_eligibility(prepared):
    build = prepare(prepared)
    target, previous_sha = create_preview(build)
    with pytest.raises(ValueError, match="review the output layout"):
        release(target, "Fictional operator", previous_sha, False, 1, ["req-3"])
    assert op.prepared_queue(op.ReviewRun(build))["preview_sha256"] == previous_sha
    revised = revise(target, page_limit=2)
    op.prepare_review(revised)
    ask, prompts = answers()
    result = op.run_review(revised, "Fictional operator", ask)
    assert result["preview_sha256"] != previous_sha and not prompts
    assert not (revised / "release").exists()
    with pytest.raises(ValueError, match="preview changed"):
        release(revised, "Fictional operator", previous_sha, True, 1, ["req-3"])


def test_exact_existing_preview_is_reused_and_revoked_release_loses_paths(prepared, capsys):
    build = prepare(prepared)
    target, sha = create_preview(build)
    op.prepare_review(target, selection_path=prepared[3])
    original = op.prepared_queue(op.ReviewRun(target))
    assert Path(original["target_build"]) == target and original["preview_sha256"] == sha

    ask, prompts = answers("yes", "1", "yes")
    complete = op.run_review(target, "Fictional operator", ask)
    assert len(prompts) == 3 and complete["next_action"] == "use_verified_application_files"
    registry = Path(op.ReviewRun(target).registry_path)
    updated = json.loads(registry.read_bytes())
    updated["revision"] += 1
    updated["evidence"]["incident"]["status"] = "revoked"
    write_json(registry, updated)
    assert "application_files" not in verify_release(target)
    capsys.readouterr()
    assert main(["verify-release", "--build", str(target), "--json"]) == 0
    verification = json.loads(capsys.readouterr().out)
    assert verification["state"] == "release_unverified" and "application_files" not in verification


def test_layout_decision_survives_an_interrupted_release(prepared, monkeypatch):
    build = prepare(prepared)
    target, sha = create_preview(build)
    real_release = op.release
    def interrupted(*args, **kwargs):
        raise OSError("fixture interruption before publication")
    monkeypatch.setattr(op, "release", interrupted)
    ask, _ = answers("yes", "1", "yes")
    with pytest.raises(OSError, match="fixture interruption"):
        op.run_review(build, "Fictional operator", ask)
    monkeypatch.setattr(op, "release", real_release)
    assert op.prepared_queue(op.ReviewRun(build))["next_action"] == "resume_verified_release"
    ask, prompts = answers()
    outcome = op.run_review(build, "Fictional operator", ask)
    assert outcome["next_action"] == "use_verified_application_files" and not prompts


def test_review_command_rejects_noninteractive_approval(prepared, monkeypatch, capsys):
    build = prepare(prepared)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["review", "--build", str(build), "--actor", "Fictional operator"]) == 1
    assert "interactive local terminal" in capsys.readouterr().err
    assert not op.ReviewRun(build).record("job")



def test_exact_selection_uses_rendered_page_limit(tmp_path):
    from resume_tailor.contracts import Candidate, Identity
    from resume_tailor.pipeline import assess, compose, default_bold_font, default_font
    from resume_tailor.render import presentation_rows, verify_pdf, write_pdf

    candidate = load(Candidate, FIXTURE / "candidate.json")
    baseline = candidate.evidence[0]
    claims = tuple(baseline.model_copy(update={
        "id": f"claim-{number}",
        "claim": (f"Prepared fictional audit packet {number} for department leads, "
                  "compiled findings from the monthly tracking sheets and summarized follow-up items."),
    }) for number in range(1, 11))
    candidate = candidate.model_copy(update={"evidence": claims})
    assert sum(len(item.claim) + 35 for item in claims) > 1050
    profile = load(JobProfile, create_build(
        tmp_path, FIXTURE / "candidate.json", FIXTURE / "identity.json", FIXTURE / "job.txt",
        "Operations Analyst", "Example Health Cooperative", Request(formats=("pdf",)),
    ) / "job-profile.json")
    selection = tuple(item.id for item in claims)
    identity = load(Identity, FIXTURE / "identity.json")
    content, plan = compose(profile, assess(profile, candidate), candidate, identity, 1,
                            included_evidence_ids=selection, exact_selection=True)
    assert plan["selected_evidence_ids"] == list(selection)
    rows = presentation_rows(content)
    pdf = tmp_path / "exact.pdf"
    write_pdf(rows, pdf, default_font(), bold_font=default_bold_font())
    assert verify_pdf(rows, pdf, 1) == 1
