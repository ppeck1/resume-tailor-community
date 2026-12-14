"""Regression cases from non-nursing benchmark shapes; all data here is fictional."""
import json
from importlib.util import find_spec
from pathlib import Path

import pytest

from resume_tailor.cli import build_status
from resume_tailor.contracts import Candidate, EligibilityDisposition, EligibilityReview, Evidence, JobProfile, Request, WorkSample, subject_matches_excerpt
from resume_tailor.intake import analyze, findings, qualification_routes
from resume_tailor.pipeline import approve_job, assess, check_eligibility, create_build, default_font, digest, encoded, load, preview, release, verify_release
from resume_tailor.registry import object_version
from resume_tailor.review_draft import review_draft
from resume_tailor.suggestions import evidence_suggestions

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"


def parse(text):
    proposals, spans = analyze(text)
    profile = JobProfile(title="Fictional coordinator", employer="Fictional agency",
                         snapshot_sha256=digest(text.encode()), requirements=proposals)
    assert all(text[x.start:x.end] == x.quote for x in (*proposals, *spans))
    return profile, findings(text, profile)


def test_ordinary_experience_heading_and_post_hire_program_are_distinct():
    text = (
        "What You'll Do\n* Build prototypes that solve recurring workflow problems.\n"
        "Experience\n* Self-taught projects count as hands-on experience.\n"
        "* Working proficiency in Python and SQL (JavaScript a plus).\n"
        "* Familiarity with payroll tools is a plus; you'll learn our system.\n"
        "Preferred qualifications\n* Satellite mapping.\n"
        "Success in This Role\nBy day 30: Map the highest-impact workflow.\n"
        "By day 60: Document when a license is needed.\n"
        "Applicants must reside in Ohio.\n"
    )
    p, coverage = parse(text)
    assert [r.kind for r in p.requirements] == ["responsibility", "preferred", "preferred"]
    assert [x["quote"] for x in coverage if x["status"] == "unresolved"] == [
        "Self-taught projects count as hands-on experience.",
        "Working proficiency in Python and SQL (JavaScript a plus).", "Applicants must reside in Ohio.",
    ]
    assert [x["source_kind"] for x in coverage if x["status"] == "retained_context"] == ["post_hire"] * 2


def test_civic_prose_and_discretionary_equivalency_stay_separate():
    text = (
        "## Essential Functions of Work\n\n"
        "Develop educational resources about river stewardship.\n\n"
        "Coordinate public meetings across municipalities.\n\n"
        "Knowledge, Skills and Abilities:\nKnowledge of local water policy.\n"
        "Minimum Qualifications:\nBachelor's degree in civil engineering.\n"
        "Three years of related experience.\n"
        "An equivalent combination of education, training, and experience may be considered.\n"
    )
    p, spans = parse(text)
    assert [r.kind for r in p.requirements] == ["responsibility", "responsibility", "required", "required"]
    assert [x["status"] for x in spans].count("unresolved") == 1
    g, = qualification_routes(text, p)
    assert g["operator"] == "standard_or_employer_discretion" and g["state"] == "not_evaluated"
    assert g["standard_requirement_ids"] == [r.id for r in p.requirements[2:]]
    assert all(text[x["start"]:x["end"]] == x["quote"] for x in [*g["standard"], g["discretionary"]])


def test_nonprofit_duties_and_tenure_preference_split():
    text = (
        "Specific responsibilities include:\n### Data Management\n- Maintain client records in Salesforce.\n"
        "### Payment and Expense Management\n- Reconcile monthly expenses.\n"
        "### Qualifications\n- 2-3 years of professional experience, preferably in records management.\n"
        "- Salesforce or a comparable CRM is a plus.\n### Ideal Attributes\n- Reliable follow-through.\n"
    )
    p, spans = parse(text)
    assert [(r.kind, r.quote) for r in p.requirements] == [
        ("responsibility", "Maintain client records in Salesforce."),
        ("responsibility", "Reconcile monthly expenses."),
        ("required", "2-3 years of professional experience"),
        ("preferred", "preferably in records management."),
        ("preferred", "Salesforce or a comparable CRM is a plus."),
    ]
    assert [x["source_kind"] for x in spans if x["status"] == "retained_context"] == ["aspirational"]


def candidate_fixture(tmp_path, approved=False):
    c = load(Candidate, FIXTURE / "candidate.json")
    base = (FIXTURE / "attestation.txt").read_text(encoding="utf-8").strip().splitlines()
    url = "https://example.org/work/fictional-tool"
    records = [
        ("build", "project", "Community Reporting Tool", url, "Created a simple reporting dashboard for sample data."),
        ("garden", "community", "Fictional Seed Garden", None, "Created a printed guide to saving seeds."),
    ]
    topics, evidence = list(c.roles), list(c.evidence)
    registry_data = json.loads((FIXTURE / "evidence-registry.json").read_bytes())
    for id_, kind, title, href, claim in records:
        base.extend([title + (f" <{href}>" if href else ""), claim])
        record = WorkSample(id=id_, kind=kind, title=title, url=href,
                            source_id=c.sources[0].id, locator=f"line {len(base)-1}")
        item = Evidence(
            id=f"claim-{id_}", role_id=id_, claim=claim, direct_support=("reporting dashboard",),
            source_id=c.sources[0].id, locator=f"line {len(base)}",
            status="approved" if approved else "review", allowed_uses=("resume" if approved else "reference",),
        )
        topics.append(record)
        evidence.append(item)
        for collection, fact in (("roles", record), ("evidence", item)):
            registry_data[collection][fact.id] = {
                "version": object_version(fact), "status": "approved", "actor": "Fictional tester",
                "reviewed_at": "2026-01-01T12:00:00Z",
            }
    raw = ("\n".join(base) + "\n").encode()
    (tmp_path / "attestation.txt").write_bytes(raw)
    c = Candidate.model_validate({**c.model_dump(), "sources": [{"id": c.sources[0].id, "sha256": digest(raw)}],
                                  "roles": topics, "evidence": evidence})
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_bytes(encoded(c))
    registry_path = tmp_path / "registry.json"
    registry_path.write_bytes(encoded(registry_data))
    job = tmp_path / "job.txt"
    job.write_text("Fictional organization supports operations analysts. The job is a test opening.\n"
                   "Required Qualifications:\n- Built audit dashboards.\n"
                   "Responsibilities:\n- Create a reporting dashboard.\n", encoding="utf-8")
    return c, candidate_path, registry_path, job, url


def test_private_draft_links_and_order_without_promoting_review_evidence(tmp_path):
    if not default_font().is_file() or not all(find_spec(x) for x in ("docx", "pypdf", "reportlab")):
        pytest.skip("document export dependencies unavailable")
    from docx import Document
    from pypdf import PdfReader
    c, cp, _, job, url = candidate_fixture(tmp_path)
    build = create_build(tmp_path / "runs", cp, FIXTURE / "identity.json", job, "Fictional analyst",
                         "Fictional organization", Request(formats=("pdf", "docx")))
    profile_path = build / "job-profile.json"
    profile = load(JobProfile, profile_path)
    suggestions = evidence_suggestions(profile, c)
    assert any(x["state"] == "review_suggestion_only" and
               "claim-build" in {v["evidence_id"] for v in x["candidates"]} for x in suggestions)
    assert not any("claim-build" in x.evidence_ids for x in assess(profile, c).rows)
    selection = tmp_path / "selection.json"
    selection.write_bytes(encoded({"evidence_ids": ["claim-build", "claim-garden", "dashboard"],
                                   "sources": {c.sources[0].id: "attestation.txt"}}))
    out = tmp_path / "candidate-review"
    result = review_draft(build, profile_path, cp, selection, out)
    assert (result["state"], result["pdf_pages"]) == ("private_review_draft", 1)
    assert result["template_version"].endswith("+selected-work")
    pdf = PdfReader(out / "resume.pdf")
    doc = Document(out / "resume.docx")
    txt = (out / "resume.txt").read_text(encoding="utf-8")
    assert txt.index("Selected Projects") < txt.index("Community Work") < txt.index("Experience")
    assert url in txt
    assert any(item.get_object().get("/A", {}).get("/URI") == url for p in pdf.pages for item in p.get("/Annots", []))
    assert any(r.is_external and r.target_ref == url for r in doc.part.rels.values())
    assert not any((build / name).exists() for name in ("job-review", "preview", "release"))
    assert build_status(build)["state"] == "needs_job_review"


def test_project_approval_is_required_and_replay_preserves_project_sections(tmp_path):
    c, cp, registry, job, url = candidate_fixture(tmp_path, approved=True)
    build = create_build(tmp_path / "runs", cp, FIXTURE / "identity.json", job, "Fictional Analyst", "Fictional org",
                         Request(formats=("txt", "json")), registry)
    profile = load(JobProfile, build / "job-profile.json")
    approve_job(build, "Fictional reviewer", digest(encoded(profile)))
    tag = preview(build, [], None, included_evidence_ids=("claim-garden", "claim-build"))
    raw = json.loads(registry.read_bytes())
    record_version = raw["roles"]["build"]["version"]
    raw["roles"]["build"]["version"] = digest(b"other link")
    registry.write_bytes(encoded(raw))
    with pytest.raises(ValueError, match="approved version"):
        release(build, "Fictional reviewer", tag, False, None)
    raw["roles"]["build"]["version"] = record_version
    registry.write_bytes(encoded(raw))
    dest = release(build, "Fictional reviewer", tag, False, None)
    txt = (dest / "application" / "resume.txt").read_text(encoding="utf-8")
    assert txt.index("Community Work") < txt.index("Selected Projects") < txt.index("Experience")
    assert url in txt
    assert verify_release(build)["canonical_replay"] == "verified"
    assert not subject_matches_excerpt(c.roles[-2], "Community Reporting Tool " + url + "-other")


@pytest.mark.parametrize("url", ["file:///C:/project", "https://ada:secret@example.org/work", "https://127.0.0.1/a",
                                 "https://intranet.local/work", "https://example.org:1337/p", "javascript:alert(1)"])
def test_project_links_do_not_accept_local_files_credentials_or_private_urls(url):
    with pytest.raises(ValueError, match="HTTPS URL"):
        WorkSample(id="test", kind="project", title="Fictional test", source_id="fixture", locator="line 1", url=url)

def test_project_cannot_prove_professional_tenure_by_itself(tmp_path):
    candidate, *_ = candidate_fixture(tmp_path, approved=True)
    quote = "Three years of professional experience in reporting."
    p, _ = parse("Hard gates:\n- " + quote + "\n")
    gate, = p.requirements
    evidence = candidate.evidence[-2]
    evidence = evidence.model_copy(update={"direct_support": (gate.concept,)})
    candidate = candidate.model_copy(update={"evidence": (*candidate.evidence[:-2], evidence, candidate.evidence[-1])})
    disposition = EligibilityDisposition(
        requirement_id=gate.id, outcome="met", reviewed_by="Fictional reviewer", reviewed_at="2026-01-02T00:00:00Z",
        rationale="Fictional gate check", basis="approved_evidence", basis_reference=evidence.id,
    )
    review = EligibilityReview(job_profile_sha256=digest(encoded(p)), dispositions=(disposition,))
    with pytest.raises(ValueError, match="work sample alone"):
        check_eligibility(p, candidate, assess(p, candidate), review, {"evidence_ids": [evidence.id]})
