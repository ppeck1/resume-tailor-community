from pathlib import Path
import json
import os
from shutil import copyfile
from importlib.util import find_spec

import pytest

from resume_tailor.contracts import Request
from resume_tailor.pipeline import approve_job, create_build, digest, preview, release

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"
GAPS = ["req-3"]


def build_sample(tmp_path, formats=("txt", "json"), *, verified=True):
    registry = None
    if verified:
        registry = tmp_path / "evidence-registry.json"
        copyfile(FIXTURE / "evidence-registry.json", registry)
        copyfile(FIXTURE / "attestation.txt", tmp_path / "attestation.txt")
    return create_build(
        tmp_path, FIXTURE / "candidate.json", FIXTURE / "identity.json",
        FIXTURE / "job.txt", "Operations Analyst", "Example Health Cooperative",
        Request(formats=formats), registry,
    )


def review_sample(build):
    return approve_job(build, "Synthetic reviewer", digest((build / "job-profile.json").read_bytes()))


def eligibility_record(build, outcome="met"):
    record = {
        "job_profile_sha256": digest((build / "job-review" / "job-profile.json").read_bytes()),
        "dispositions": [{
            "requirement_id": "req-5", "outcome": outcome,
            "reviewed_by": "Fictional candidate reviewer", "reviewed_at": "2026-12-10T15:00:00Z",
            "rationale": "Synthetic evaluation for the example employer.",
            "basis": "candidate_attestation",
            "basis_reference": "Fictional candidate's express eligibility attestation for this job.",
        }],
    }
    path = build.parent / f"{build.name}-eligibility.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def preview_sample(build, accepted=None, outcome="met"):
    return preview(build, GAPS if accepted is None else accepted, None, eligibility_record(build, outcome))


def test_approval_and_truth_boundaries(tmp_path):
    build = build_sample(tmp_path)
    with pytest.raises(FileNotFoundError):
        preview(build, GAPS, None)
    coverage = review_sample(build)
    assert coverage.required_gaps == ("req-3",)
    assert coverage.hard_gates_to_review == ("req-5",)
    assert not coverage.rows[2].evidence_ids
    with pytest.raises(ValueError, match="only applies"):
        preview(build, ["req-5"], None)
    preview_hash = preview_sample(build)
    draft = (build / "preview" / "resume.txt").read_text(encoding="utf-8")
    assert "Built audit dashboards for four internal teams." in draft
    assert "Epic" not in draft
    assert not (build / "release").exists()
    with pytest.raises(ValueError, match="approval hash"):
        release(build, "Synthetic reviewer", "bad", False, None)
    output = release(build, "Synthetic reviewer", preview_hash, False, None)
    manifest = json.loads((output / "build-manifest.json").read_bytes())
    assert manifest["approved_preview_sha256"] == preview_hash
    for path, expected in manifest["artifact_hashes"].items():
        assert digest((output / path).read_bytes()) == expected


def test_job_span_and_hash_tampering(tmp_path):
    build = build_sample(tmp_path)
    with pytest.raises(ValueError, match="hash"):
        approve_job(build, "Synthetic reviewer", "wrong")
    corrected = tmp_path / "bad-profile.json"
    profile = json.loads((build / "job-profile.json").read_bytes())
    profile["requirements"][0]["start"] += 1
    corrected.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(ValueError, match="source span"):
        approve_job(build, "Synthetic reviewer", "wrong", corrected)
    assert not (build / "job-review").exists()


def test_tampered_preview_cannot_release(tmp_path):
    build = build_sample(tmp_path)
    review_sample(build)
    preview_hash = preview_sample(build)
    (build / "preview" / "resume.txt").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="preview changed"):
        release(build, "Synthetic reviewer", preview_hash, False, None)
    assert not (build / "release").exists()


@pytest.mark.skipif(
    not all(find_spec(mod) for mod in ("docx", "pypdf", "reportlab")),
    reason="documents extra not installed",
)
def test_document_exports_require_visual_attestation(tmp_path):
    build = build_sample(tmp_path, ("txt", "json", "docx", "pdf"))
    review_sample(build)
    preview_hash = preview_sample(build)
    with pytest.raises(ValueError, match="layout"):
        release(build, "Synthetic reviewer", preview_hash, False, None)
    with pytest.raises(ValueError, match="page count"):
        release(build, "Synthetic reviewer", preview_hash, True, 2)
    output = release(build, "Synthetic reviewer", preview_hash, True, 1)
    assert (output / "application" / "resume.docx").is_file()
    assert (output / "application" / "resume.pdf").is_file()


def test_pasted_prose_can_be_reviewed_manually(tmp_path):
    from resume_tailor.contracts import JobProfile
    from resume_tailor.pipeline import encoded

    job = tmp_path / "job.txt"
    quote = "Built audit dashboards."
    job.write_text(
        "Example Health Cooperative seeks an Operations Analyst to support a local process review team. " + quote,
        encoding="utf-8",
    )
    build = create_build(
        tmp_path / "output", FIXTURE / "candidate.json", FIXTURE / "identity.json",
        job, "Operations Analyst", "Example Health Cooperative", Request(formats=("txt",)),
    )
    draft = build / "job-profile.json"
    with pytest.raises(ValueError, match="source-linked requirement"):
        approve_job(build, "Synthetic reviewer", digest(draft.read_bytes()))
    correction = tmp_path / "corrected.json"
    profile = json.loads(draft.read_bytes())
    offset = job.read_text(encoding="utf-8").index(quote)
    profile["requirements"] = [{
        "id": "req-1", "kind": "required", "quote": quote,
        "start": offset, "end": offset + len(quote), "concept": quote.rstrip("."),
    }]
    correction.write_bytes(encoded(JobProfile.model_validate(profile)))
    coverage = approve_job(build, "Synthetic reviewer", digest(correction.read_bytes()), correction)
    assert coverage.rows[0].evidence_ids == ("dashboard",)
    assert not json.loads(draft.read_bytes())["requirements"]


def test_legacy_preview_cannot_authorize_release(tmp_path):
    build = build_sample(tmp_path, verified=False)
    review_sample(build)
    preview_hash = preview_sample(build)
    with pytest.raises(ValueError, match="lacks verified evidence approval"):
        release(build, "Synthetic reviewer", preview_hash, False, None)
    assert not (build / "release").exists()


@pytest.mark.parametrize("change", ["source", "role", "evidence", "identity"])
def test_evidence_changes_after_preview_block_release(tmp_path, change):
    build = build_sample(tmp_path)
    review_sample(build)
    preview_hash = preview_sample(build)
    if change == "source":
        (tmp_path / "attestation.txt").write_text("modified source", encoding="utf-8")
        expected = "candidate bundle hash"
    else:
        path = tmp_path / "evidence-registry.json"
        registry = json.loads(path.read_bytes())
        registry["revision"] += 1
        if change == "role":
            registry["roles"]["role-ops"]["status"] = "revoked"
        elif change == "evidence":
            registry["evidence"]["dashboard"]["status"] = "revoked"
        else:
            registry["identity"]["status"] = "revoked"
        path.write_text(json.dumps(registry), encoding="utf-8")
        expected = "active approval"
    with pytest.raises(ValueError, match=expected):
        release(build, "Synthetic reviewer", preview_hash, False, None)
    assert not (build / "release").exists()


def test_active_registry_cannot_authorize_an_incorrect_locator(tmp_path):
    from resume_tailor.contracts import Candidate
    from resume_tailor.registry import object_version

    bundle = json.loads((FIXTURE / "candidate.json").read_bytes())
    bundle["evidence"][0]["locator"] = "line 3"
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_text(json.dumps(bundle), encoding="utf-8")

    registry = json.loads((FIXTURE / "evidence-registry.json").read_bytes())
    candidate = Candidate.model_validate(bundle)
    registry["evidence"]["dashboard"]["version"] = object_version(candidate.evidence[0])
    registry_path = tmp_path / "evidence-registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    copyfile(FIXTURE / "attestation.txt", tmp_path / "attestation.txt")
    with pytest.raises(ValueError, match="claim is absent"):
        create_build(
            tmp_path / "output", candidate_path, FIXTURE / "identity.json", FIXTURE / "job.txt",
            "Operations Analyst", "Example Health Cooperative", Request(formats=("txt",)), registry_path,
        )


def test_registry_revision_changes_require_fresh_preview(tmp_path):
    build = build_sample(tmp_path)
    review_sample(build)
    preview_hash = preview_sample(build)
    path = tmp_path / "evidence-registry.json"
    registry = json.loads(path.read_bytes())
    registry["revision"] += 1
    path.write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(ValueError, match="registry changed after preview"):
        release(build, "Synthetic reviewer", preview_hash, False, None)


@pytest.mark.parametrize("outcome", ["unknown", "unmet"])
def test_unresolved_hard_gate_allows_only_private_preview(tmp_path, outcome):
    build = build_sample(tmp_path)
    review_sample(build)
    preview_hash = preview_sample(build, outcome=outcome)
    assert (build / "preview" / "resume.txt").is_file()
    with pytest.raises(ValueError, match="Unmet or unresolved hard gates: req-5"):
        release(build, "Synthetic reviewer", preview_hash, False, None, GAPS)
    assert not (build / "release").exists()


def test_required_acknowledgment_may_follow_preview(tmp_path):
    build = build_sample(tmp_path)
    review_sample(build)
    preview_hash = preview_sample(build, accepted=[])
    with pytest.raises(ValueError, match="acknowledge these required gaps or omissions: req-3"):
        release(build, "Synthetic reviewer", preview_hash, False, None)
    result = release(build, "Synthetic reviewer", preview_hash, False, None, GAPS)
    manifest = json.loads((result / "build-manifest.json").read_bytes())
    assert manifest["required_gap_acknowledgments"] == {"req-3": "Synthetic reviewer"}


def test_coverage_reports_a_required_match_omitted_from_draft(tmp_path):
    from resume_tailor.contracts import JobProfile
    from resume_tailor.pipeline import final_coverage, load

    build = build_sample(tmp_path)
    assessment = review_sample(build)
    profile = load(JobProfile, build / "job-review" / "job-profile.json")
    actual = final_coverage(profile, assessment, ["req-1"])
    assert actual.required_gaps == ("req-3",)
    assert actual.required_omissions == ("req-2",)
    assert actual.preferred_omissions == ("req-4",)


def test_eligibility_review_is_bound_to_the_approved_job(tmp_path):
    build = build_sample(tmp_path)
    review_sample(build)
    record_path = eligibility_record(build)
    record = json.loads(record_path.read_bytes())
    record["job_profile_sha256"] = "sha256:" + "0" * 64
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="different job profile"):
        preview(build, [], None, record_path)


def test_revision_retains_unchanged_job_approval_and_keeps_parent(tmp_path):
    from resume_tailor.pipeline import revise

    original = build_sample(tmp_path)
    review_sample(original)
    previous_approval = (original / "job-review" / "approval.json").read_bytes()
    child = revise(original, page_limit=2)
    assert child != original
    assert (child / "job-review" / "approval.json").read_bytes() == previous_approval
    assert (original / "job-review" / "approval.json").read_bytes() == previous_approval
    request = json.loads((child / "request.json").read_bytes())
    assert request["parent"]["build_id"] == original.name
    assert request["page_limit"] == 2
    assert not (child / "preview").exists()


def test_reopened_job_review_does_not_carry_prior_approval(tmp_path):
    from resume_tailor.pipeline import revise

    original = build_sample(tmp_path)
    review_sample(original)
    child = revise(original, reopen_job=True)
    assert not (child / "job-review").exists()
    assert (original / "job-review").is_dir()


def test_failed_publication_retries_and_only_one_concurrent_release_wins(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from resume_tailor import pipeline

    build = build_sample(tmp_path)
    review_sample(build)
    approved = preview_sample(build)
    write = pipeline.write_json

    def fail_manifest(path, data):
        if path.name == "build-manifest.json":
            raise OSError("simulated publication interruption")
        return write(path, data)

    monkeypatch.setattr(pipeline, "write_json", fail_manifest)
    with pytest.raises(OSError, match="interruption"):
        release(build, "Synthetic reviewer", approved, False, None)
    assert not (build / "release").exists()
    assert not list(build.glob(".staging-*"))
    monkeypatch.setattr(pipeline, "write_json", write)

    def publish():
        try:
            return release(build, "Synthetic reviewer", approved, False, None)
        except (FileExistsError, PermissionError, ValueError) as error:
            if not (build / "release").is_dir():
                raise error
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: publish(), range(2)))
    assert results.count(build / "release") == 1
    assert not list(build.glob(".staging-*"))
    assert pipeline.verify_release(build)["artifact_integrity"] == "verified"


def test_retained_replay_and_artifact_integrity_are_independent(tmp_path):
    from resume_tailor.pipeline import verify_release

    build = build_sample(tmp_path)
    review_sample(build)
    approved = preview_sample(build)
    output = release(build, "Synthetic reviewer", approved, False, None)
    report = verify_release(build)
    assert report["canonical_replay"] == "verified"
    assert report["current_evidence_sources"] == "verified"
    (build / "job-source.txt").unlink()
    report = verify_release(build)
    assert report["artifact_integrity"] == "verified"
    assert report["canonical_replay"] == "partial"
    assert report["missing_replay_material"] == ["job-source.txt"]
    (output / "application" / "resume.txt").write_text("tampered", encoding="utf-8")
    assert verify_release(build)["artifact_integrity"] == "failed"


@pytest.mark.skipif(os.name != "nt", reason="Windows registry write-sharing semantics")
def test_windows_registry_guard_blocks_replacement_during_release(tmp_path):
    from resume_tailor.registry import freeze_registry

    registry = tmp_path / "registry.json"
    registry.write_text("original", encoding="utf-8")
    replacement = tmp_path / "new.json"
    replacement.write_text("replacement", encoding="utf-8")
    with freeze_registry(registry):
        assert registry.read_text(encoding="utf-8") == "original"
        with pytest.raises(PermissionError):
            replacement.replace(registry)
    replacement.replace(registry)
    assert registry.read_text(encoding="utf-8") == "replacement"


def test_templates_changed_since_preview_invalidate_release(tmp_path, monkeypatch):
    from resume_tailor import pipeline

    build = build_sample(tmp_path)
    review_sample(build)
    approved = preview_sample(build)
    monkeypatch.setattr(pipeline, "TEMPLATE_VERSION", "single_column@changed")
    with pytest.raises(ValueError, match="policy or template changed"):
        release(build, "Synthetic reviewer", approved, False, None)


def test_role_dates_keep_their_reported_precision():
    from resume_tailor.contracts import Role
    from pydantic import ValidationError

    fields = {"id": "role", "organization": "Fictional company", "official_title": "Example role",
              "source_id": "source", "locator": "line 1"}
    role = Role(start_date="2022-06", end_date="2022", **fields)
    assert role.model_dump(mode="json")["start_date"] == "2022-06"
    assert role.model_dump(mode="json")["end_date"] == "2022"
    with pytest.raises(ValidationError):
        Role(start_date="2023-02-29", **fields)
    with pytest.raises(ValidationError):
        Role(start_date="2023-01", end_date="2022", **fields)



def test_qualification_heading_variants_preserve_source_spans():
    from resume_tailor.pipeline import scan_requirements

    text = (
        "### Minimum Qualifications and Requirements:\r\n"
        "- Current registered nurse license\r\n"
        "**Preferred Qualifications and Experience:**\r\n"
        "1. Spreadsheet reporting\r\n"
        "Special prerequisites for this opening:\r\n"
        "- Something the operator must classify\r\n"
        "You should get in touch if you:\r\n"
        "- Hold a current compact license (required).\r\n"
        "- Have spreadsheet experience (preferred).\r\n"
    )
    requirements, unread_section = scan_requirements(text)
    assert unread_section
    assert [(item.kind, item.quote) for item in requirements] == [
        ("hard_gate", "Current registered nurse license"),
        ("preferred", "Spreadsheet reporting"),
        ("hard_gate", "Hold a current compact license (required)."),
        ("preferred", "Have spreadsheet experience (preferred)."),
    ]
    assert all(text[item.start:item.end] == item.quote for item in requirements)


def test_credentials_require_independent_approval_and_replay(tmp_path):
    from resume_tailor.contracts import Candidate
    from resume_tailor.pipeline import default_font, verify_release
    from resume_tailor.registry import object_version

    formats = ("txt", "json")
    if default_font().is_file() and all(find_spec(name) for name in ("docx", "pypdf", "reportlab")):
        formats += ("pdf", "docx")

    copyfile(FIXTURE / "attestation.txt", tmp_path / "attestation.txt")
    source = tmp_path / "credentials.txt"
    source.write_text(
        "Registered Nurse (RN), multistate compact license\n"
        "Bachelor of Science in Nursing, Example University\n"
        "Internal identifier EXAMPLE-123\n",
        encoding="utf-8",
    )
    candidate = json.loads((FIXTURE / "candidate.json").read_bytes())
    candidate["sources"].append({"id": "credential-source", "sha256": digest(source.read_bytes())})
    candidate["credentials"] = [
        {
            "id": label,
            "kind": kind,
            "text": line,
            "source_id": "credential-source",
            "locator": f"line {index}",
            "status": status,
            "allowed_uses": ["resume"],
        }
        for index, (label, kind, status, line) in enumerate(zip(
            ["rn", "degree", "private-id"],
            ["licensure", "education", "licensure"],
            ["approved", "approved", "review"],
            source.read_text(encoding="utf-8").splitlines(),
            strict=True,
        ), 1)
    ]
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_text(json.dumps(candidate), encoding="utf-8")

    registry = json.loads((FIXTURE / "evidence-registry.json").read_bytes())
    registry["sources"]["credential-source"] = {"path": source.name, "kind": "retained_text"}
    registry["credentials"] = {
        item.id: {**registry["identity"], "version": object_version(item)}
        for item in Candidate.model_validate(candidate).credentials if item.status == "approved"
    }
    registry_path = tmp_path / "evidence-registry.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")

    def stage(registry_file):
        return create_build(
            tmp_path, candidate_path, FIXTURE / "identity.json", FIXTURE / "job.txt",
            "Operations Analyst", "Example Health Cooperative",
            Request(formats=formats), registry_file,
        )

    draft_only = stage(None)
    review_sample(draft_only)
    preview_sample(draft_only)
    assert "Licensure" not in (draft_only / "preview" / "resume.txt").read_text(encoding="utf-8")

    build = stage(registry_path)
    review_sample(build)
    preview_sha = preview_sample(build)
    draft = build / "preview"
    lines = (draft / "resume.txt").read_text(encoding="utf-8").splitlines()
    first = lines.index("Licensure")
    assert lines[first:first + 5] == [
        "Licensure", "Registered Nurse (RN), multistate compact license",
        "Education", "Bachelor of Science in Nursing, Example University", "Experience",
    ]
    assert all("EXAMPLE-123" not in line for line in lines)
    if "docx" in formats:
        from docx import Document
        from pypdf import PdfReader
        from resume_tailor.contracts import ResumeContent
        from resume_tailor.render import presentation_rows, verify_docx, verify_pdf

        content = ResumeContent.model_validate_json((draft / "resume-content.json").read_bytes())
        rows = presentation_rows(content)
        verify_docx(rows, draft / "resume.docx")
        verify_pdf(rows, draft / "resume.pdf", 2)
        docx_text = [para.text for para in Document(draft / "resume.docx").paragraphs]
        start = docx_text.index("Licensure")
        assert docx_text[start:start + 5] == lines[first:first + 5]
        assert all("EXAMPLE-123" not in line for line in docx_text)
        pdf_text = " ".join(page.extract_text() for page in PdfReader(draft / "resume.pdf").pages)
        assert pdf_text.index("Licensure") < pdf_text.index("Education") < pdf_text.index("Experience")
        assert "EXAMPLE-123" not in pdf_text

    release(build, "Fictional reviewer", preview_sha, "pdf" in formats, 1 if "docx" in formats else None)
    assert verify_release(build)["canonical_replay"] == "verified"

    registry["credentials"]["rn"]["status"] = "revoked"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(ValueError, match="credential rn lacks active approval"):
        stage(registry_path)
    assert verify_release(build)["current_evidence_sources"] == "unavailable_or_superseded"
    assert verify_release(build)["canonical_replay"] == "verified"



def test_explicit_approved_evidence_is_included_and_replays(tmp_path):
    from resume_tailor.contracts import JobProfile
    from resume_tailor.pipeline import encoded, verify_release

    build = build_sample(tmp_path)
    proposal = json.loads((build / "job-profile.json").read_bytes())
    for requirement in proposal["requirements"]:
        if requirement["id"] == "req-4":
            requirement["concept"] = "Facilitated onboarding instruction"
    curated = tmp_path / "curated.json"
    curated.write_bytes(encoded(JobProfile.model_validate(proposal)))
    approve_job(build, "Fictional reviewer", digest(curated.read_bytes()), curated)
    with pytest.raises(ValueError, match="unavailable for resume use"):
        preview(build, GAPS, None, eligibility_record(build), included_evidence_ids=("restricted",))
    preview_hash = preview(build, GAPS, None, eligibility_record(build), included_evidence_ids=("training",))
    assert "Facilitated onboarding training" in (build / "preview" / "resume.txt").read_text(encoding="utf-8")
    result = json.loads((build / "preview" / "final-coverage.json").read_bytes())
    assert "req-4" in result["preferred_omissions"]
    release(build, "Fictional reviewer", preview_hash, False, None)
    assert verify_release(build)["canonical_replay"] == "verified"


@pytest.mark.parametrize("legacy", [False, True], ids=["current-first", "retained-legacy-order"])
def test_release_preserves_employment_order(tmp_path, monkeypatch, legacy):
    from resume_tailor import pipeline
    from resume_tailor.contracts import Candidate, Evidence, Role, subject_fields
    from resume_tailor.registry import object_version

    original = pipeline.load(Candidate, FIXTURE / "candidate.json")
    source_id = original.sources[0].id
    records = (
        ("current", "Fictional Current Employer", "2022-01", None),
        ("short", "Fictional Short Contract", "2024-01", "2024-10"),
        ("long", "Fictional Long Contract", "2020-02", "2025-06"),
    )
    source_lines, roles, claims = [], [], []
    for id_, employer, start, end in records:
        role = Role(id=id_, organization=employer, official_title="Operations Analyst",
                    start_date=start, end_date=end, source_id=source_id, locator=f"line {len(source_lines) + 1}")
        source_lines.append(" | ".join(subject_fields(role)))
        claims.append(Evidence(id=f"claim-{id_}", role_id=id_, claim=f"Prepared monthly reports for {employer}.",
                               direct_support=(), source_id=source_id, locator=f"line {len(source_lines) + 1}",
                               status="approved", allowed_uses=("resume",)))
        source_lines.append(claims[-1].claim)
        roles.append(role)

    source = ("\n".join(source_lines) + "\n").encode()
    (tmp_path / "attestation.txt").write_bytes(source)
    candidate = original.model_copy(update={
        "roles": tuple(roles), "evidence": tuple(claims),
        "sources": (original.sources[0].model_copy(update={"sha256": digest(source)}),),
    })
    candidate_path = tmp_path / "candidate.json"
    pipeline.write_json(candidate_path, candidate)
    registry = json.loads((FIXTURE / "evidence-registry.json").read_bytes())
    for collection, items in (("roles", roles), ("evidence", claims)):
        registry[collection] = {item.id: {**registry["identity"], "version": object_version(item)} for item in items}
    registry_path = tmp_path / "evidence-registry.json"
    pipeline.write_json(registry_path, registry)
    docs = all(find_spec(mod) for mod in ("docx", "pypdf", "reportlab")) and pipeline.default_font().is_file()
    formats = ("txt", "json", "pdf", "docx") if docs and not legacy else ("txt", "json")
    job = tmp_path / "job.txt"
    job.write_text("Fictional job posting for a local organization with a team that supports internal operations.\nResponsibilities:\n- Prepare monthly reports.\n",
                   encoding="utf-8")
    build = create_build(tmp_path, candidate_path, FIXTURE / "identity.json", job,
                         "Operations Analyst", "Example Health Cooperative", Request(formats=formats), registry_path)
    review_sample(build)

    if legacy:
        compose = pipeline.compose
        with monkeypatch.context() as historical:
            historical.setattr(pipeline, "compose",
                               lambda *args, **kwargs: compose(*args, **kwargs, employment_order="start_date"))
            preview(build, [], None, included_evidence_ids=tuple(item.id for item in claims), selected_credential_ids=())
        # Earlier manifests used start-date order without storing an order field.
        manifest_path = build / "preview" / "preview-manifest.json"
        metadata = json.loads(manifest_path.read_bytes())
        del metadata["employment_order"]
        approved_sha = digest(pipeline.encoded(metadata))
        pipeline.write_json(manifest_path, metadata)
        pipeline.write_json(manifest_path.with_name("render-receipt.json"), {"preview_sha256": approved_sha})
    else:
        approved_sha = preview(build, [], None, included_evidence_ids=tuple(item.id for item in claims),
                               selected_credential_ids=())

    output = release(build, "Synthetic reviewer", approved_sha, "docx" in formats, 1 if "docx" in formats else None)
    expected = [roles[i].organization for i in ((1, 0, 2) if legacy else (0, 2, 1))]
    application = output / "application"
    texts = [(application / "resume.txt").read_text(encoding="utf-8")]
    if "docx" in formats:
        from docx import Document
        from pypdf import PdfReader
        texts.append("\n".join(p.text for p in Document(application / "resume.docx").paragraphs))
        texts.append("\n".join(p.extract_text() for p in PdfReader(application / "resume.pdf").pages))
    for text in texts:
        assert sorted(expected, key=text.index) == expected
    assert pipeline.verify_release(build)["canonical_replay"] == "verified"
