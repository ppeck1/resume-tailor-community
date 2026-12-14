"""Command-line interface for reviewed, local tailoring."""

import argparse
from importlib.metadata import PackageNotFoundError
import json
from pathlib import Path
import sys

from pydantic import ValidationError

from .contracts import Candidate, Coverage, FinalCoverage, Identity, JobProfile, Request, SCHEMAS, Snapshot
from .pipeline import (
    approve_job, create_build, digest, encoded, intake_audit, load, manual_federal_reasons, preview, release, revise, verify_release,
    write_json,
)
from .registry import EvidenceRegistry, SourceBinding, registry_input_versions, source_bytes
from .review_draft import ReviewSelection, review_draft
from .intake import qualification_routes, review_groups
from .preflight import doctor, locate_source
from .qualification import education_alternatives
from .operator_review import prepare_review, print_queue, queue, run_review, verified_status


class UsageError(ValueError):
    pass


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise UsageError(message)


def json_output(result: dict) -> None:
    print(json.dumps({"schema_version": "1", **result}, sort_keys=True))


def build_status(build: Path) -> dict:
    result = {
        "build_id": build.name,
        "state": "needs_job_review",
        "next_action": "human_review_job",
        "eligibility_state": "not_evaluated",
        "findings": {"required_gap_ids": [], "required_omission_ids": [], "unresolved_hard_gate_ids": []},
        "artifacts": {},
    }
    if (build / "release" / "build-manifest.json").is_file():
        result.update(verified_status(build), eligibility_state="see_release_record",
                      artifacts={"release_manifest": "release/build-manifest.json"})
        return result

    proposed = build / "job-profile.json"
    reviewed = build / "job-review" / "job-profile.json"
    job_profile = reviewed if reviewed.is_file() else proposed
    profile = load(JobProfile, job_profile)
    result["job_profile_sha256"] = digest(encoded(profile))
    intake = intake_audit(build, profile)
    pending_intake = [item for item in intake if item["status"] == "unresolved"]
    result["intake_warnings"] = [
        code for code, applies in (
            ("no_requirements_extracted", not profile.requirements),
            ("unrecognized_qualification_section",
             any(item["issue"] == "unclassified_qualification" for item in pending_intake)),
            ("unresolved_source_spans", bool(pending_intake)),
        ) if applies
    ]
    result["findings"]["unresolved_intake_span_ids"] = [item["id"] for item in pending_intake]
    result["intake_spans"] = pending_intake
    result["intake_groups"] = review_groups(pending_intake)
    result["intake_context"] = [item for item in intake if item["status"] in {"retained_context", "duty_review"}]
    snapshot = load(Snapshot, build / "job-snapshot.json")
    result["qualification_routes"] = qualification_routes(snapshot.text, profile)
    result["eligibility_alternatives"] = [
        {"requirement_id": item.id, "operator": "any_of", "branches": [branch.payload() for branch in routes]}
        for item in profile.requirements
        if (routes := education_alternatives(item.quote, item.start))
    ]
    if federal := manual_federal_reasons(build):
        result.update(state="needs_federal_review", next_action="human_review_federal_posting",
                      policy_route="federal_manual", federal_reasons=federal)
        result["artifacts"]["job_profile"] = "job-review/job-profile.json" if reviewed.is_file() else "job-profile.json"
        return result
    result["policy_route"] = "private_sector_general"
    result["artifacts"]["job_profile"] = "job-review/job-profile.json" if reviewed.is_file() else "job-profile.json"

    preview_manifest = build / "preview" / "preview-manifest.json"
    if preview_manifest.is_file():
        metadata = json.loads(preview_manifest.read_bytes())
        coverage = load(FinalCoverage, build / "preview" / "final-coverage.json")
        unresolved = metadata["unresolved_hard_gates"]
        result.update(state="needs_resume_review", next_action="human_review_resume",
                      eligibility_state="unresolved" if unresolved else "reviewed",
                      preview_sha256=digest(encoded(metadata)))
        result["findings"].update(required_gap_ids=coverage.required_gaps,
                                  required_omission_ids=coverage.required_omissions,
                                  unresolved_hard_gate_ids=unresolved)
        result["artifacts"].update(preview="preview", final_coverage="preview/final-coverage.json",
                                   eligibility_review="preview/eligibility-review.json")
        if not metadata.get("evidence_registry"):
            result.update(state="draft_only", next_action="human_verify_evidence")
        elif pending_intake:
            result.update(state="draft_only", next_action="human_resolve_job_intake")
        elif unresolved:
            result.update(state="draft_only", next_action="human_resolve_eligibility")
    elif reviewed.is_file():
        coverage = load(Coverage, build / "job-review" / "coverage-report.json")
        result.update(state="ready_to_preview", next_action="preview",
                      eligibility_state="pending_review" if coverage.hard_gates_to_review else "not_evaluated")
        result["findings"].update(required_gap_ids=coverage.required_gaps,
                                  unresolved_hard_gate_ids=coverage.hard_gates_to_review)
        result["artifacts"]["coverage_report"] = "job-review/coverage-report.json"
    return result


def show_status(build: Path, machine: bool) -> None:
    result = build_status(build)
    review = queue(build, result)
    if (build / "operator-review" / "plan.json").is_file():
        target = Path(review["target_build"])
        if target.resolve() != build.resolve() and (target / "input-checksums.json").is_file():
            result = build_status(target)
            result["build_id"] = build.name
            result["target_build_id"] = target.name
        elif target.resolve() != build.resolve() and not review.get("delivery"):
            result["state"] = "needs_operator_review"
        if delivery := review.get("delivery"):
            result.update(delivery, eligibility_state="see_release_record")
        else:
            result["eligibility_state"] = review.get("eligibility_state", "not_evaluated")
            result["preview_sha256"] = review.get("preview_sha256")
        result["next_action"] = review["next_action"]
    result["operator_review"] = review
    if machine:
        json_output(result)
    else:
        print(f"{result['build_id']}: {result['state']}")
        print_queue(review)


def parser() -> argparse.ArgumentParser:
    cli = ArgumentParser(prog="resume-pipeline")
    commands = cli.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="stage a candidate bundle and pasted job description")
    build.add_argument("--candidate", type=Path, required=True)
    build.add_argument("--identity", type=Path, required=True)
    build.add_argument("--registry", type=Path, help="private evidence approval registry required for release")
    build.add_argument("--job-text", type=Path, required=True)
    build.add_argument("--title", required=True)
    build.add_argument("--employer", required=True)
    build.add_argument("--profile", default="private_sector_general")
    build.add_argument("--format", default="txt,json")
    build.add_argument("--page-limit", type=int, default=1)
    build.add_argument("--output-root", type=Path, default=Path("outputs"))

    revision = commands.add_parser("revise", help="create a child build while retaining eligible job review")
    revision.add_argument("--build", type=Path, required=True)
    revision.add_argument("--candidate", type=Path)
    revision.add_argument("--identity", type=Path)
    revision.add_argument("--job-text", type=Path)
    revision.add_argument("--title")
    revision.add_argument("--employer")
    revision.add_argument("--format")
    revision.add_argument("--page-limit", type=int)
    revision.add_argument("--registry", type=Path)
    revision.add_argument("--reopen-job-review", action="store_true")

    check = commands.add_parser("verify-release", help="verify released bytes and check retained replay material")
    check.add_argument("--build", type=Path, required=True)

    versions = commands.add_parser("evidence-digests", help="show the exact candidate versions for manual registry review")
    versions.add_argument("--candidate", type=Path, required=True)
    versions.add_argument("--identity", type=Path, required=True)

    hash_profile = commands.add_parser("hash-profile", help="hash a reviewed or corrected job profile")
    hash_profile.add_argument("profile", type=Path)

    job = commands.add_parser("approve-job", help="record approval of the source-linked job profile")
    job.add_argument("--build", type=Path, required=True)
    job.add_argument("--actor", required=True)
    job.add_argument("--expected-sha256", required=True)
    job.add_argument("--profile", type=Path)
    job.add_argument("--intake-review", type=Path, help="profile-bound exclusions of non-qualification source spans")

    candidate = commands.add_parser("preview", help="produce draft exports for final review")
    candidate.add_argument("--build", type=Path, required=True)
    candidate.add_argument("--accept-gap", action="append", default=[])
    candidate.add_argument("--pdf-font", type=Path)
    candidate.add_argument("--eligibility", type=Path, help="human-reviewed hard eligibility dispositions for this job")

    candidate.add_argument("--include-evidence", action="append", default=[],
                           help="include an approved evidence ID in the guarded preview")

    draft = commands.add_parser("review-draft", help="render a private, source-linked review copy")
    draft.add_argument("--build", type=Path, required=True)
    draft.add_argument("--profile", type=Path, required=True)
    draft.add_argument("--candidate", type=Path, required=True)
    draft.add_argument("--selection", type=Path, required=True)
    draft.add_argument("--output-dir", type=Path, required=True)
    draft.add_argument("--pdf-font", type=Path)

    final = commands.add_parser("approve-resume", help="approve the immutable preview and publish reviewed files")
    final.add_argument("--build", type=Path, required=True)
    final.add_argument("--actor", required=True)
    final.add_argument("--expected-sha256", required=True)
    final.add_argument("--visual-reviewed", action="store_true")
    final.add_argument("--docx-pages", type=int)
    final.add_argument("--accept-gap", action="append", default=[], help="acknowledge a required gap or omission in the reviewed draft")

    status = commands.add_parser("status", help="show the build stage and next action without exposing resume text")
    status.add_argument("--build", type=Path, required=True)

    builds = commands.add_parser("builds", help="list builds immediately inside an output folder")
    builds.add_argument("--output-root", type=Path, default=Path("outputs"))

    preflight = commands.add_parser("doctor", help="check a local bundle and its sources before building")
    preflight.add_argument("--candidate", type=Path, required=True)
    preflight.add_argument("--identity", type=Path, required=True)
    bindings = preflight.add_mutually_exclusive_group(required=True)
    bindings.add_argument("--selection", type=Path, help="use the selection's relative source paths")
    bindings.add_argument("--registry", type=Path, help="use the registry's relative source paths")

    locate = commands.add_parser("locate", help="find the line spans for a quote in a retained source")
    locate.add_argument("--source", type=Path, required=True)
    quotes = locate.add_mutually_exclusive_group(required=True)
    quotes.add_argument("--quote")
    quotes.add_argument("--quote-file", type=Path, help="read the quote from a local UTF-8 file")

    prepare = commands.add_parser("prepare-review", help="stage one operator review from local proposals")
    prepare.add_argument("--build", type=Path, required=True)
    for flag in ("profile", "candidate", "selection", "eligibility", "intake-review", "draft"):
        prepare.add_argument(f"--{flag}", type=Path)

    operator = commands.add_parser("review", help="continue interactive human review and verified release")
    operator.add_argument("--build", type=Path, required=True)
    operator.add_argument("--actor", required=True)

    schemas = commands.add_parser("schemas", help="write JSON Schema 2020-12 stage contracts")
    schemas.add_argument("--output", type=Path, required=True)
    for command in (build, revision, check, status, candidate, draft, prepare, builds, preflight, locate):
        command.add_argument("--json", action="store_true", help="emit a structured result for local automation")
    return cli


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    cli = parser()
    try:
        args = cli.parse_args(arguments)
    except UsageError as error:
        if "--json" in arguments:
            json_output({"state": "error", "error": {"code": "invalid_arguments", "message": "Check command arguments."}})
        else:
            cli.print_usage(sys.stderr)
            print(f"{cli.prog}: error: {error}", file=sys.stderr)
        return 2
    machine = bool(getattr(args, "json", False))
    try:
        match args.command:
            case "build":
                request = Request(profile=args.profile, formats=tuple(args.format.split(",")), page_limit=args.page_limit)
                build = create_build(args.output_root, args.candidate, args.identity, args.job_text,
                                     args.title, args.employer, request, args.registry)
                if machine:
                    json_output(build_status(build))
                else:
                    print(f"Build: {build.resolve()}")
                    print(f"Review {build / 'job-profile.json'} against job-snapshot.json.")
                    print(f"Job profile SHA-256: {digest((build / 'job-profile.json').read_bytes())}")
            case "revise":
                build = revise(
                    args.build, candidate=args.candidate, identity=args.identity, job=args.job_text,
                    title=args.title, employer=args.employer, page_limit=args.page_limit,
                    formats=tuple(args.format.split(",")) if args.format is not None else None,
                    registry=args.registry, reopen_job=args.reopen_job_review,
                )
                if machine:
                    json_output(build_status(build))
                else:
                    print(f"Build: {build.resolve()}")
                    if (build / "job-review").is_dir():
                        print("Previous job approval retained. Review the updated coverage before preview.")
                    else:
                        print(f"Job profile SHA-256: {digest((build / 'job-profile.json').read_bytes())}")
            case "prepare-review":
                prepare_review(
                    args.build, profile_path=args.profile, candidate_path=args.candidate,
                    selection_path=args.selection, eligibility_path=args.eligibility,
                    intake_path=args.intake_review, draft_path=args.draft,
                )
                show_status(args.build, machine)
            case "review":
                if not sys.stdin.isatty():
                    raise ValueError("operator review requires an interactive local terminal")
                try:
                    outcome = run_review(args.build, args.actor)
                except (EOFError, KeyboardInterrupt):
                    print("Review paused. Run the same command to continue.")
                else:
                    print_queue(outcome)
            case "status":
                show_status(args.build, machine)
            case "builds":
                if not args.output_root.is_dir():
                    raise ValueError("Choose an existing --output-root folder.")
                rows = []
                for folder in sorted(args.output_root.iterdir()):
                    if folder.is_symlink() or not (folder / "request.json").is_file():
                        continue
                    try:
                        status = build_status(folder)
                        rows.append({key: status[key] for key in ("build_id", "state", "next_action")})
                    except (OSError, ValueError, KeyError):
                        rows.append({"build_id": folder.name, "state": "unavailable", "next_action": "check_local_files"})
                if machine:
                    json_output({"builds": rows})
                elif not rows:
                    print("No builds in this folder.")
                else:
                    for row in rows:
                        print(f"{row['build_id']}  {row['state']}  {row['next_action']}")
            case "doctor":
                registry_candidate = None
                if args.selection:
                    selection = load(ReviewSelection, args.selection)
                    bindings = {key: SourceBinding(path=path, kind="retained_text")
                                for key, path in selection.sources.items()}
                else:
                    registry = load(EvidenceRegistry, args.registry)
                    bindings, registry_candidate = registry.sources, registry.candidate_id
                result = doctor(load(Candidate, args.candidate), load(Identity, args.identity),
                                (args.selection or args.registry).resolve().parent, bindings, registry_candidate)
                if machine:
                    json_output(result)
                else:
                    print(f"Checked {result['sources_checked']} sources and {result['locators_checked']} locators.")
                    for finding in result["findings"]:
                        context = " / ".join(finding[key] for key in ("id", "source_id", "locator") if key in finding)
                        prefix = f"{context}: " if context else ""
                        print(prefix + finding["message"])
                    if not result["findings"]:
                        print("The source checks passed. The bundle is ready for human review.")
                if result["findings"]:
                    return 1
            case "locate":
                quote = (source_bytes(args.quote_file, "quote file").decode("utf-8-sig")
                         if args.quote_file else args.quote)
                result = locate_source(args.source, quote)
                if machine:
                    json_output(result)
                else:
                    if not result["locators"]:
                        print("The quote does not appear in this source with the same wording.")
                    elif result["state"] == "ambiguous":
                        print("The quote appears in more than one span. Review the source before choosing one.")
                    for locator in result["locators"]:
                        print(locator)
                    print(result["sha256"])
                if result["state"] != "found":
                    return 1
            case "verify-release":
                build = args.build
                if (build / "operator-review" / "plan.json").is_file():
                    review = queue(build, {})
                    if review.get("delivery") is None:
                        raise ValueError("this operator review has no verified application release")
                    build = Path(review["target_build"])
                result = verify_release(build)
                integrity_verified = result["artifact_integrity"] == "verified"
                verified = integrity_verified and result["canonical_replay"] == result["current_evidence_sources"] == "verified"
                if not verified:
                    result.pop("application_files", None)
                if machine:
                    json_output({"build_id": args.build.name, "state": "released" if verified else "release_unverified",
                                 "next_action": "complete" if verified else "human_review_verification",
                                 **result})
                else:
                    for name in result.get("application_files", []):
                        print(f"Verified application file: {name}")
                    print(encoded(result).decode(), end="")
                if not integrity_verified:
                    return 1
            case "evidence-digests":
                candidate = load(Candidate, args.candidate)
                identity = load(Identity, args.identity)
                if candidate.id != identity.candidate_id:
                    raise ValueError("candidate and identity IDs differ")
                print(encoded(registry_input_versions(candidate, identity)).decode(), end="")
            case "hash-profile":
                print(digest(encoded(load(JobProfile, args.profile))))
            case "approve-job":
                coverage = approve_job(args.build, args.actor, args.expected_sha256, args.profile, args.intake_review)
                print(f"Approved job profile. Review {args.build / 'job-review' / 'coverage-report.json'}.")
                for label, ids in (("Required gaps", coverage.required_gaps), ("Hard gates", coverage.hard_gates_to_review)):
                    if ids:
                        print(f"{label}: {', '.join(ids)}")
            case "review-draft":
                result = review_draft(
                    args.build, args.profile, args.candidate, args.selection, args.output_dir, args.pdf_font,
                )
                if machine:
                    json_output(result)
                else:
                    print(f"Private review copy: {args.output_dir.resolve()}")
            case "preview":
                preview_sha = preview(
                    args.build, args.accept_gap, args.pdf_font, args.eligibility,
                    included_evidence_ids=tuple(args.include_evidence),
                )
                if machine:
                    json_output(build_status(args.build))
                else:
                    print(f"Review the draft files in {args.build / 'preview'}.")
                    print("Review final-coverage.json and eligibility-review.json before release.")
                    print(f"Preview SHA-256: {preview_sha}")
            case "approve-resume":
                output = release(args.build, args.actor, args.expected_sha256, args.visual_reviewed,
                                 args.docx_pages, args.accept_gap)
                print(f"Released: {output.resolve()}")
            case "schemas":
                args.output.mkdir(parents=True, exist_ok=True)
                for name, model in {**SCHEMAS, "evidence-registry": EvidenceRegistry}.items():
                    write_json(args.output / f"{name}.schema.json", {
                        "$schema": "https://json-schema.org/draft/2020-12/schema", **model.model_json_schema(),
                    })
    except ValidationError as error:
        if machine:
            json_output({"state": "error", "error": {"code": "invalid_data", "message": "Review the input or saved build data."}})
        else:
            print(f"Invalid data ({error.error_count()} fields or constraints).", file=sys.stderr)
            for finding in error.errors(include_input=False, include_context=False, include_url=False):
                path = ".".join(map(str, finding["loc"])) or "document"
                print(f"  {path}: {finding['msg']}", file=sys.stderr)
        return 1
    except PackageNotFoundError:
        message = "Document dependencies are missing. Install the documents extra for PDF or DOCX."
        if machine:
            json_output({"state": "error", "error": {"code": "missing_document_dependencies", "message": message}})
        else:
            print(message, file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError, KeyError) as error:
        if machine:
            json_output({"state": "error", "error": {"code": "build_stopped", "message": "Review the build locally."}})
        else:
            print(f"Build stopped: {error}", file=sys.stderr)
        return 1
    return 0
