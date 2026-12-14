# Local assistant quickstart

Use `resume-pipeline` from the project's local Python environment. On Windows after setup, the executable is `.venv\Scripts\resume-pipeline.exe`. Agent operations share the same local pipeline as the operator. Start with the synthetic fixture before processing a real posting.

For the Windows browser app, start with [Review assistant suggestions](../README.md#review-assistant-suggestions) and its [JSON template](../src/resume_tailor/web/assistant-template.json). Use the separate [history template](../src/resume_tailor/web/history-template.json) to draft a whole timeline. A suggestion can quote what was supplied to the assistant. The person still checks it against the original source. Keep sensitive inputs local unless the person chooses to share them with a service.

```powershell
$pipeline = ".\.venv\Scripts\resume-pipeline.exe"
$result = & $pipeline build --candidate fixtures/synthetic/candidate.json --identity fixtures/synthetic/identity.json --registry fixtures/synthetic/evidence-registry.json --job-text fixtures/synthetic/job.txt --title "Operations Analyst" --employer "Example Health Cooperative" --json | ConvertFrom-Json
$build = Join-Path "outputs" $result.build_id
& $pipeline status --build $build --json
```

| Operation | Expected next step |
| --- | --- |
| `doctor --candidate PATH --identity PATH --selection PATH --json` | Check the retained sources, hashes, references, and locators before building. Use `--registry` instead of `--selection` to use the registry's source paths. |
| `locate --source PATH --quote-file PATH --json` | Look up exact wording from a UTF-8 quote file. The result includes the source hash and all matching line spans. Ask the operator when the match is missing or ambiguous. |
| `build --json` | Give the operator the job profile reference and `job_profile_sha256` for review. |
| `builds --output-root PATH --json` | Find saved CLI builds directly under an output folder by ID, state, and next action. |
| `status --build PATH --json` | Follow `next_action`. Wait for the operator at a human review step. |
| `review-draft --build PATH --profile PATH --candidate PATH --selection PATH --output-dir PATH --json` | Present the source-linked draft with the job and evidence decisions. The guarded run stays at its current stage. |
| `prepare-review --build PATH [--profile PATH --candidate PATH --selection PATH --eligibility PATH --intake-review PATH --draft DIR] --json` | Stage proposals for the operator. Never treat a proposal or a marked wording draft as approved. |
| `revise --build PATH --json` | Create a new linked run and prepare review of the affected inputs. |
| `verify-release --build PATH --json` | After publication, report current evidence, canonical replay, artifact integrity and any verified application paths. |

The response includes `schema_version`, a state, and local artifact references relative to the run. Codes and findings identify stages or requirement IDs. Open detailed inputs or resume text only if the operator authorizes it for that job. A generic machine error intentionally omits private exception details. Check the exit code. Exit 2 indicates invalid arguments, exit 1 indicates a stopped operation or a release whose artifact integrity did not verify, and exit 0 indicates a completed command.

Use `eligibility_state` before interpreting the gate ID list. `not_evaluated` means evaluation has yet to occur. `intake_warnings` flags empty extraction or an unrecognized qualification heading with bullets. Always compare the proposed requirements with the supplied source in human job review.

Read `operator_review.items` for exact sources and remaining decisions. Check `operator_review.next_instruction` when present. The operator runs `review --build PATH --actor NAME` interactively, using the same queue path after the guarded preview is generated. Assistants prepare proposals and report status. Leave `review`, `approve-job` and `approve-resume` out of assistant automation. Keep approval permissions separate in any agent adapter.

When `state` is `released`, present `application_files` as the uploadable files. Partial verification can still report correct artifact bytes. Check the state and listed paths even if the command exits successfully.

## Non-employment evidence and intake context

For projects and community work, supply schema-validated `project` or `community` records alongside jobs in the candidate's existing `roles` collection. `evidence.role_id` refers to either kind of record. Do not invent an employer or dates. If a project has a useful shareable link, include the exact HTTPS URL in the retained source span and the sample record. Put the most relevant evidence ID first in the private selection to control the lead section. Job records inside Experience stay reverse chronological.

`status --json` exposes `intake_context` separately from unresolved applicant qualifications and `qualification_routes` for discretionary cross-line equivalents. An employer-discretion route is not a candidate approval. `review-draft --json` can surface literal source/subject cues tagged `review_suggestion_only`; never treat them as direct, approved evidence or a satisfied requirement.
