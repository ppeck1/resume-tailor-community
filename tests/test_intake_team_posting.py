"""Regression for the structure of a fictional nursing posting."""
from resume_tailor.contracts import JobProfile
from resume_tailor.intake import analyze, findings
from resume_tailor.pipeline import digest


def test_team_qualifications_and_plus_keep_exact_spans():
    text = (
        "Fictional Horizon Health\nRemote Utilization Nurse\n\n"
        "What You’ll Do:\n* Coordinate clinical review and discharge planning.\n"
        "What You’ll Bring to the Team:\n"
        "* 3+ years of clinical nursing experience.\n"
        "* Active, unrestricted RN license in your state of residence.\n"
        "* Familiarity with a regional clinical workflow.\n"
        "A plus if you have:\n"
        "* Utilization Management or Case Management certification.\n"
        "Where You’ll Work: This is a fully remote position.\n"
        "* Location: You must be based in the United States.\n"
        "Schedule: Full-time, Monday through Friday.\n"
        "* Eastern: 9:30 a.m. to 6 p.m.\n"
    )
    rows, clauses = analyze(text)
    assert [(row.kind, row.quote) for row in rows] == [
        ("responsibility", "Coordinate clinical review and discharge planning."),
        ("required", "3+ years of clinical nursing experience."),
        ("hard_gate", "Active, unrestricted RN license in your state of residence."),
        ("preferred", "Utilization Management or Case Management certification."),
    ]
    assert all(text[row.start:row.end] == row.quote for row in (*rows, *clauses))
    profile = JobProfile(title="Remote Utilization Nurse", employer="Fictional Horizon Health",
                         snapshot_sha256=digest(text.encode()), requirements=rows)
    audit = findings(text, profile)
    assert any(row["status"] == "retained_context" and row["quote"] == "This is a fully remote position."
               for row in audit)
    unknown = [row for row in audit if row["status"] == "unresolved"]
    assert {row["quote"] for row in unknown} == {
        "Familiarity with a regional clinical workflow.",
        "Location: You must be based in the United States.",
        "Schedule: Full-time, Monday through Friday.",
        "Eastern: 9:30 a.m. to 6 p.m.",
    }



def test_inline_work_location_condition_is_left_for_review():
    text = "Where You'll Work: You must be based in the United States.\n"
    requirements, clauses = analyze(text)
    assert not requirements
    assert len(clauses) == 1
    clause = clauses[0]
    assert clause.issue == "condition_outside_qualification_section"
    assert text[clause.start:clause.end] == "You must be based in the United States."
