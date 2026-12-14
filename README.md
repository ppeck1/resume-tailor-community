# Resume Tailor

Resume Tailor turns a job posting and your own career evidence into a targeted résumé. Paste a posting, build a reusable career timeline, and choose which facts support each requirement. Review the exact draft and export a PDF, an editable Word document, and plain text. The browser app runs locally on your computer.

Try the sample posting in the app, or use the command-line practice run for a fully fictional walkthrough from intake to verified export.

- [Open the app](#open-the-app)
- [Change the résumé layout](#change-the-résumé-layout)
- [Where your information goes](#where-your-information-goes)
- [Bulk import your history](#bulk-import-your-history)
- [Try the command-line practice run](#try-the-practice-run)
- [Use your own information](#use-your-own-information)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)

## Open the app

On 64-bit Windows, download **ResumeTailor.exe** and double-click it. The app opens in your browser. Keep the Resume Tailor window open while you work. The executable includes Python and the document tools. [Download ResumeTailor.exe](https://github.com/ppeck1/resume-tailor-community/releases/latest/download/ResumeTailor.exe)

Windows may show a warning because the executable is unsigned. The release page lists the file's SHA-256 checksum if you want to check your download.

If you prefer to run from source, install Python 3.11 or newer, download the project ZIP, and double-click **Start Resume Tailor.cmd** in the extracted folder. First launch installs the app.

### Paste a posting and link evidence

Paste the full posting or drop a text file, fill in the employer and role, and select **Find keywords**. Select **Use a sample posting** to try it with fictional details. Open a keyword to see the original wording, check what type of requirement it is, and link the résumé bullet that supports it.

![Fictional job showing the keyword bank, an eligibility question, and an Excel requirement linked to an inventory-reporting bullet](docs/images/job-keyword-bank.png)

### Build your career history

Save your name and contact lines, then add roles and what you did. Use a year or month when that is all you know. The tool and result are optional. Add education or licenses when relevant, or import multiple records together. Select the bullets that belong in this résumé.

![Fictional timeline with the current role first, two evidence bullets, and the JSON import menu](docs/images/career-history.png)

### Review the exact draft and download

Answer the must-meet questions and check the job requirements and work history. Select **Make a preview**. Check the PDF and open the Word preview in Word to see how many pages it has. Review any job requirements you left out, then approve that version.

![Fictional PDF preview next to the Word page count and exact-layout confirmation](docs/images/review-preview.png)

After verification, use the **Download PDF** or **Download Word** button.

![Verified export screen showing the PDF, Word, and text download buttons](docs/images/verified-downloads.png)

## Change the résumé layout

In **Review & export**, open **Change the résumé layout**. Drag Experience, Education, and Licenses into the order you want, or use **Move up** and **Move down**. The quick choices put Experience or Licenses first.

Your name and contact details stay at the top. The sections flow down the page within fixed margins, and empty sections stay off the résumé. Make a new preview after moving a section. Both the PDF and Word file follow the order you approve.

![Résumé layout controls with move buttons and the reordered working draft](docs/images/section-layout.png)

## Where your information goes

Open **Your information** to see the folder the app uses. The usual Windows location is `%LOCALAPPDATA%\Resume Tailor`. It holds your timeline, one active application, job postings, answers, and a record of previews and exports. Changing the posting clears the old job-specific links and answers. It keeps your history available for the next application.

The app reads the posting and makes the résumé on your computer. It sends nothing to an employer or an AI service. When you download a PDF or Word file, your browser saves a copy. You decide where to send that file.

Use **Download history backup** to save a JSON copy of your contact details, roles, bullets, education, and licenses. The backup leaves out job postings and review decisions. To open a separate practice workspace, use `ResumeTailor.exe --workspace private/practice` from PowerShell.

## Bulk import your history

In **Career history → Import career history from JSON**, select **Download JSON template**. Replace the fictional values, then choose your completed file or paste its contents and select **Import history**. [View the example template](src/resume_tailor/web/history-template.json)

- Keep `"schema_version": 1`. Set `name` to the same name used in this workspace and include up to six résumé contact lines.
- Add one object per job in `roles`. Use `YYYY`, `YYYY-MM`, or `YYYY-MM-DD` dates. Set `end` to `null` only for a current role.
- Put each bullet under the relevant role's `evidence` list. Supply the action and add a tool or result when the source supports it.
- In `credentials`, use `education` or `licensure` and give the display wording you want. Leave license numbers out of the display text.

Identical roles, bullets, contact lines, and credentials are reused on repeated imports. Imported evidence appears in your timeline for review. You choose which facts to link or include for each job. If you use an assistant to format the JSON, ask it to preserve the facts and flag missing dates for your review.

## Try the practice run

**You’ll need** Windows, Python 3.11 or newer, and Microsoft Word or another word processor that can open DOCX and show pagination. On GitHub, select **Code → Download ZIP**, extract it, and open PowerShell in the extracted folder. If you already use Git, you can clone the repository instead.

### 1. Install

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[documents]"
$tailor = ".\.venv\Scripts\resume-pipeline.exe"
& $tailor --help
```

Use `py -3` in place of `python` for the first two commands if your Windows installation uses the Python Launcher. You can run the commands directly without activating the virtual environment.

### 2. Open a fictional review

Paste this block into the same PowerShell window. It gives each practice run its own folder under `outputs`.

```powershell
$demo = Join-Path "outputs" ("practice-" + [guid]::NewGuid().ToString("N").Substring(0,8))
New-Item -ItemType Directory -Force -Path "outputs" | Out-Null
Copy-Item "fixtures/synthetic" $demo -Recurse -ErrorAction Stop
$run = & $tailor build --candidate "$demo/candidate.json" --identity "$demo/identity.json" --job-text "$demo/job.txt" --title "Operations Analyst" --employer "Example Health Cooperative" --format pdf,docx,txt --output-root "$demo/builds" --json | ConvertFrom-Json
$build = Join-Path "$demo/builds" $run.build_id
& $tailor prepare-review --build $build --selection "$demo/selection.json" --eligibility "$demo/eligibility-review.example.json"
& $tailor status --build $build
```

The queue shows the posting and its classified requirements, the evidence files and line numbers, and a fictional certification proposal. Experience with Epic is a required item in this example. The selected evidence leaves it as a gap.

### 3. Review, inspect, then export

```powershell
& $tailor review --build $build --actor "Practice reviewer"
```

1. Use the queue’s paths to compare the job profile and the selected claims with their sources. Confirm the job profile, the evidence and contact details, and the fictional eligibility proposal. The command stops after generating a preview.
2. Open the preview PDF and DOCX from the paths printed in the queue. Check the wording, order, and links. In Word, use **Print Layout** and check the page count in the status bar. The sample PDF fits on one page. Enter the Word count you actually see.
3. Run the same `review` command again. Acknowledge the example’s Epic gap, enter the Word page count, and approve the displayed preview if it looks right.

```powershell
& $tailor verify-release --build $build
```

Your upload files are the paths labeled **Verified application file**. They live in the build’s `release/application` folder. Release verification checks the files and their approval history. The CLI has no employer submission step.

If you close the terminal, reopen it in the project folder, set `$tailor` again, and set `$build` to the original absolute path printed by the queue. Run `review` again. It resumes recorded decisions while the inputs match.

## Use your own information

Work in a local folder under `private/`, which Git ignores. One person can reuse a source file and candidate record across multiple applications. Keep each job posting in its own UTF-8 text file.

| File | What to put in it |
| --- | --- |
| `identity.json` | Your name and the contact details you actually want on an application. Keep the same `candidate_id` as the candidate record. |
| `attestation.txt` | Your verified career facts, one role record or claim per line. Write role titles, employers, and dates as they should appear. Use `Present` for a current role. |
| `candidate.json` | Roles, claims, optional credentials, and source references. Start with the [fictional candidate](fixtures/synthetic/candidate.json) as a format example. Replace all sample records. |
| `selection.json` | The evidence and credential IDs you want in this résumé. The values in `sources` are paths relative to this file. See the [fictional selection](fixtures/synthetic/selection.json). |
| `job.txt` | The full text of the actual posting, including requirements, location, and schedule. |

1. Paste your facts into the source file. For each role and claim in `candidate.json`, set the correct `source_id` and `locator` such as `line 2`. The displayed claim must appear in that source. Use `status: "review"` and `allowed_uses: ["reference"]` for new claims and credentials. Put a `direct_support` concept on a claim only if the source actually supports it. Credentials can use a verified display line such as a degree or license description. Omit document and license numbers from résumé text.
2. Put the source’s SHA-256 in `candidate.json`, in the format `sha256:<lowercase hex>`. In PowerShell, use `"sha256:" + (Get-FileHash "private/my-profile/attestation.txt" -Algorithm SHA256).Hash.ToLowerInvariant()`. Update it whenever the source bytes change.
3. Run `build` as in the demo, pointing to your own candidate, identity, posting, title, and employer. Use a private output folder. Run `prepare-review --build $build --selection "private/my-profile/selection.json"`. For a new profile, the queue creates the approval registry after you confirm the exact source versions. The demo’s registry and eligibility file are for the fictional candidate and posting.
4. Check `status` and compare the proposed requirements against the complete posting. If you need a corrected profile, copy `job-profile.json`, preserve each exact quote and its character offsets, and pass the copy to `prepare-review --profile PATH` on a fresh build or revision. Optional `--intake-review` and `--eligibility` proposal files follow the [schemas](schemas). Run `review` locally to decide any hard gates, then follow the same two-stage preview and export process as the practice run.

A local assistant can help format records and identify questions. You decide what your evidence supports and approve the files. See the [local assistant quickstart](docs/assistant-quickstart.md) for the structured commands.

## How it works

| Stage | What the program does |
| --- | --- |
| `build` | Saves a snapshot of the posting and proposes requirements from headings and exact text spans. Duties, preferred traits, and eligibility gates are tracked separately. |
| `prepare-review` and `status` | Assemble the job, evidence, eligibility, and layout queue. A prepared selection and an optional marked wording draft can be used for review. |
| `review` | Checks retained source hashes and line spans, records the decisions you confirm, and renders a preview. Matching uses approved concepts and selected claims. Résumé claims use the wording from your evidence. |
| Final approval | Binds approval to the exact preview. Current roles appear first, followed by past roles ordered by most recent end date. The PDF page limit is checked automatically. You inspect Word pagination and layout. |
| `verify-release` | Checks the approved file inventory, hashes, current evidence, and whether retained inputs reproduce the approved content. A byte match alone can give a partial result if the retained inputs are missing. |

## Troubleshooting

| What you see | What to check |
| --- | --- |
| Python or the executable can’t be found | Open PowerShell in the extracted folder. Check `python --version` or `py -3 --version`, install the project into `.venv`, and set `$tailor` again after reopening the terminal. |
| `resolve_job_intake` or unresolved posting spans | Look at the listed quotes. Some headings, combined qualifications, or location conditions need manual classification. Correct the proposed profile with the original quotes and offsets. |
| `resolve_stale_or_revoked_evidence`, source hash error, or incorrect locator | Check the source path, file hash, and exact line. Review the corrected versions in a fresh revision. Revoked claims need valid replacement evidence to return to a résumé. |
| An unmet or unresolved hard gate | Check the exact requirement and the proposed proof. Record `unmet` or `unknown` when appropriate. The release stays blocked. Acknowledging an ordinary coverage gap does not clear a hard gate. |
| A required gap appears | Check whether your source supports it. Add evidence and review a new preview if you have it, or acknowledge the gap and keep the unsupported claim out of the résumé. |
| Preview is too long or PDF font loading fails | Windows export uses Arial by default. Use a narrower selection or request a two-page revision if appropriate. Check the actual Word layout before approving. |
| `review` asks for an interactive terminal | Run it directly in PowerShell. Piped input and automated approval are outside this workflow. |
| The preview changed, release verification is partial, or files are missing | Check `status` and `verify-release`. A revision generates a new preview for approval. Keep the original build and retained evidence together. Use only files listed as verified. |

`revise --build PATH` creates a linked run. Use the target build path from the queue once a guarded build exists. Supply `--reopen-job-review` to correct approved intake or `--page-limit 2` for a two-page draft. Prepare the queue again and review the new preview.

### Limits

Resume Tailor reads pasted job text. It has no built-in web scraper, model provider, applicant-tracking-system score, or application submission. It cannot verify whether an employer will accept an equivalency or whether a credential is still active. Federal postings are routed to manual review. Windows is the tested platform.

The project runs locally after installation. Keep personal records and generated files under `private/` or `outputs/`. A draft, review queue, registry, or audit file can contain sensitive information. Share the verified résumé files with employers.

## Development

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install -e ".[documents,dev]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

The Windows workflow tests the CLI and release review, document exports, rejection of stale evidence, and schema consistency. Run `resume-pipeline schemas --output schemas` after changing a data contract. Keep development examples fictional.

### Build the Windows executable

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install -e ".[documents,windows-build]"
.\scripts\build-windows.ps1
```

The build writes `dist/ResumeTailor.exe` and `dist/THIRD-PARTY-NOTICES.txt`. The executable is built with [PyInstaller](https://pyinstaller.org/en/stable/usage.html).
