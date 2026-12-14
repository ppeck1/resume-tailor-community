"""Regression tests for source-bound choice and federal intake routing."""
from pathlib import Path

import pytest

from resume_tailor.cli import build_status
from resume_tailor.contracts import Candidate, Credential, EligibilityDisposition, EligibilityReview, JobProfile, Request
from resume_tailor.intake import analyze, findings, review_groups
from resume_tailor.pipeline import approve_job, assess, check_eligibility, create_build, digest, encoded, load, preview, release, revise
from resume_tailor.qualification import education_alternatives, federal_reasons
from resume_tailor.review_draft import review_draft

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"


def profile_for(text):
    p, _ = analyze(text)
    return JobProfile(title="Fictional analyst", employer="Fictional employer", snapshot_sha256=digest(text.encode()),
                      requirements=p)


def test_one_source_bound_alternative_can_pass_without_the_other():
    text = "Required qualifications:\n- Bachelor's degree or four years of equivalent experience.\n"
    profile = profile_for(text)
    gate = profile.requirements[0]
    assert gate.kind == "hard_gate"
    degree, experience = education_alternatives(gate.quote, gate.start)
    assert [degree.kind, experience.kind] == ["education", "experience"]
    assert all(text[b.start:b.end] == b.quote for b in (degree, experience))
    cand = load(Candidate, FIXTURE / "candidate.json")
    claim = cand.evidence[0]
    cand = cand.model_copy(update={"evidence": (
        claim.model_copy(update={"direct_support": (experience.proof_concept,)}), *cand.evidence[1:],
    )})
    stamp = {"evidence_ids": [claim.id]}

    def check(pick, basis="approved_evidence", ref=claim.id):
        disposition = EligibilityDisposition(
            requirement_id=gate.id, basis=basis, basis_reference=ref, alternative_id=pick,
            outcome="met", reviewed_by="Fictional reviewer", reviewed_at="2026-01-02T00:00:00Z",
            rationale="Fictional evidence confirms this path only.",
        )
        review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
        return check_eligibility(profile, cand, assess(profile, cand), review, stamp)

    assert check(experience.id) == ()
    with pytest.raises(ValueError, match="explicit supported alternative"):
        check(None)
    with pytest.raises(ValueError, match="outside the approved posting span"):
        check("branch-from-different-posting")
    with pytest.raises(ValueError, match="typed approved education"):
        check(degree.id)
    with pytest.raises(ValueError, match="registry-approved evidence"):
        check(experience.id, "candidate_attestation", "Unverified attestation")


def test_compound_branches_stay_manual_and_a_split_does_not_drop_the_or():
    text = ("Required qualifications:\n- Requires AS in nursing and two years of acute care experience; "
            "or any combination of education and experience which provides equivalent background.\n")
    profile = profile_for(text)
    gate = profile.requirements[0]
    paths = education_alternatives(gate.quote, gate.start)
    assert [p.kind for p in paths] == ["manual_compound", "manual_compound"]
    assert findings(text, profile)[0]["status"] == "mapped"
    split = gate.model_copy(update={"quote": paths[0].quote, "end": paths[0].end})
    assert findings(text, profile.model_copy(update={"requirements": (split,)}))[0]["status"] == "unresolved"
    cand = load(Candidate, FIXTURE / "candidate.json")
    disposition = EligibilityDisposition(
        requirement_id=gate.id, basis="approved_evidence", basis_reference="dashboard",
        alternative_id=paths[0].id, outcome="met", reviewed_by="Fictional reviewer",
        reviewed_at="2026-01-02T00:00:00Z", rationale="Fictional example.",
    )
    review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
    with pytest.raises(ValueError, match="compound alternative remains manual"):
        check_eligibility(profile, cand, assess(profile, cand), review, {"evidence_ids": ["dashboard"]})
    assert not education_alternatives("Bachelor's degree in chemistry or physics")
    assert not education_alternatives("Comfort with SQL or Python")


def test_grouped_sections_preserve_spans_and_only_same_section_duplicates_reuse_review():
    text = ("Required qualifications:\n- Built audit dashboards.\n- Built audit dashboards.\n"
            "Qualifications:\n* Advanced incident tracking.\n* Report accessibility.\n"
            "Skills & Competencies:\n1. Project Management\n* Staffing handoffs.\n")
    profile = profile_for(text)
    partial = profile.model_copy(update={"requirements": (profile.requirements[0],)})
    spans = findings(text, partial)
    assert [span["status"] for span in spans[:2]] == ["mapped", "mapped_duplicate"]
    assert spans[1]["mapped_to"] == spans[0]["id"]
    open_spans = [span for span in spans if span["status"] == "unresolved"]
    assert len(open_spans) == 3
    groups = review_groups(open_spans)
    assert [(g["label"], len(g["members"])) for g in groups] == [("Qualifications", 2), ("Project Management", 1)]
    assert {m for g in groups for m in g["members"]} == {span["id"] for span in open_spans}
    assert all(text[span["start"]:span["end"]] == span["quote"] for span in spans)


def test_federal_route_blocks_private_sector_stages_and_accepts_explicit_routing(tmp_path):
    text = ("Fictional Federal announcement for time-in-grade evaluation. The role is in the federal service.\n"
            "Required qualifications:\n- One year of specialized experience at GS-09.\n- Built audit dashboards.\n")
    path = tmp_path / "posting.txt"
    path.write_text(text, encoding="utf-8")
    args = (tmp_path / "runs", FIXTURE / "candidate.json", FIXTURE / "identity.json", path,
            "Fictional analyst", "Fictional agency")
    build = create_build(*args, Request(formats=("txt",)), FIXTURE / "evidence-registry.json")
    result = build_status(build)
    assert result["state"] == "needs_federal_review" and result["policy_route"] == "federal_manual"
    assert result["federal_reasons"] == ["federal_grade_and_selection_rules"]
    assert build_status(revise(build))["state"] == "needs_federal_review"
    calls = [
        lambda: approve_job(build, "Fictional reviewer", result["job_profile_sha256"]),
        lambda: preview(build, [], None),
        lambda: release(build, "Fictional reviewer", "irrelevant", False, None),
        lambda: review_draft(build, path, path, path, tmp_path / "draft-copy"),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="federal posting requires manual review"):
            call()
    assert not any((build / stage).exists() for stage in ("job-review", "preview", "release"))
    assert not federal_reasons("Supports government partners in addition to commercial customers.", "private_sector_general")
    path.write_text(text.replace("GS-09", "the relevant grade"), encoding="utf-8")
    explicit = create_build(*args, Request(formats=("txt",), profile="federal_manual"))
    assert build_status(explicit)["federal_reasons"] == ["operator_selected_federal"]


def test_education_path_checks_field_and_does_not_require_experience():
    from resume_tailor.contracts import Credential

    text = "Required qualifications:\n- Bachelor's degree in chemistry or relevant professional experience.\n"
    profile = profile_for(text)
    gate = profile.requirements[0]
    branch, _ = education_alternatives(gate.quote, gate.start)
    cand = load(Candidate, FIXTURE / "candidate.json")
    extra = tuple(
        Credential(id=key, kind="education", source_id=cand.sources[0].id, locator="line 1",
                   status="approved", allowed_uses=("resume",), text=label)
        for key, label in (("right", "Bachelor's degree in chemistry"), ("wrong", "Bachelor's degree in fine art"))
    )
    cand = cand.model_copy(update={"credentials": extra})

    def check(ref):
        disposition = EligibilityDisposition(
            requirement_id=gate.id, outcome="met", reviewed_by="Fictional reviewer",
            reviewed_at="2026-01-02T00:00:00Z", rationale="Fictional degree evidence.",
            basis="approved_credential", basis_reference=ref, alternative_id=branch.id,
        )
        review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
        return check_eligibility(profile, cand, assess(profile, cand), review, {"credential_ids": ["right", "wrong"]})

    assert check("right") == ()
    with pytest.raises(ValueError, match="does not match"):
        check("wrong")


def test_guarded_release_accepts_fictional_experience_route_with_no_degree(tmp_path):
    import json
    from shutil import copyfile
    from resume_tailor.registry import object_version

    job = tmp_path / "posting.txt"
    job.write_text(
        "Fictional posting to test an alternative qualification on the full release path.\n"
        "Required qualifications:\n- Built audit dashboards.\n"
        "- Bachelor's degree or experience building audit dashboards.\n",
        encoding="utf-8",
    )
    cand = load(Candidate, FIXTURE / "candidate.json")
    old = cand.evidence[0]
    evidence = old.model_copy(update={"direct_support": (*old.direct_support, "experience building audit dashboards")})
    cand = cand.model_copy(update={"evidence": (evidence, *cand.evidence[1:])})
    candidate = tmp_path / "candidate.json"
    candidate.write_bytes(encoded(cand))
    registry_data = json.loads((FIXTURE / "evidence-registry.json").read_bytes())
    registry_data["evidence"]["dashboard"]["version"] = object_version(evidence)
    registry = tmp_path / "evidence-registry.json"
    registry.write_bytes(encoded(registry_data))
    copyfile(FIXTURE / "attestation.txt", tmp_path / "attestation.txt")
    build = create_build(tmp_path / "runs", candidate, FIXTURE / "identity.json",
                         job, "Fictional analyst", "Fictional organization", Request(formats=("txt",)), registry)
    profile = load(JobProfile, build / "job-profile.json")
    approve_job(build, "Fictional reviewer", digest(encoded(profile)))
    assert not build_status(build)["intake_spans"]
    gate = next(item for item in profile.requirements if item.kind == "hard_gate")
    _, branch = education_alternatives(gate.quote, gate.start)
    disposition = EligibilityDisposition(
        requirement_id=gate.id, outcome="met", reviewed_by="Fictional reviewer",
        reviewed_at="2026-01-02T00:00:00Z", rationale="Fictional audit dashboard experience.",
        basis="approved_evidence", basis_reference="dashboard", alternative_id=branch.id,
    )
    review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=(disposition,))
    file = tmp_path / "disposition.json"
    file.write_bytes(encoded(review))
    tag = preview(build, [], None, file)
    released = release(build, "Fictional reviewer", tag, False, None)
    resume = (released / "application" / "resume.txt").read_text(encoding="utf-8")
    assert "Built audit dashboards" in resume
    assert "Bachelor" not in resume


def test_mixed_credential_options_keep_the_associate_rn_span_and_compound_routes():
    quote = "Associates RN, RHIA/RHIT, or Bachelor's degree with experience in coding - Required"
    routes = education_alternatives(quote, 7)
    assert [route.quote for route in routes] == [
        "Associates RN", "RHIA/RHIT", "Bachelor's degree with experience in coding - Required",
    ]
    assert [route.kind for route in routes] == ["education", "manual_compound", "manual_compound"]
    assert routes[0].proof_concept == "ADN"
    assert routes[0].requires_rn_license
    assert all(quote[route.start - 7:route.end - 7] == route.quote for route in routes)
    assert education_alternatives("Associate’s RN with CCS, or Bachelor's degree.")[0].kind == "manual_compound"
    final = education_alternatives("Bachelor's degree or Associates RN - Required")[-1]
    assert final.quote == "Associates RN - Required" and final.requires_rn_license and final.kind == "education"


def test_associate_rn_requires_nursing_degree_and_separately_reviewed_rn_license():
    profile = profile_for(
        "Required qualifications:\n"
        "- Associates RN, RHIA/RHIT, or Bachelor's degree with experience in coding - Required\n"
        "- Current RN license required.\n"
        "Hard gates:\n"
        "- Example certification required after 2 years experience.\n"
    )
    education, licensure, certification = profile.requirements
    route = education_alternatives(education.quote, education.start)[0]
    candidate = load(Candidate, FIXTURE / "candidate.json")
    credentials = tuple(
        Credential(id=key, kind=kind, source_id=candidate.sources[0].id, locator="line 1",
                   status="approved", allowed_uses=("resume",), text=text)
        for key, kind, text in (
            ("adn", "education", "Associate Degree in Nursing, Fictional College"),
            ("adn-initials", "education", "ADN"),
            ("asn", "education", "ASN"),
            ("applied-nursing", "education", "A.A.S. in Nursing"),
            ("chemistry", "education", "Associate Degree in Chemistry, Fictional College"),
            ("rn", "licensure", "Current unrestricted registered nurse license"),
            ("rn-without-status", "licensure", "Registered nurse license"),
            ("lpn", "licensure", "Current licensed practical nurse license"),
        )
    )
    candidate = candidate.model_copy(update={"credentials": credentials})
    stamp = {"credential_ids": [credential.id for credential in credentials]}
    operator = {"reviewed_by": "Fictional reviewer", "reviewed_at": "2026-01-02T00:00:00Z",
                "rationale": "Reviewed the fictional requirement against the selected record."}
    degree = EligibilityDisposition(requirement_id=education.id, outcome="met", basis="approved_credential",
                                    basis_reference="adn", alternative_id=route.id, **operator)
    license_review = EligibilityDisposition(requirement_id=licensure.id, outcome="met", basis="approved_credential",
                                             basis_reference="rn", **operator)
    timing = EligibilityDisposition(requirement_id=certification.id, outcome="not_applicable",
                                     basis="reviewer_assessment", basis_reference="Fictional timing review", **operator)

    def check(*decisions):
        review = EligibilityReview(job_profile_sha256=digest(encoded(profile)), dispositions=decisions)
        return check_eligibility(profile, candidate, assess(profile, candidate), review, stamp)

    assert check(degree, license_review, timing) == ()
    for equivalent in ("adn-initials", "asn", "applied-nursing"):
        assert check(license_review, degree.model_copy(update={"basis_reference": equivalent}), timing) == ()
    assert check(degree, license_review) == (certification.id,)
    with pytest.raises(ValueError, match="separate RN license answer"):
        check(degree, timing)
    with pytest.raises(ValueError, match="does not match"):
        check(degree.model_copy(update={"basis_reference": "chemistry"}), license_review, timing)
    with pytest.raises(ValueError, match="does not match"):
        check(degree, license_review.model_copy(update={"basis_reference": "lpn"}), timing)
    with pytest.raises(ValueError, match="Verify its status and update the saved license record"):
        check(degree, license_review.model_copy(update={"basis_reference": "rn-without-status"}), timing)
