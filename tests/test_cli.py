import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "synthetic"


def invoke(*args, expected=0, machine=False):
    command = [sys.executable, "-m", "resume_tailor", *map(str, args)]
    if machine:
        command.append("--json")
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == expected, result.stderr or result.stdout
    if machine:
        assert not result.stderr
        payload = json.loads(result.stdout)
        assert payload["schema_version"] == "1"
        return payload
    return result.stdout


@pytest.fixture
def reviewed_build(tmp_path):
    prepared = invoke(
        "build", "--candidate", FIXTURE / "candidate.json", "--identity", FIXTURE / "identity.json",
        "--registry", FIXTURE / "evidence-registry.json", "--job-text", FIXTURE / "job.txt",
        "--title", "Operations Analyst", "--employer", "Example Health Cooperative",
        "--format", "txt,json", "--output-root", tmp_path, machine=True,
    )
    assert prepared["state"] == "needs_job_review"
    assert prepared["next_action"] == "human_review_job"
    assert prepared["eligibility_state"] == "not_evaluated"
    build = tmp_path / prepared["build_id"]
    assert invoke("hash-profile", build / "job-profile.json").strip() == prepared["job_profile_sha256"]
    invoke("approve-job", "--build", build, "--actor", "Fictional reviewer",
           "--expected-sha256", prepared["job_profile_sha256"])
    return build


def release_fixture(build):
    prepared = invoke("preview", "--build", build, "--eligibility", FIXTURE / "eligibility-review.example.json", machine=True)
    assert prepared["state"] == "needs_resume_review"
    assert prepared["eligibility_state"] == "reviewed"
    assert prepared["findings"]["required_gap_ids"] == ["req-3"]
    assert prepared["findings"]["unresolved_hard_gate_ids"] == []
    invoke("approve-resume", "--build", build, "--actor", "Fictional reviewer",
           "--expected-sha256", prepared["preview_sha256"], "--accept-gap", "req-3")


def test_local_agent_flow_and_released_status(reviewed_build):
    status = invoke("status", "--build", reviewed_build, machine=True)
    assert status["state"] == "ready_to_preview"
    assert status["next_action"] == "preview"
    release_fixture(reviewed_build)
    assert invoke("status", "--build", reviewed_build, machine=True)["state"] == "released"
    verification = invoke("verify-release", "--build", reviewed_build, machine=True)
    assert verification["artifact_integrity"] == "verified"
    assert verification["canonical_replay"] == "verified"


def test_preflight_and_build_listing(reviewed_build, tmp_path):
    candidate_path = FIXTURE / "candidate.json"
    identity = FIXTURE / "identity.json"
    candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
    report = invoke("doctor", "--candidate", candidate_path, "--identity", identity,
                    "--selection", FIXTURE / "selection.json", machine=True)
    assert report["state"] == "ready_for_review"
    assert not report["findings"]
    lookup = invoke("locate", "--source", FIXTURE / "attestation.txt",
                    "--quote", candidate["evidence"][0]["claim"], machine=True)
    assert lookup["locators"] == [candidate["evidence"][0]["locator"]]
    collection = invoke("builds", "--output-root", reviewed_build.parent, machine=True)["builds"]
    assert collection == [{"build_id": reviewed_build.name, "state": "ready_to_preview", "next_action": "preview"}]
    candidate["evidence"][0]["locator"] = "line 999"
    candidate["evidence"][1]["claim"] = "This phrase is absent."
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps(candidate), encoding="utf-8")
    report = invoke("doctor", "--candidate", broken, "--identity", identity,
                    "--registry", FIXTURE / "evidence-registry.json", machine=True, expected=1)
    assert {row["code"] for row in report["findings"]} == {"invalid_locator", "text_mismatch"}
def test_incomplete_release_detected_after_retention(reviewed_build):
    release_fixture(reviewed_build)
    output = reviewed_build / "release"
    manifest_file = output / "build-manifest.json"
    manifest = json.loads(manifest_file.read_bytes())
    missing_name = "application/resume.txt"
    manifest["artifact_hashes"].pop(missing_name)
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    (output / missing_name).unlink()
    (reviewed_build / "request.json").unlink()

    result = invoke("verify-release", "--build", reviewed_build, expected=1, machine=True)
    assert result["artifact_integrity"] == "failed"
    assert result["artifact_inventory_source"] == "approved_preview"
    assert result["canonical_replay"] == "partial"
    assert result["changed_or_missing_artifacts"] == [missing_name]


def test_changed_approved_inventory_is_rejected(reviewed_build):
    release_fixture(reviewed_build)
    manifest_file = reviewed_build / "release" / "build-manifest.json"
    manifest = json.loads(manifest_file.read_bytes())
    manifest["requested_formats"] = ["json"]
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    result = invoke("verify-release", "--build", reviewed_build, expected=1, machine=True)
    assert result["state"] == "error"


def test_unreviewed_export_file_fails_verification(reviewed_build):
    release_fixture(reviewed_build)
    (reviewed_build / "release" / "application" / "extra.txt").write_text("fictional", encoding="utf-8")
    result = invoke("verify-release", "--build", reviewed_build, expected=1, machine=True)
    assert result["unexpected_artifacts"] == ["application/extra.txt"]


def test_draft_only_status_and_revise(reviewed_build):
    preview = invoke("preview", "--build", reviewed_build, machine=True)
    assert preview["state"] == "draft_only"
    assert preview["next_action"] == "human_resolve_eligibility"
    assert preview["findings"]["unresolved_hard_gate_ids"] == ["req-5"]
    revision = invoke("revise", "--build", reviewed_build, machine=True)
    assert revision["build_id"] != preview["build_id"]
    assert revision["state"] == "ready_to_preview"


def test_machine_errors_avoid_private_paths(tmp_path):
    private_path = tmp_path / "private-example-sentinel"
    failed = invoke("status", "--build", private_path, expected=1, machine=True)
    assert failed["error"]["code"] == "build_stopped"
    assert private_path.name not in json.dumps(failed)
    usage = invoke("status", expected=2, machine=True)
    assert usage["error"]["code"] == "invalid_arguments"


def test_generated_schemas_match_repository(tmp_path):
    invoke("schemas", "--output", tmp_path)
    expected = {path.name: path.read_bytes() for path in (ROOT / "schemas").glob("*.schema.json")}
    actual = {path.name: path.read_bytes() for path in tmp_path.glob("*.schema.json")}
    assert expected and actual == expected


def test_older_release_uses_only_a_retained_bound_request(reviewed_build):
    from resume_tailor.pipeline import RELEASE_ONLY_FIELDS, digest, encoded

    release_fixture(reviewed_build)
    manifest_file = reviewed_build / "release" / "build-manifest.json"
    old_manifest = json.loads(manifest_file.read_bytes())
    # Model the producer that stored formats only in request.json.
    old_manifest.pop("requested_formats")
    old_manifest.pop("render_receipt_version")
    (reviewed_build / "preview" / "render-receipt.json").unlink()
    prior_preview = {key: val for key, val in old_manifest.items() if key not in RELEASE_ONLY_FIELDS}
    old_manifest["approved_preview_sha256"] = digest(encoded(prior_preview))
    old_manifest["final_approval"]["approved_sha256"] = old_manifest["approved_preview_sha256"]
    manifest_file.write_bytes(encoded(old_manifest))
    result = invoke("verify-release", "--build", reviewed_build, machine=True)
    assert result["artifact_inventory_source"] == "retained_request"
    assert result["artifact_integrity"] == "verified"

    (reviewed_build / "request.json").unlink()
    result = invoke("verify-release", "--build", reviewed_build, expected=1, machine=True)
    assert result["artifact_inventory_source"] == "unavailable"
    assert result["artifact_integrity"] == "unverified"



def test_review_draft_uses_source_linked_selections_without_advancing_build(tmp_path):
    import os
    from importlib.util import find_spec
    from shutil import copyfile

    font = Path(os.environ.get("WINDIR", r"C:\\Windows")) / "Fonts" / "arial.ttf"
    if not font.is_file() or not all(find_spec(name) for name in ("docx", "pypdf", "reportlab")):
        pytest.skip("document renderer dependencies or TrueType font unavailable")
    prepared = invoke(
        "build", "--candidate", FIXTURE / "candidate.json", "--identity", FIXTURE / "identity.json",
        "--job-text", FIXTURE / "job.txt", "--title", "Operations Analyst", "--employer",
        "Example Health Cooperative", "--output-root", tmp_path / "runs", machine=True,
    )
    build = tmp_path / "runs" / prepared["build_id"]
    source = tmp_path / "attestation.txt"
    copyfile(FIXTURE / "attestation.txt", source)
    candidate = json.loads((FIXTURE / "candidate.json").read_bytes())
    candidate["evidence"][2]["status"] = "review"
    candidate["evidence"][2]["allowed_uses"] = ["reference"]
    proposal = tmp_path / "candidate.proposed.json"
    proposal.write_text(json.dumps(candidate), encoding="utf-8")
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({
        "evidence_ids": ["training"],
        "sources": {"sample-attestation": source.name},
    }), encoding="utf-8")
    args = ("review-draft", "--build", build, "--profile", build / "job-profile.json",
            "--candidate", proposal, "--selection", selection)
    output = tmp_path / "review-copy"
    result = invoke(*args, "--output-dir", output, machine=True)
    assert result["state"] == "private_review_draft"
    assert result["selected_evidence_ids"] == ["training"]
    assert "PRIVATE REVIEW DRAFT" in (output / "resume.txt").read_text(encoding="utf-8").splitlines()
    assert {path.name for path in output.iterdir()} == {
        "resume.txt", "resume.pdf", "resume.docx", "draft-manifest.json",
    }
    assert not any((build / stage).exists() for stage in ("job-review", "preview", "release"))
    invoke(*args, "--output-dir", build / "preview", machine=True, expected=1)
    source.write_text("changed source", encoding="utf-8")
    invoke(*args, "--output-dir", tmp_path / "wrong-source", machine=True, expected=1)
    assert not (tmp_path / "wrong-source").exists()
