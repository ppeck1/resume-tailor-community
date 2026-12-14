# Resume Tailor

Resume Tailor turns a job posting and your own career evidence into a targeted résumé. Paste a posting, build a reusable career timeline, and choose which facts support each requirement. Review the exact draft and export a PDF, an editable Word document, and plain text. The browser app runs locally on your computer.

Try the full practice application in the app before adding your own information. The command line also has a fictional walkthrough.

- [Open the app](#open-the-app)
- [Try the practice application](#try-the-practice-application)
- [Walkthrough with a real job listing](#walkthrough-with-a-real-job-listing)
- [Check job alignment](#check-job-alignment)
- [Add projects and a portfolio](#add-projects-and-a-portfolio)
- [Change the résumé layout](#change-the-résumé-layout)
- [Where your information goes](#where-your-information-goes)
- [Review assistant suggestions](#review-assistant-suggestions)
- [Bulk import your history](#bulk-import-your-history)
- [Try the command-line practice run](#try-the-practice-run)
- [Use your own information](#use-your-own-information)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)

## Open the app

The current Windows download is **0.5.0**. The walkthrough below covers the newer **0.6.0** release candidate. To try the latest workflow, run from source using the steps below or [build the Windows executable](#build-the-windows-executable).

On 64-bit Windows, download **ResumeTailor.exe** and double-click it. The app opens in your browser. Keep the Resume Tailor window open while you work. The executable includes Python and the document tools. [Download ResumeTailor.exe](https://github.com/ppeck1/resume-tailor-community/releases/latest/download/ResumeTailor.exe)

Windows may show a warning because the executable is unsigned. The release page lists the file's SHA-256 checksum if you want to check your download.

If you prefer to run from source, install Python 3.11 or newer, download the project ZIP, and double-click **Start Resume Tailor.cmd** in the extracted folder. First launch installs the app.

## Try the practice application

1. On **Job posting**, select **Try the practice application**. It opens another tab with a fictional job, career history, and project.
2. Link the Excel requirement to the inventory bullet. In **Career history**, choose whether to include the example project. In **Review & export**, answer the schedule question as Morgan and check the facts.
3. Under **Files to download**, choose **PDF only** for the shortest path. Select **Make a preview**, inspect the PDF, and select **Approve and make PDF**. The download is `practice-resume.pdf` and contains fictional details. To try both formats, choose **PDF and Word** and check the Word page count before approving.

Use **Back to my workspace** to return to your own work. Practice has its own folder and its own reset button.

## Walkthrough with a real job listing

This 0.6.0 simulation follows the remote **RN Clinical Documentation Informaticist** opening at Northern Arizona Healthcare, requisition 2026-23405. The screenshots show the original review simulation using a short summary of the posting and publicly available career facts. Phone, street address, and private records were removed before capture. Paste the full employer posting for your own application and follow the steps below for the current controls. [Employer posting](https://careers-nahealth.icims.com/jobs/23405/rn-clinical-documentation-informaticist---remote-%28see-full-posting-for-eligible-states%29/job?in_iframe=1) · [Public portfolio](https://ppeck.me/)

### 1. Set up your history

Open the app and choose **Career history**. Add your contact details and roles, or import a filled-in [history template](src/resume_tailor/web/history-template.json) under **Import career history from JSON**. Add education, licenses, and relevant projects. Save a backup from **Your information** so you can reuse the same history for the next job.

![Career history and public portfolio link, with phone and street address replaced by text labels](docs/images/nah-setup.png)

### 2. Paste the posting and match your experience

In **Job posting**, add the employer, title, and posting text, then select **Find keywords**. Pick a requirement or duty, choose a saved bullet that supports it, and select **Link this bullet**. Check **Include this bullet in the draft** if you want it in this résumé. The example links experience creating reusable Epic templates to the documentation improvement duty.

![The keyword bank connects an Epic documentation bullet to a duty in the example posting](docs/images/nah-keyword-bank.png)

### 3. Review gaps and must-meet questions

Select **Check alignment** to see which items have linked bullets included. The score shown here uses the condensed example. The simulation leaves formal coding and MS-DRG work unlinked. Under **Review & export**, review the residence, education, and RN license requirements. The posting describes a timed CCDS requirement, so the simulation leaves its applicability for the applicant to clarify.

![Alignment for the condensed example, with separate must-meet questions and evidence gaps](docs/images/nah-alignment.png)

![Working résumé draft and the unanswered CCDS question before the approval stage](docs/images/nah-review.png)

### 4. Preview and download after approval

Once you have reviewed the requirements and recorded your own answers, choose **PDF only** or **PDF and Word** and select **Make a preview**. Check the text, order, and links. If you chose Word, open its preview and report the page count. After you approve that exact version, use **Download PDF** under **PDF ready to upload**. The Northern Arizona Healthcare simulation stopped at private review. The [fictional download example](#review-the-exact-draft-and-download) shows the final screen.

## Use your own posting

### Paste a posting and link evidence

Paste the full posting or drop a text file, fill in the employer and role, and select **Find keywords**. Select **Use a sample posting** to try it with fictional details. Open a keyword to see the original wording, check what type of requirement it is, and link the résumé bullet that supports it.

![Fictional job showing the keyword bank, an eligibility question, and an Excel requirement linked to an inventory-reporting bullet](docs/images/job-keyword-bank.png)

For your next listing, use **Start a new application** on the Job posting page. It clears the old posting, links, and answers. You can keep your selected bullets, education, and licenses. Your career history stays saved. Open **Recent downloads** to retrieve up to 10 verified résumés by employer and job title.

### Build your career history

Save your name and contact lines, then add roles and what you did. Use a year or month when that is all you know. The tool and result are optional. Add education or licenses when relevant, or import multiple records together. Select the bullets that belong in this résumé.

![Fictional timeline with the current role first, a project with a public link, and its selected bullet](docs/images/career-history.png)

## Check job alignment

Choose **Check alignment** after saving the posting, or open **Job alignment** in **Review & export**. The score shows how many parts of the posting have a linked bullet included in this résumé. Each required item counts twice. Nice-to-haves and duties count once. Must-meet questions appear separately. The score is a way to review your draft. Employers may screen for other things.

Use **Review the next required gap** (or **Review the next suggestion**) near the score. The app can point to a saved bullet that names the same tool, or let you include a bullet you already linked. A suggested match only earns points after you link it and include the bullet. Check that the bullet supports the whole requirement before linking it. Leave out claims you cannot support.

![Fictional alignment score with a SQL bullet suggestion and a separate must-meet question](docs/images/job-alignment.png)

## Add projects and a portfolio

Use **Career history → Add a project** for work you want to show separately from paid jobs. Enter a title, choose Project or Community work, and add a public HTTPS link if you have one. Save at least one bullet about your work and check **Include in this résumé**. Use **Résumé contact details → Portfolio or GitHub link** for a link next to your contact details. Check that a recipient can open the links before approving. Resume Tailor doesn't fetch the pages.

## Review the exact draft and download

1. Answer the must-meet questions and check the selected work history. If the posting offers alternatives, select the exact option you meet and attach the matching education record or career bullet. Options marked **manual review** need clarification. Choose **I’m not sure** to leave the question open.
2. Under **Files to download**, choose **PDF only** or **PDF and Word**. Select **Make a preview** and check the wording, links, and layout in the selected files. Changing the format requires a fresh preview and approval.
3. For **PDF only**, confirm the layout and select **Approve and make PDF**. For **PDF and Word**, open the Word copy in Microsoft Word and enter the total shown in the status bar. If it says “Page 1 of 2,” choose **2 pages**. If Word is over the limit, select **Shorten résumé** and review a fresh preview. [Where to find the page count in Word](https://support.microsoft.com/en-us/accessibility/word/use-a-screen-reader-to-explore-and-navigate-word)

![Fictional PDF preview next to the Word page count and exact-layout confirmation](docs/images/review-preview.png)

When the screen says **PDF ready to upload**, use **Download PDF**. Look for `Employer-Role-Resume.pdf` in your browser's downloads. Files with `-Preview` in the name are the review copies. Use the Word download if the employer asks for a DOCX. The practice application adds `practice-` to the filenames.

![Final screen showing the named PDF ready to upload, with Word and text downloads in a separate panel](docs/images/verified-downloads.png)

On **Job posting**, open **Recent downloads** to retrieve a finished résumé after starting another application. The app checks each release again before listing it or serving the file. It shows the formats you originally approved. Drafts and releases that fail verification stay out of the list.

![Recent downloads showing a fictional PDF-only release after starting a new application](docs/images/recent-downloads.png)

### If the résumé is too long

The review screen shows how many pages the PDF needs and keeps the selected items visible. **Consider leaving these out** puts longer, unlinked bullets first. The app marks items linked to required qualifications or used to support a must-meet answer. Uncheck what you can leave out, then make a new preview. If the PDF needs exactly two pages, **Use two pages** is available with a one-page limit. Removed selections stay in Career history. The edited version needs its own preview and approval.

![Page count with a list of selected bullets you can leave out](docs/images/page-fit.png)

If Word runs over the limit even when the PDF fits, the same trimming controls are available from the Word page check.

![Word page count over the limit, with a choice of bullets to leave out before making a fresh preview](docs/images/word-page-recovery.png)

## Change the résumé layout

In **Review & export**, open **Change the résumé layout**. Drag Experience, Projects, Education, and Licenses into the order you want, or use **Move up** and **Move down**. The quick choices put Experience or Licenses first. Projects appears when you add your first project.

Your name and contact details stay at the top. The sections flow down the page within fixed margins, and empty sections stay off the résumé. Make a new preview after moving a section. Both the PDF and Word file follow the order you approve.

In the same panel, choose a font and set separate colors for headings and body text. The heading color also applies to links. Save the appearance and review the new PDF and Word preview. A very light color is rejected so the résumé stays readable on white. Word needs the chosen font installed to display it as intended.

![Résumé layout controls with a Georgia font and separate heading and body colors](docs/images/resume-appearance.png)

![Résumé layout controls with move buttons and the reordered working draft](docs/images/section-layout.png)

## Where your information goes

Open **Your information** to see the folder the app uses. The usual Windows location is `%LOCALAPPDATA%\Resume Tailor`. It holds your timeline, one active application, job postings, answers, and a record of previews and exports. Changing the posting clears the active job-specific links and answers. Previous verified exports remain available locally under **Recent downloads**.

The app reads the posting and makes the résumé on your computer. It sends nothing to an employer or an AI service. When you download a PDF or Word file, your browser saves a copy. You decide where to send that file.

Use **Download history backup** to save a JSON copy of your contact details, roles, projects, bullets, education, and licenses. The backup leaves out job postings and review decisions. The practice application has a separate `practice` subfolder.

## Review assistant suggestions

Download the [assistant template](src/resume_tailor/web/assistant-template.json) under **Assistant suggestions**. An assistant can prepare a bullet for a saved role or project, quote a requirement from the posting, or suggest a match between a requirement and a saved bullet. If you need to load a whole career history, use the bulk import below.

Ask for the exact saved title and organization, the source name and wording behind each proposed bullet, and exact quotes from the posting. Share only information you want that assistant service to receive. Resume Tailor doesn't call any assistant service.

Paste the returned JSON or choose the file, then select **Review suggestions**. The app labels quotes it found in the posting. For quotes supplied by the assistant, check your original notes before adding the bullet. The app also flags suggestions that add a must-meet question. Added bullets in Career history still need your review and selection. A proposed match you accept links and includes an existing bullet. Job eligibility and final approval remain your decisions.

![Assistant suggestions screen showing proposed changes, source excerpts, and boxes for choosing what to add](docs/images/assistant-suggestions.png)

## Bulk import your history

In **Career history → Import career history from JSON**, select **Download JSON template**. Replace the fictional values, then choose your completed file or paste its contents and select **Import history**. [View the example template](src/resume_tailor/web/history-template.json)

- Keep `"schema_version": 1`. Set `name` to the same name used in this workspace and include up to six résumé contact lines.
- Add one object per job in `roles`. Use `YYYY`, `YYYY-MM`, or `YYYY-MM-DD` dates. Set `end` to `null` only for a current role.
- Use `projects` for work samples. Enter the title, `kind` (`project` or `community`), optional HTTPS `url`, and bullets under `evidence`. You can also include a `portfolio` link. These fields are optional.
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

If you lost the build path, run `& $tailor builds --output-root "$demo/builds"` to see each build ID, status, and next action.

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

Before building, run `doctor` to check source hashes, references and locators. Use `locate` to find where exact wording appears in a retained source.

```powershell
& $tailor doctor --candidate fixtures/synthetic/candidate.json --identity fixtures/synthetic/identity.json --selection fixtures/synthetic/selection.json
& $tailor locate --source fixtures/synthetic/attestation.txt --quote "Fictional"
```

A quote can appear in several places. Compare the returned lines and choose the span that supports the claim. A successful source check means the saved records agree, and the person reviewing them still confirms the underlying facts.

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
| Preview is too long | In the app, shorten the selection or change the limit and make a new preview. In the CLI, automatic selection uses a rough budget before rendering, and the measured PDF page count controls what passes. |
| PDF font loading fails | Windows export uses Arial by default. Install Arial on Windows or pass an existing TrueType file to the CLI with `--pdf-font`. |
| `review` asks for an interactive terminal | Run it directly in PowerShell. Piped input and automated approval are outside this workflow. |
| The preview changed, release verification is partial, or files are missing | Check `status` and `verify-release`. A revision generates a new preview for approval. Keep the original build and retained evidence together. Use only files listed as verified. |

`revise --build PATH` creates a linked run. Use the target build path from the queue once a guarded build exists. Supply `--reopen-job-review` to correct approved intake or `--page-limit 2` for a two-page draft. Prepare the queue again and review the new preview.

### Limits

Resume Tailor reads pasted job text. It has no built-in web scraper, model provider, applicant-tracking-system score, or application submission. It cannot verify whether an employer will accept an equivalency or whether a credential is still active. Federal postings are routed to manual review. Windows is the tested platform.

On Windows the release can hold a file handle that blocks registry changes while it verifies and copies files. The hash checks still run on other operating systems. The Windows file lock is unavailable there.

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

The build writes `dist/ResumeTailor.exe`, `dist/LICENSE.txt`, and `dist/THIRD-PARTY-NOTICES.txt`. The executable is built with [PyInstaller](https://pyinstaller.org/en/stable/usage.html).

If another version is running, build into a different folder with `-DistPath outputs/0.6.0`. To exercise the packaged app in an isolated fictional workspace, run `python scripts/smoke-windows-exe.py dist/ResumeTailor.exe`.

See [Changes](CHANGELOG.md) for what is in each version.

## License

Resume Tailor uses the [MIT License](LICENSE). Bundled components use their own licenses, listed in `THIRD-PARTY-NOTICES.txt` with the Windows download.
