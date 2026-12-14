"""Exercise the packaged app with fictional data, outside the source checkout."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def wait_for_address(process, output: Path) -> str:
    deadline = monotonic() + 45
    while process.poll() is None and monotonic() < deadline:
        match = re.search(r"^Resume Tailor: (http://127[.]0[.]0[.]1:[0-9]+)$",
                          output.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        if match:
            return match[1]
        sleep(0.1)
    raise RuntimeError("The executable did not open the local workspace.")


def check_application(address: str) -> None:
    with urlopen(address, timeout=15) as page:
        token = re.search(rb'name="local-session" content="([a-f0-9]+)"', page.read())
    assert token, "The executable did not include the browser app."

    def get(path):
        with urlopen(address + path, timeout=25) as response:
            return json.load(response)

    def post(path, payload):
        request = Request(address + path, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "Origin": address,
                                   "X-Resume-Tailor-Session": token[1].decode()})
        with urlopen(request, timeout=30) as response:
            return json.load(response)

    def document(stage, identifier, extension):
        with urlopen(f"{address}/files/{stage}/{identifier}/{extension}", timeout=25) as response:
            return response.headers["Content-Disposition"], response.read()

    main = get("/api/state")
    practice = get("/practice/api/state")
    assert main["draft"]["name"] == "" and practice["practice"]
    draft = deepcopy(practice["draft"])
    draft["posting"]["text"] += (
        "\n\nRequired qualifications:\n"
        "- Associates RN, RHIA/RHIT, or Bachelor's degree with experience in coding - Required\n"
        "- Current RN license (does not have to be Arizona) required.\n"
    )
    draft["credentials"] = [
        {"id": "fixture-adn", "kind": "education", "text": "Associate Degree in Nursing, Fictional College"},
        {"id": "fixture-rn", "kind": "licensure", "text": "Current unrestricted Ohio registered nurse license"},
    ]
    previous = post("/api/draft", {"version": main["version"], "draft": draft})
    required = next(term["id"] for term in previous["job"]["terms"] if term["kind"] == "required")
    gate = next(term["id"] for term in previous["job"]["terms"] if term["kind"] == "hard_gate")
    education = next(term for term in previous["job"]["terms"] if term["alternatives"])
    route, *other_routes = education["alternatives"]
    assert route["quote"] == "Associates RN" and route["kind"] == "education" and route["requires_rn_license"]
    assert all(option["kind"] == "manual_compound" for option in other_routes)
    licensure = next(term["id"] for term in previous["job"]["terms"] if term["credential_kind"] == "licensure")
    draft["links"] = {required: "inventory-reports"}
    draft["selected"] = ["inventory-reports", "stockroom-checklist"]
    draft["gates"] = {gate: {"outcome": "met", "basis": "candidate_attestation",
                            "rationale": "Fictional applicant can work the requested schedule."},
                      education["id"]: {"outcome": "met", "basis": "approved_credential",
                                        "reference": "fixture-adn", "alternative_id": route["id"],
                                        "rationale": "I checked the selected credential against the posting."},
                      licensure: {"outcome": "met", "basis": "approved_credential", "reference": "fixture-rn",
                                  "rationale": "I checked the selected credential against the posting."}}
    draft["style"] = {"font": "Arial", "heading_color": "#6A2156", "body_color": "#203246"}
    missing_status = deepcopy(draft)
    missing_status["credentials"][1]["text"] = "Ohio registered nurse license"
    try:
        post("/api/draft", {"version": previous["version"], "draft": missing_status})
    except HTTPError as error:
        assert error.code == 400 and "Verify its status" in json.load(error)["error"]
    else:
        raise AssertionError("A license without current status must fail when saving the answer.")
    assert get("/api/state")["version"] == previous["version"]
    state = post("/api/draft", {"version": previous["version"], "draft": draft})
    assert state["job"]["alignment"]["score"] == 67
    version = state["version"]
    review = post("/api/preview", {"version": version, "reviewed_job": True, "reviewed_evidence": True,
                                   "reviewed_eligibility": True})["review"]
    assert review["state"] == "preview" and review["pdf_pages"] == 1
    identifier = review["id"]
    binding = {"version": version, "preview_sha256": review["preview_sha256"]}
    pdf_header, pdf = document("preview", identifier, "pdf")
    word_header, word = document("preview", identifier, "docx")
    assert pdf_header.startswith("inline;") and "-Preview.pdf" in pdf_header and pdf.startswith(b"%PDF")
    assert "-Preview.docx" in word_header and word.startswith(b"PK")

    state = post("/api/word-fit", {**binding, "pages": 3})
    assert state["review"]["state"] == "word_too_long"
    release = {**binding, "approved_layout": True, "acknowledged_gaps": True, "word_pages": 1}
    try:
        post("/api/release", release)
    except HTTPError as error:
        assert error.code == 400 and "over the page limit" in json.load(error)["error"]
    else:
        raise AssertionError("A Word overflow must block release.")

    # The actual Word page check is performed by a person. Here, simulate
    # correcting the observed count and approving that same reviewed version.
    assert post("/api/word-fit", {**binding, "pages": None})["review"]["state"] == "preview"
    final = post("/api/release", release)["review"]
    assert final["state"] == "released"
    assert final["pdf_name"] == "Fictional-Northfield-Co-op-Operations-Coordinator-Resume.pdf"
    final_header, final_pdf = document("release", identifier, "pdf")
    assert final_header == f'attachment; filename="{final["pdf_name"]}"'
    assert final_pdf == pdf and document("release", identifier, "docx")[1] == word
    draft["export_mode"] = "pdf"
    version = post("/api/draft", {"version": version, "draft": draft})["version"]
    pdf_review = post("/api/preview", {"version": version, "reviewed_job": True, "reviewed_evidence": True,
                                      "reviewed_eligibility": True})["review"]
    assert pdf_review["formats"] == ["pdf"] and pdf_review["id"] != identifier
    pdf_release = post("/api/release", {"version": version, "preview_sha256": pdf_review["preview_sha256"],
                                        "approved_layout": True, "acknowledged_gaps": True})["review"]
    assert pdf_release["state"] == "released" and pdf_release["formats"] == ["pdf"]
    pdf_only = document("release", pdf_release["id"], "pdf")
    assert pdf_only[1].startswith(b"%PDF")
    assert not post("/api/new-application", {"version": version})["draft"]["posting"]["text"]
    recent = get("/api/recent-releases")["releases"]
    assert [item["id"] for item in recent] == [pdf_release["id"], identifier]
    assert document("release", pdf_release["id"], "pdf") == pdf_only
    assert document("release", identifier, "docx")[1] == word
    assert get("/practice/api/recent-releases")["releases"] == []
    assert get("/practice/api/state") == practice


def main() -> None:
    executable = Path(sys.argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix="rt-") as directory:
        root = Path(directory)
        copy = root / "ResumeTailor.exe"
        shutil.copyfile(executable, copy)
        system = Path(os.environ["SystemRoot"])
        env = {key: value for key, value in os.environ.items()
               if key.upper() not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PATH", "LOCALAPPDATA"}}
        env["PATH"] = os.pathsep.join((str(system / "System32"), str(system)))
        env["LOCALAPPDATA"] = str(root / "app-data")
        log = root / "output.txt"
        with log.open("wb") as output:
            process = subprocess.Popen([str(copy), "--no-browser"], cwd=root, env=env,
                                       stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                check_application(wait_for_address(process, log))
            finally:
                if process.poll() is None:
                    subprocess.run([str(system / "System32" / "taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
                                   capture_output=True, timeout=10, check=False)
                    process.wait(timeout=10)
    print("Standalone Windows app passed nursing credential review, Word recovery, PDF-only approval, and download history.")


if __name__ == "__main__":
    main()
