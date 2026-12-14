"""One local, resumable operator queue for a controlled application release."""

from contextlib import contextmanager
from datetime import UTC, datetime
import os
import json
from pathlib import Path
from subprocess import list2cmdline
from uuid import uuid4

from .contracts import (
    Approval, Candidate, EligibilityDisposition, EligibilityReview, Identity, IntakeReview, JobProfile,
    Request, RevisionParent, Snapshot,
)
from .intake import findings
from .pipeline import (
    approve_job, assess, check_eligibility, create_build, digest, encoded, hash_files, input_checksums,
    job_review_hashes, load, new_stage, preview, release, require_supported_route, reviewed,
    verify_profile, verify_release, verify_render_receipt, write_json,
)
from .registry import EvidenceRegistry, registry_input_versions, verify_registry
from .review_draft import ReviewSelection


def _json(path: Path):
    return json.loads(path.read_bytes())


def _optional(path: Path):
    return _json(path) if path.is_file() else None


def _save(path: Path, payload) -> None:
    temp = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        write_json(temp, payload)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def prepare_review(
    build: Path, *, profile_path=None, candidate_path=None, selection_path=None,
    eligibility_path=None, intake_path=None, draft_path=None,
) -> None:
    """Stage proposals without creating or reusing anyone's approval."""
    require_supported_route(build)
    folder = build / "operator-review"
    current_profile = build / "job-review" / "job-profile.json"
    profile = load(JobProfile, profile_path or (
        current_profile if current_profile.is_file() else build / "job-profile.json"
    ))
    verify_profile(profile, load(Snapshot, build / "job-snapshot.json"))
    profile_sha = digest(encoded(profile))
    candidate = load(Candidate, candidate_path or build / "candidate.json")
    identity = load(Identity, build / "identity.json")
    if candidate.id != identity.candidate_id:
        raise ValueError("candidate and identity IDs differ")
    request = load(Request, build / "request.json")
    selection = load(ReviewSelection, selection_path) if selection_path else None
    if not request.registry_file and not selection:
        raise ValueError("supply a selection with retained source paths to review evidence")
    if request.registry_file and candidate != load(Candidate, build / "candidate.json"):
        raise ValueError("revise with a registry for the new candidate versions before preparing this review")
    if selection and (not selection.evidence_ids or
                      set(selection.evidence_ids) - {item.id for item in candidate.evidence} or
                      set(selection.credential_ids) - {item.id for item in candidate.credentials}):
        raise ValueError("selection contains unknown candidate records")
    if selection and (len(set(selection.evidence_ids)) != len(selection.evidence_ids) or
                      len(set(selection.credential_ids)) != len(selection.credential_ids)):
        raise ValueError("review selection IDs must be unique")
    gates = {r.id for r in profile.requirements if r.kind == "hard_gate"}
    eligibility = load(EligibilityReview, eligibility_path) if eligibility_path else None
    if eligibility and (eligibility.job_profile_sha256 != profile_sha or
                        any(item.requirement_id not in gates for item in eligibility.dispositions)):
        raise ValueError("eligibility proposals must refer to the exact prepared profile and its hard gates")
    current_intake = build / "job-review" / "intake-review.json"
    intake = load(IntakeReview, intake_path) if intake_path else None
    if not intake and current_intake.is_file():
        prior = load(IntakeReview, current_intake)
        if prior.job_profile_sha256 == profile_sha:
            intake = prior
    if intake and intake.job_profile_sha256 != profile_sha:
        raise ValueError("intake exclusions belong to a different profile")
    findings(load(Snapshot, build / "job-snapshot.json").text, profile, intake.exclusions if intake else None)
    old_review = current_profile.is_file()
    changed_review = old_review and (
        load(JobProfile, current_profile) != profile or
        (load(IntakeReview, current_intake) if current_intake.is_file() else None) != intake
    )
    old_preview = _optional(build / "preview" / "preview-manifest.json")
    changed_selection = bool(old_preview and selection and (
        old_preview.get("included_evidence_ids") != list(selection.evidence_ids)
        or old_preview.get("selected_credential_ids") != list(selection.credential_ids)
    ))
    separate_build = not request.registry_file or changed_review or changed_selection or bool(
        old_preview and (old_preview.get("unresolved_hard_gates") or old_preview.get("unresolved_intake_span_ids"))
    )
    plan = {
        "input_hashes": input_checksums(build),
        "child_id": uuid4().hex if separate_build else None,
        "source_root": str(selection_path.resolve().parent) if selection else None,
        "draft": str(draft_path.resolve(strict=True)) if draft_path else None,
    }
    with new_stage(folder) as stage:
        write_json(stage / "profile.json", profile)
        write_json(stage / "candidate.json", candidate)
        saved = ["profile.json", "candidate.json"]
        for name, value in (("selection.json", selection), ("eligibility-proposal.json", eligibility),
                            ("intake.json", intake)):
            if value is not None:
                write_json(stage / name, value)
                saved.append(name)
        plan["proposal_hashes"] = hash_files(stage, saved)
        write_json(stage / "plan.json", plan)
        ReviewRun(build, folder=stage).draft_reference()


class ReviewRun:
    def __init__(self, build: Path, *, folder: Path | None = None):
        self.build = build.resolve(strict=True)
        self.folder = folder or self.build / "operator-review"
        self.plan = _json(self.folder / "plan.json")
        if input_checksums(self.build) != self.plan["input_hashes"]:
            raise ValueError("the prepared review refers to changed build inputs")
        if hash_files(self.folder, list(self.plan["proposal_hashes"])) != self.plan["proposal_hashes"]:
            raise ValueError("prepared review proposals changed; start a new review")
        self.version = digest(encoded(self.plan))
        self.profile = load(JobProfile, self.folder / "profile.json")
        self.profile_sha = digest(encoded(self.profile))
        self.proposed = load(Candidate, self.folder / "candidate.json")
        self.identity = load(Identity, self.build / "identity.json")
        self.request = load(Request, self.build / "request.json")
        self.snapshot = load(Snapshot, self.build / "job-snapshot.json")
        self.selection = load(ReviewSelection, self.folder / "selection.json") if (self.folder / "selection.json").is_file() else None
        path = self.folder / "intake.json"
        self.intake = load(IntakeReview, path) if path.is_file() else None
        path = self.folder / "eligibility-proposal.json"
        self.proposals = load(EligibilityReview, path).dispositions if path.is_file() else ()
        self.target = self.folder / "runs" / self.plan["child_id"] if self.plan["child_id"] else self.build
        self.registry_path = self.request.registry_file or str(
            Path(self.plan["source_root"]) / f".resume-tailor-{self.plan['child_id']}.registry.json"
        )
        self.intake_open = [item for item in findings(
            self.snapshot.text, self.profile, self.intake.exclusions if self.intake else None,
        ) if item["status"] == "unresolved"]

    def record(self, name: str, version: str | None = None):
        result = _optional(self.folder / f"{name}.decision.json")
        if result and result["version"] == (version or self.version):
            return result
        return None

    def save(self, name: str, actor: str, *, version=None, **values):
        _save(self.folder / f"{name}.decision.json", {
            **values, "version": version or self.version, "actor": actor,
            "recorded_at": datetime.now(UTC).isoformat(),
        })

    def draft_reference(self) -> str | None:
        if not self.plan["draft"]:
            return None
        draft = Path(self.plan["draft"])
        manifest = _json(draft / "draft-manifest.json")
        docs = ["resume.pdf", "resume.docx", "resume.txt"]
        if (manifest.get("state") != "private_review_draft" or manifest.get("build_id") != self.build.name
                or manifest.get("job_profile_sha256") != self.profile_sha
                or manifest.get("candidate_sha256") != digest(encoded(self.proposed))
                or self.selection is None or manifest.get("selection_sha256") != digest(encoded(self.selection))
                or manifest.get("artifact_hashes") != hash_files(draft, docs)):
            raise ValueError("private draft is not the exact prepared proposal")
        return str(draft / "resume.pdf")

    def eligible_candidate(self) -> Candidate:
        if self.request.registry_file:
            return self.proposed
        evidence = set(self.selection.evidence_ids) | {
            row.basis_reference for row in self.proposals if row.basis == "approved_evidence"
        }
        credentials = set(self.selection.credential_ids) | {
            row.basis_reference for row in self.proposals if row.basis == "approved_credential"
        }
        if evidence - {item.id for item in self.proposed.evidence} or credentials - {item.id for item in self.proposed.credentials}:
            raise ValueError("an eligibility proposal cites an unknown source record")
        payload = self.proposed.model_dump()
        for group, ids in (("evidence", evidence), ("credentials", credentials)):
            for item in payload[group]:
                if item["id"] in ids:
                    if (item["status"] == "revoked" or
                            (item["status"] == "approved" and "resume" not in item["allowed_uses"])):
                        raise ValueError(f"{item['id']} is revoked or restricted to reference use")
                    item["status"] = "approved"
                    item["allowed_uses"] = tuple(dict.fromkeys((*item["allowed_uses"], "resume")))
                elif item["status"] == "approved" and "resume" in item["allowed_uses"]:
                    item["status"] = "review"
        return Candidate.model_validate(payload)

    def source_rows(self, candidate: Candidate) -> list[dict]:
        bindings = self.selection.sources if not self.request.registry_file else {
            key: value.path for key, value in load(EvidenceRegistry, Path(self.registry_path)).sources.items()
        }
        root = Path(self.registry_path).parent
        active = [item for item in candidate.evidence if item.status == "approved" and "resume" in item.allowed_uses]
        roles = {item.role_id for item in active}
        credentials = [item for item in candidate.credentials if item.status == "approved" and "resume" in item.allowed_uses]
        return [
            {"id": item.id, "source": str(root / bindings[item.source_id]) if item.source_id in bindings else "missing",
             "locator": item.locator}
            for item in (*[role for role in candidate.roles if role.id in roles], *active, *credentials)
        ]

    def stamp(self, candidate: Candidate) -> dict:
        return verify_registry(Path(self.registry_path), candidate, self.identity)

    def establish_registry(self, candidate: Candidate) -> dict:
        path = Path(self.registry_path)
        if not path.is_file() and not self.request.registry_file:
            if self.target.exists() or (self.folder / "registry-created.json").exists():
                raise ValueError("the previously verified registry is missing")
            record = self.record("evidence")
            if not record:
                raise ValueError("operator source and credential approval is required")
            versions = registry_input_versions(candidate, self.identity)
            def mark(version):
                return {"version": version, "status": "approved", "actor": record["actor"],
                        "reviewed_at": record["recorded_at"]}
            active = [item for item in candidate.evidence if item.status == "approved" and "resume" in item.allowed_uses]
            role_ids = {item.role_id for item in active}
            registry = EvidenceRegistry.model_validate({
                "schema_version": "1.0", "candidate_id": candidate.id, "revision": 1,
                "identity": mark(versions["identity"]),
                "roles": {id_: mark(versions["roles"][id_]) for id_ in role_ids},
                "sources": {id_: {"path": name, "kind": "retained_text"} for id_, name in self.selection.sources.items()},
                "evidence": {item.id: mark(versions["evidence"][item.id]) for item in active},
                "credentials": {item.id: mark(versions["credentials"][item.id]) for item in candidate.credentials
                                if item.status == "approved" and "resume" in item.allowed_uses},
            })
            # Validate the registry and locators before publishing the file.
            temp = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
            try:
                write_json(temp, registry)
                verify_registry(temp, candidate, self.identity)
                temp.rename(path)
                _save(self.folder / "registry-created.json", {"version": self.version})
            finally:
                temp.unlink(missing_ok=True)
        return self.stamp(candidate)

    def job_is_recorded(self) -> bool:
        for build in dict.fromkeys((self.target, self.build)):
            approved = build / "job-review"
            if (approved / "approval.json").is_file():
                profile, _ = reviewed(build)
                audit = approved / "intake-review.json"
                existing_intake = load(IntakeReview, audit) if audit.is_file() else None
                if profile == self.profile and existing_intake == self.intake:
                    return True
        return bool(self.record("job"))

    def gates(self, candidate: Candidate, stamp: dict) -> tuple[EligibilityReview, tuple[str, ...]]:
        saved = self.record("eligibility", self.eligibility_scope(candidate, stamp))
        if saved:
            existing = EligibilityReview.model_validate(saved["review"])
        else:
            existing = self.retained_eligibility(stamp) or EligibilityReview(job_profile_sha256=self.profile_sha)
        unresolved = check_eligibility(self.profile, candidate, assess(self.profile, candidate), existing, stamp)
        return existing, unresolved

    def eligibility_scope(self, candidate: Candidate, stamp: dict) -> str:
        return digest(encoded({"profile": self.profile_sha, "candidate": digest(encoded(candidate)),
                               "registry": stamp, "identity": self.plan["input_hashes"]["identity.json"]}))

    def retained_eligibility(self, stamp: dict) -> EligibilityReview | None:
        parent = self.request.parent
        locations = [self.target, self.build]
        if parent:
            prior = self.build.parent / parent.build_id
            if (prior / "input-checksums.json").is_file() and digest(encoded(input_checksums(prior))) == parent.input_manifest_sha256:
                locations.append(prior)
        for location in dict.fromkeys(locations):
            folder = location / "preview"
            manifest = _optional(folder / "preview-manifest.json")
            if not manifest or manifest.get("build_id") != location.name or manifest.get("evidence_registry") != stamp:
                continue
            if manifest.get("input_hashes") != input_checksums(location) or manifest.get("job_review_hashes") != job_review_hashes(location):
                continue
            if any(manifest["input_hashes"][name] != self.plan["input_hashes"][name]
                   for name in ("candidate.json", "identity.json", "job-snapshot.json")):
                continue
            verify_render_receipt(folder, manifest)
            raw = (folder / "eligibility-review.json").read_bytes()
            if digest(raw) != manifest["preview_files"]["eligibility-review.json"]:
                continue
            review = EligibilityReview.model_validate_json(raw)
            if review.job_profile_sha256 == self.profile_sha:
                return review
        return None

    def check_preview(self, stamp: dict) -> dict | None:
        path = self.target / "preview"
        manifest = _optional(path / "preview-manifest.json")
        if manifest and (manifest.get("build_id") != self.target.name
                         or manifest.get("evidence_registry") != stamp
                         or manifest["input_hashes"] != input_checksums(self.target)
                         or manifest["job_review_hashes"] != job_review_hashes(self.target)
                         or manifest["preview_files"] != hash_files(path, list(manifest["preview_files"]))):
            raise ValueError("the exact preview or evidence changed; revise and review a fresh preview")
        if manifest:
            verify_render_receipt(path, manifest)
        return manifest



def _item(phase, state, summary, *inspect, details=None):
    return {"phase": phase, "state": state, "summary": summary,
            "inspect": [str(value) for value in inspect if value], "details": details or []}


def verified_status(build: Path) -> dict:
    """Expose upload paths only for verified, current, canonical application files."""
    try:
        report = verify_release(build)
    except (OSError, ValueError, KeyError):
        return {"state": "release_unverified", "next_action": "inspect_release_verification"}
    valid = (report["artifact_integrity"] == report["canonical_replay"] ==
             report["current_evidence_sources"] == "verified")
    report = {**report, "application_files": report.get("application_files", []) if valid else []}
    return {"state": "released" if valid else "release_unverified",
            "next_action": "use_verified_application_files" if valid else "inspect_release_verification",
            "application_files": report["application_files"], "verification": report}


def queue(build: Path, status: dict) -> dict:
    folder = build / "operator-review"
    if not (folder / "plan.json").is_file():
        return legacy_queue(build, status)
    try:
        run = ReviewRun(build)
        return prepared_queue(run)
    except (OSError, ValueError, KeyError) as error:
        return {"next_action": "inspect_review_error", "target_build": str(build),
                "items": [_item("review", "blocked", str(error), folder)]}


def legacy_queue(build: Path, status: dict) -> dict:
    done = status.get("state") == "released"
    facts = status.get("findings", {})
    job = build / status.get("artifacts", {}).get("job_profile", "job-profile.json")
    registered = load(Request, build / "request.json").registry_file if (build / "request.json").is_file() else None
    registry_state = "pending"
    if registered and not done:
        try:
            candidate = load(Candidate, build / "candidate.json")
            identity = load(Identity, build / "identity.json")
            stamp = verify_registry(Path(registered), candidate, identity)
            manifest = _optional(build / "preview" / "preview-manifest.json")
            registry_state = "blocked" if manifest and manifest.get("evidence_registry") != stamp else "done"
        except (OSError, ValueError):
            registry_state = "blocked"
    items = [
        _item("job", "done" if done or (job.parent.name == "job-review" and not facts.get("unresolved_intake_span_ids"))
              else "pending", "Review the exact job profile and open intake spans.", job, build / "job-source.txt",
              details=status.get("intake_spans")),
        _item("evidence", "done" if done else registry_state, "Verify identity, evidence, credentials and retained sources.",
              build / "candidate.json", registered),
        _item("eligibility", "done" if done or status.get("eligibility_state") == "reviewed" else "pending",
              "Record an operator decision for every hard gate.", job,
              details=facts.get("unresolved_hard_gate_ids")),
        _item("gaps", "done" if done else "waiting", "Review required gaps and omissions in the exact preview.",
              build / "preview" / "final-coverage.json" if (build / "preview").is_dir() else None),
        _item("layout", "done" if done else "waiting", "Open the final PDF and Word preview before approving layout.",
              build / "preview" if (build / "preview").is_dir() else None),
    ]
    action = status["next_action"] if done or status["state"] in {"needs_federal_review", "release_unverified"} else "prepare_operator_review"
    return {"next_action": action, "target_build": str(build), "items": items,
            "next_instruction": ("Run prepare-review for this build with the existing proposals."
                                 if action == "prepare_operator_review" else None),
            "delivery": {"verification": status.get("verification", {})} if done else None}


def prepared_queue(run: ReviewRun) -> dict:
    target = run.target
    complete = (target / "release" / "build-manifest.json").is_file()
    delivery = verified_status(target) if complete else None
    draft = run.draft_reference() if not complete else None
    candidate = run.eligible_candidate()
    stamp = None
    evidence_error = None
    source_rows = []
    if not complete:
        try:
            source_rows = run.source_rows(candidate)
        except (OSError, ValueError) as error:
            evidence_error = str(error)
    if (Path(run.registry_path).is_file() or run.request.registry_file or target.exists()
            or (run.folder / "registry-created.json").is_file()):
        try:
            stamp = run.stamp(candidate)
        except (OSError, ValueError) as error:
            evidence_error = str(error)
    job_done = run.job_is_recorded()
    gates = [item for item in run.profile.requirements if item.kind == "hard_gate"]
    manifest = None
    preview_error = None
    if stamp and not complete:
        try:
            manifest = run.check_preview(stamp)
        except (OSError, ValueError) as error:
            preview_error = str(error)
    recorded, unresolved = (run.gates(candidate, stamp) if stamp and not preview_error else
                            (None, tuple(item.id for item in gates)))
    final_dir = target / "preview"
    gaps = []
    if manifest:
        coverage = _json(final_dir / "final-coverage.json")
        acknowledged = set(manifest.get("acknowledged_required_gaps", ()))
        recorded_gaps = run.record("gaps", digest(encoded(manifest)))
        if recorded_gaps:
            acknowledged.update(recorded_gaps["ids"])
        gaps = sorted((set(coverage["required_gaps"]) | set(coverage["required_omissions"])) - acknowledged)
    done = bool(delivery and delivery["state"] == "released")
    layout_recorded = bool(manifest and run.record("layout", digest(encoded(manifest))))
    job_state = "blocked" if run.intake_open or not run.profile.requirements else "done" if job_done else "pending"
    evidence_state = "blocked" if evidence_error else "done" if stamp else "pending"
    recorded_gates = {row.requirement_id: row for row in recorded.dispositions} if recorded else {}
    proposed_gates = {row.requirement_id: row for row in run.proposals}
    sources = {row["id"]: row for row in source_rows}
    gate_details = []
    for gate in gates:
        decision = recorded_gates.get(gate.id)
        proposal = proposed_gates.get(gate.id)
        proof = decision or proposal
        gate_details.append({
            "id": gate.id, "quote": gate.quote, "start": gate.start, "end": gate.end,
            "recorded": decision.outcome if decision else None, "proposed": proposal.outcome if proposal else None,
            "unresolved": gate.id in unresolved, "basis": proof.basis if proof else None, "reference": proof.basis_reference if proof else None,
            "rationale": proof.rationale if proof else None,
            "proof_source": sources.get(proof.basis_reference) if proof else None,
        })
    items = [
        _item("job", job_state, "Review the source-linked profile and resolve open intake spans.",
              run.folder / "profile.json", run.build / "job-source.txt", details=run.intake_open),
        _item("evidence", evidence_state, evidence_error or "Confirm contact details and source-linked roles, claims and credentials.",
              run.folder / "candidate.json", run.build / "identity.json",
              run.registry_path if stamp or evidence_error else None,
              details=source_rows),
        _item("eligibility", "blocked" if unresolved and recorded and recorded.dispositions else
              "pending" if unresolved else "done", "Review each hard gate against the proposed proof.",
              run.folder / "profile.json", run.folder / "eligibility-proposal.json" if run.proposals else None,
              details=gate_details),
        _item("gaps", "done" if done or (manifest and not gaps) else "pending" if manifest else "waiting",
              "Acknowledge required gaps or omissions in the exact preview.",
              final_dir / "final-coverage.json" if manifest else None, details=gaps),
        _item("layout", "done" if done or layout_recorded else "blocked" if preview_error else "pending" if manifest else "waiting",
              preview_error or "Inspect the exact final wording, order, links and native page layout.",
              *[final_dir / f"resume.{form}" for form in run.request.formats
                if form in {"pdf", "docx", "txt"} and manifest]),
    ]
    action = (
        delivery["next_action"] if delivery else
        "resolve_job_intake" if job_state == "blocked" else
        "resolve_stale_or_revoked_evidence" if evidence_error else
        "revise_changed_preview" if preview_error else
        "resolve_unmet_or_unconfirmed_gate" if unresolved and recorded and recorded.dispositions else
        "review_job_sources_and_eligibility" if not job_done or not stamp or unresolved else
        "resume_verified_release" if layout_recorded else
        "open_exact_preview_and_review_release" if manifest else
        "render_exact_preview"
    )
    commands = {
        "resolve_job_intake": "Prepare a corrected source-linked profile or intake treatment in a new revision.",
        "resolve_stale_or_revoked_evidence": "Inspect the listed source or registry and start a revision with current approvals.",
        "revise_changed_preview": "Create a revision and inspect its newly generated preview.",
        "resolve_unmet_or_unconfirmed_gate": "Resolve the listed hard gates with current proof before publication.",
        "open_exact_preview_and_review_release": "Open the listed final preview files and review the layout before continuing.",
        "use_verified_application_files": "Use the verified application files listed below.",
        "inspect_release_verification": "Inspect the release verification before using any application files.",
    }
    operator_command = None
    if action in {"review_job_sources_and_eligibility", "resolve_unmet_or_unconfirmed_gate", "render_exact_preview",
                  "open_exact_preview_and_review_release", "resume_verified_release"}:
        operator_command = ["resume-pipeline", "review", "--build", str(run.build), "--actor", "<your name>"]
    return {"next_action": action, "next_instruction": commands.get(action), "operator_command": operator_command,
            "target_build": str(target), "review_build": str(run.build),
            "items": items, "private_draft": draft,
            "eligibility_state": "unresolved" if unresolved and recorded and recorded.dispositions else
            "pending_review" if unresolved else "reviewed",
            "preview_sha256": digest(encoded(manifest)) if manifest else None, "delivery": delivery}


def print_queue(review: dict) -> None:
    print("Operator review queue")
    if review.get("private_draft"):
        print(f"  Private wording draft: {review['private_draft']}")
    for item in review["items"]:
        print(f"  {item['phase']} [{item['state']}]: {item['summary']}")
        for artifact in item["inspect"]:
            print(f"    Inspect {artifact}")
        for detail in item["details"]:
            if isinstance(detail, str):
                print(f"    {detail}")
            elif "locator" in detail:
                print(f"    {detail['id']}: {detail['source']} ({detail['locator']})")
            elif "quote" in detail:
                current = detail.get("recorded") or detail.get("status") or "pending"
                proposed = f", proposal {detail['proposed']}" if detail.get("proposed") else ""
                print(f"    {detail['id']} [{current}{proposed}]: {detail['quote']}")
                if detail.get("basis"):
                    print(f"      {detail['basis']}: {detail['reference']}. {detail['rationale']}")
                    if source := detail.get("proof_source"):
                        print(f"      Inspect {source['source']} ({source['locator']})")
    print(f"Next action: {review['next_action']}")
    if review.get("next_instruction"):
        print(f"  {review['next_instruction']}")
    if command := review.get("operator_command"):
        print(f"  Run: {list2cmdline(command)}")
    for name in (review.get("delivery") or {}).get("verification", {}).get("application_files", []):
        print(f"Verified application file: {name}")


def _confirm(ask, question: str) -> bool:
    return ask(f"{question} Type yes to confirm: ").strip().casefold() == "yes"


def _materialize(run: ReviewRun, candidate: Candidate) -> None:
    if run.target != run.build and not run.target.exists():
        request = run.request.model_copy(update={
            "registry_file": None,
            "parent": RevisionParent(build_id=run.build.name, input_manifest_sha256=digest(encoded(run.plan["input_hashes"]))),
        })
        path = run.folder / "approved-candidate.json"
        if not path.is_file():
            _save(path, candidate)
        elif load(Candidate, path) != candidate:
            raise ValueError("the approved candidate differs from the prepared source decision")
        create_build(run.target.parent, path, run.build / "identity.json", run.build / "job-source.txt",
                     run.profile.title, run.profile.employer, request, Path(run.registry_path), build_id=run.target.name)
    request = load(Request, run.target / "request.json")
    if (load(Candidate, run.target / "candidate.json") != candidate
            or load(Identity, run.target / "identity.json") != run.identity
            or load(Snapshot, run.target / "job-snapshot.json") != run.snapshot
            or Path(request.registry_file or "").resolve() != Path(run.registry_path).resolve()):
        raise ValueError("the target build does not match the source-approved review")
    require_supported_route(run.target)
    if (run.target / "job-review").is_dir():
        profile, _ = reviewed(run.target)
        if profile != run.profile:
            raise ValueError("the existing job approval differs from this review")
        return

    decision = run.record("job")
    if not decision:
        approval = load(Approval, run.build / "job-review" / "approval.json")
        # Preserve the prior approval's actual actor and time in this same-profile revision.
        coverage = assess(run.profile, candidate)
        with new_stage(run.target / "job-review") as stage:
            write_json(stage / "job-profile.json", run.profile)
            write_json(stage / "approval.json", approval)
            write_json(stage / "coverage-report.json", coverage)
            if run.intake:
                write_json(stage / "intake-review.json", run.intake)
    else:
        approve_job(run.target, decision["actor"], run.profile_sha, run.folder / "profile.json",
                    run.folder / "intake.json" if run.intake else None)


def _record_gates(run: ReviewRun, candidate: Candidate, stamp: dict, actor: str, ask) -> tuple[EligibilityReview, tuple[str, ...]]:
    current, unresolved = run.gates(candidate, stamp)
    if not unresolved:
        return current, unresolved
    scope = run.eligibility_scope(candidate, stamp)
    confirmed = {row.requirement_id: row for row in current.dispositions}
    proposals = {row.requirement_id: row for row in run.proposals}
    pending = {r.id: r for r in run.profile.requirements if r.id in unresolved}
    staged = [proposals[id_] for id_ in pending if id_ in proposals and id_ not in confirmed]
    if staged:
        for row in staged:
            print(f"  {row.requirement_id} {row.outcome}: {row.basis} / {row.basis_reference}. {row.rationale}")
        if _confirm(ask, "Record these proposed eligibility decisions"):
            now = datetime.now(UTC)
            confirmed.update({row.requirement_id: row.model_copy(update={"reviewed_by": actor, "reviewed_at": now})
                              for row in staged})
            current = EligibilityReview(job_profile_sha256=run.profile_sha, dispositions=tuple(confirmed.values()))
            unresolved = check_eligibility(run.profile, candidate, assess(run.profile, candidate), current, stamp)
            run.save("eligibility", actor, version=scope, review=current.model_dump(mode="json"))
            # Pause on an unmet or unknown decision instead of asking the same question twice.
            if any(id_ in confirmed for id_ in unresolved):
                return current, unresolved
        else:
            return current, unresolved
    for id_ in unresolved:
        r = pending[id_]
        print(f"{id_}: {r.quote}")
        raw = ask("Enter outcome | basis | source or record ID | rationale [| alternative ID], or Enter to pause: ").strip()
        if not raw:
            break
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) not in {4, 5}:
            raise ValueError("enter four eligibility fields and an optional alternative ID")
        outcome, basis, reference, rationale = parts[:4]
        confirmed[id_] = EligibilityDisposition(
            requirement_id=id_, outcome=outcome, basis=basis, basis_reference=reference, rationale=rationale,
            alternative_id=parts[4] if len(parts) == 5 else None, reviewed_by=actor, reviewed_at=datetime.now(UTC),
        )
        current = EligibilityReview(job_profile_sha256=run.profile_sha, dispositions=tuple(confirmed.values()))
        unresolved = check_eligibility(run.profile, candidate, assess(run.profile, candidate), current, stamp)
        run.save("eligibility", actor, version=scope, review=current.model_dump(mode="json"))
    return current, unresolved


@contextmanager
def _local_review_lock(folder: Path):
    # The OS releases this lock when an interrupted operator process exits.
    with (folder / "session.lock").open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("another operator review session has this queue open") from error
        yield


def run_review(build: Path, actor: str, ask=input) -> dict:
    """Record only the decisions explicitly confirmed in this operator session."""
    require_supported_route(build)
    actor = Approval(actor=actor, approved_at="operator", approved_sha256=digest(b"")).actor
    run = ReviewRun(build)
    with _local_review_lock(run.folder):
        return _run_review(run, actor, ask)


def _run_review(run: ReviewRun, actor: str, ask) -> dict:
    state = prepared_queue(run)
    print_queue(state)
    if state.get("delivery") or state["next_action"] in {
        "resolve_job_intake", "revise_changed_preview", "resolve_stale_or_revoked_evidence",
    }:
        return state
    candidate = run.eligible_candidate()
    if not run.job_is_recorded():
        print(f"Job profile digest: {run.profile_sha}")
        if not _confirm(ask, "Approve the exact job profile and intake treatment"):
            return prepared_queue(run)
        run.save("job", actor)
    if not run.request.registry_file and not run.record("evidence"):
        if not _confirm(ask, "Approve the listed identity, source versions, roles, claims and credentials for résumé use"):
            return prepared_queue(run)
        run.save("evidence", actor)
    stamp = run.establish_registry(candidate)
    _materialize(run, candidate)
    manifest = run.check_preview(stamp)
    eligibility, unresolved = _record_gates(run, candidate, stamp, actor, ask)
    if unresolved:
        return prepared_queue(run)
    if manifest is None:
        approved = run.folder / "eligibility-for-preview.json"
        _save(approved, eligibility)
        preview(
            run.target, [], None, approved,
            included_evidence_ids=run.selection.evidence_ids if run.selection else (),
            selected_credential_ids=run.selection.credential_ids if run.selection else None,
        )
        print("The exact preview is ready. Open it, then rerun this command for final approval.")
        return prepared_queue(run)

    if load(EligibilityReview, run.target / "preview" / "eligibility-review.json") != eligibility:
        raise ValueError("eligibility changed after this preview; revise before final approval")
    manifest_sha = digest(encoded(manifest))
    coverage = _json(run.target / "preview" / "final-coverage.json")
    required = set(coverage["required_gaps"]) | set(coverage["required_omissions"])
    acknowledged = set(manifest.get("acknowledged_required_gaps", ()))
    saved_gaps = run.record("gaps", manifest_sha)
    if saved_gaps:
        acknowledged.update(saved_gaps["ids"])
    if required - acknowledged:
        print(f"Required gaps and omissions: {', '.join(sorted(required - acknowledged))}")
        if not _confirm(ask, "Acknowledge those gaps and omissions for this preview"):
            return prepared_queue(run)
        run.save("gaps", actor, version=manifest_sha, ids=sorted(required))
    decision = run.record("layout", manifest_sha)
    if not decision:
        print(f"Exact preview digest: {manifest_sha}")
        pages = None
        if "docx" in run.request.formats:
            observation = run.record("word_pages", manifest_sha)
            if observation:
                pages = observation["pages"]
                print(f"Recorded Word page count: {pages}")
            else:
                answer = ask("Open the exact Word preview and enter its observed page count (1 or 2), or Enter to pause: ").strip()
                if not answer:
                    return prepared_queue(run)
                if answer not in {"1", "2"} or int(answer) > run.request.page_limit:
                    raise ValueError("Word pagination exceeds the requested limit")
                pages = int(answer)
                run.save("word_pages", actor, version=manifest_sha, pages=pages)
        if not _confirm(ask, "Approve the displayed preview version including its wording, links and visual layout, and release"):
            return prepared_queue(run)
        run.save("layout", actor, version=manifest_sha, pages=pages)
        decision = run.record("layout", manifest_sha)
    release(run.target, decision["actor"], manifest_sha, True, decision["pages"], sorted(required))
    return prepared_queue(run)
