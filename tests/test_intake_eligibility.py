"""Tests for intake traceability and eligibility proof, using fictional records."""
from pathlib import Path

import pytest

from resume_tailor.cli import build_status
from resume_tailor.contracts import Candidate, EligibilityDisposition, EligibilityReview, JobProfile, Request, Requirement
from resume_tailor.eligibility import _matches_credential
from resume_tailor.intake import analyze
from resume_tailor.pipeline import approve_job, assess, check_eligibility, create_build, digest, encoded, load, preview, release, revise

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"


def test_missing_qualification_stays_open_after_approval_and_blocks_release(tmp_path):
    # The stock evidence still covers one ordinary requirement, so this is a real
    # draft and exercises the release boundary, not just an early no-content error.
    text = (
        "Fictional posting for an analyst supporting the operations division.\n"
        "Required qualifications:\n- Built audit dashboards.\n"
        "What you bring:\n- Familiarity with closed-loop handoff audits.\n"
    )
    job = tmp_path / "test-posting.txt"
    job.write_text(text, encoding="utf-8")
    build = create_build(tmp_path / "runs", FIXTURE / "candidate.json", FIXTURE / "identity.json",
                         job, "Fictional Analyst", "Fictional Office",
                         Request(formats=("txt",)), FIXTURE / "evidence-registry.json")
    p = load(JobProfile, build / "job-profile.json")
    before = build_status(build)
    assert len(before["intake_spans"]) == 1
    issue = before["intake_spans"][0]
    assert text[issue["start"]:issue["end"]] == issue["quote"]
    approve_job(build, "Fictional reviewer", digest(encoded(p)))
    assert build_status(build)["intake_spans"] == [issue]
    tag = preview(build, [], None)
    status = build_status(build)
    assert status["state"] == "draft_only"
    assert status["next_action"] == "human_resolve_job_intake"
    with pytest.raises(ValueError, match="Unresolved job intake spans"):
        release(build, "Fictional reviewer", tag, False, None)
    assert not (build / "release").exists()

    # A partial mapping does not quietly lose the rest of a material quote.
    child = revise(build, reopen_job=True)
    q = issue["quote"]
    extra = Requirement(id="handoffs", kind="preferred", quote=q, start=issue["start"],
                        end=issue["end"], concept="Handoff audits")
    mapped = p.model_copy(update={"requirements": (*p.requirements, extra)})
    profile_path = tmp_path / "mapped.json"
    short = extra.model_copy(update={"quote": q[:11], "end": issue["start"] + 11})
    partial = p.model_copy(update={"requirements": (*p.requirements, short)})
    profile_path.write_bytes(encoded(partial))
    approve_job(child, "Fictional reviewer", digest(encoded(partial)), profile_path)
    assert build_status(child)["intake_spans"] == [issue]

    resolved = revise(build, reopen_job=True)
    profile_path.write_bytes(encoded(mapped))
    approve_job(resolved, "Fictional reviewer", digest(encoded(mapped)), profile_path)
    assert not build_status(resolved)["intake_spans"]
    tag = preview(resolved, [], None)
    assert release(resolved, "Fictional reviewer", tag, False, None).is_dir()


def test_explicit_exclusion_pins_job_profile_and_carries_only_into_an_unchanged_revision(tmp_path):
    job = tmp_path / "posting.txt"
    job.write_text(
        "This is a fictional advertisement to test non-qualification prose in a copied employer listing.\n"
        "Required qualifications:\n- Built audit dashboards.\n"
        "What you bring:\n* Visit our booth during the weekend hiring fair.\n",
        encoding="utf-8",
    )
    build = create_build(tmp_path / "runs", FIXTURE / "candidate.json", FIXTURE / "identity.json", job,
                         "Fictional Analyst", "Fictional Office", Request(formats=("txt",)))
    p = load(JobProfile, build / "job-profile.json")
    span = build_status(build)["intake_spans"][0]["id"]
    path = tmp_path / "intake-review.json"
    audit = {"exclusions": {span: "Hiring fair advertisement; not a candidate qualification."}}
    path.write_bytes(encoded({**audit, "job_profile_sha256": digest(b"other profile")}))
    with pytest.raises(ValueError, match="different job profile"):
        approve_job(build, "Fictional reviewer", digest(encoded(p)), intake_review_path=path)
    path.write_bytes(encoded({**audit, "job_profile_sha256": digest(encoded(p))}))
    approve_job(build, "Fictional reviewer", digest(encoded(p)), intake_review_path=path)
    assert not build_status(build)["intake_spans"]
    assert not build_status(revise(build))["intake_spans"]
    assert build_status(revise(build, reopen_job=True))["intake_spans"]


def test_prose_and_preference_preserve_exact_source_and_alternatives():
    text = (
        "Minimum qualifications:\r\n"
        "Bachelor's degree or four years of equivalent experience.\r\n"
        "Current unrestricted California RN license required.\r\n"
        "Experience with an electronic health record is preferred but not required.\r\n"
    )
    proposals, clauses = analyze(text)
    assert [p.kind for p in proposals] == ["hard_gate", "hard_gate", "preferred"]
    assert all(text[p.start:p.end] == p.quote for p in proposals)
    assert not any(c.issue for c in clauses)


def test_credential_kind_subject_status_and_registry_binding():
    cand = load(Candidate, FIXTURE / "candidate.json")
    text = "Current unrestricted Ohio RN license required."
    qualifications, _ = analyze("Required qualifications:\n" + text)
    gate = qualifications[0]
    qualifications = (gate,)
    profile = JobProfile(title="Fictional RN", employer="Fictional Office", snapshot_sha256=digest(b"job"),
                         requirements=qualifications)
    common = dict(kind="licensure", source_id=cand.sources[0].id, locator="line 1",
                  status="approved", allowed_uses=["resume"])
    from resume_tailor.contracts import Credential
    candidates = (
        ("oh-rn", "Active, unrestricted Ohio registered nurse license"),
        ("ca-rn", "Active unrestricted California RN license"),
        ("oh-lpn", "Active unrestricted Ohio LPN license"),
        ("old-rn", "Expired Ohio RN license; previously active and unrestricted"),
        ("invalid-rn", "Not valid Ohio unrestricted RN license"),
        ("no-longer-rn", "No longer active Ohio unrestricted RN license"),
        ("unclear-rn", "Ohio multistate RN license"),
    )
    cand = cand.model_copy(update={"credentials": tuple(Credential(id=id_, text=t, **common) for id_, t in candidates)})
    stamp = {"credential_ids": [id_ for id_, _ in candidates], "evidence_ids": ["dashboard"]}
    coverage = assess(profile, cand)

    def run(basis, ref, approvals=stamp, outcome="met"):
        disposition = EligibilityDisposition(
            requirement_id=gate.id, basis=basis, basis_reference=ref, outcome=outcome,
            reviewed_by="Fictional reviewer", reviewed_at="2026-01-02T00:00:00Z",
            rationale="Fictional qualification proof.",
        )
        review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
        return check_eligibility(profile, cand, coverage, review, approvals)

    assert run("approved_credential", "oh-rn") == ()
    with pytest.raises(ValueError, match="typed approved licensure"):
        run("approved_evidence", "dashboard")
    with pytest.raises(ValueError, match="typed approved licensure"):
        run("candidate_attestation", "Fictional unverified statement")
    for credential in ("ca-rn", "oh-lpn", "old-rn", "invalid-rn", "no-longer-rn", "unclear-rn"):
        with pytest.raises(ValueError, match="subject or scope"):
            run("approved_credential", credential)
    with pytest.raises(ValueError, match="unavailable registry-approved credential"):
        run("approved_credential", "oh-rn", None)
    with pytest.raises(ValueError, match="explicit posting condition"):
        run("reviewer_assessment", "Fictional disposition", outcome="not_applicable")


@pytest.mark.parametrize("exemption", ("does not have to be Arizona", "need not be issued in AZ"))
def test_explicit_state_exemption_preserves_any_separate_state_requirement(exemption):
    record = "Active unrestricted Ohio RN license"
    gate = f"Current RN license ({exemption}) required."
    assert _matches_credential(gate, gate, record, "licensure")
    narrower_gate = f"Current RN license in Oregon ({exemption}) required."
    assert not _matches_credential(narrower_gate, narrower_gate, record, "licensure")


def test_generic_gate_binds_evidence_to_the_reviewed_concept():
    cand = load(Candidate, FIXTURE / "candidate.json")
    profile = JobProfile(
        title="Fictional Analyst", employer="Fictional Office", snapshot_sha256=digest(b"posting"),
        requirements=(Requirement(id="gate", kind="hard_gate", start=0, end=23, quote="Audit reporting evidence",
                                  concept="Built audit dashboards"),),
    )
    coverage = assess(profile, cand)

    def run(ref):
        disposition = EligibilityDisposition(
            requirement_id="gate", basis="approved_evidence", basis_reference=ref, outcome="met",
            reviewed_by="Fictional reviewer", reviewed_at="2026-01-02T00:00:00Z", rationale="Fictional evidence.",
        )
        review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
        return check_eligibility(profile, cand, coverage, review, {"evidence_ids": ["dashboard", "training"]})

    assert run("dashboard") == ()
    with pytest.raises(ValueError, match="different reviewed concept"):
        run("training")
