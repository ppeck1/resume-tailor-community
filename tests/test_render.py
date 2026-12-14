"""Regression checks for both document exports, using fictional evidence only."""

from importlib.util import find_spec

import pytest

from resume_tailor.contracts import Claim, Credential, Experience, ResumeContent, Role
from resume_tailor.pipeline import default_bold_font, default_font
from resume_tailor.render import (
    PRIVATE_LABEL, canonical_lines, presentation_rows, verify_docx, verify_pdf, write_docx, write_pdf,
)


def resume(roles=5, per_role=2):
    claim = (
        "Coordinated review of fictional records with a cross-functional group, "
        "documented exceptions in the operating log, and confirmed follow-up with each owner."
    )
    experience = tuple(
        Experience(
            role=Role(
                id=f"role-{i}", organization=f"Fictional Health Cooperative {i}",
                official_title=f"Operational Review Coordinator {i}",
                start_date="2022-01-17" if i == 0 else "2018",
                end_date=None if i == 0 else "2021-11", source_id="source", locator="L1",
            ),
            claims=tuple(
                Claim(evidence_id=f"claim-{i}-{j}", source_id="source", locator="L1",
                      requirement_ids=(), text=f"{claim} Workflow record {i}-{j}.")
                for j in range(per_role)
            ),
        )
        for i in range(roles)
    )
    return ResumeContent(
        candidate_id="fictional", display_name="Alex Martín",
        contacts=("Example, OH", "alex@example.org", "555-0100", "https://example.org/work?q=1&view=2"),
        experience=experience,
        credentials=(
            Credential(
                id="test-license", kind="licensure", text="Fictional credential for export testing",
                source_id="source", locator="L1", status="approved", allowed_uses=("resume",),
            ),
        ),
    )


def test_layout_preserves_claims_and_keeps_review_label_private():
    content = resume()
    rows = presentation_rows(content)
    claims = [claim.text for entry in content.experience for claim in entry.claims]
    assert [row.parts[0].text for row in rows if row.kind == "claim"] == claims
    assert [row.text for row in rows if row.kind == "section"] == ["Licensure", "Experience"]
    assert rows[1].text == "Example, OH  /  alex@example.org  /  555-0100"
    assert rows[2].text == content.contacts[-1]
    assert PRIVATE_LABEL not in [row.text for row in rows]
    assert presentation_rows(content, private=True)[1].text == PRIVATE_LABEL
    assert "Fictional Health Cooperative 0  /  Jan 2022 - Present" in [row.text for row in rows]
    assert "Fictional Health Cooperative 1  /  2018 - Nov 2021" in [row.text for row in rows]
    assert "2022-01 - Present" in canonical_lines(content)
    assert canonical_lines(content)[1:5] == list(content.contacts)


@pytest.fixture
def font():
    if not default_font().is_file() or not all(find_spec(dep) for dep in ("docx", "pypdf", "reportlab")):
        pytest.skip("document renderer dependencies or TrueType font unavailable")
    return default_font()


def test_document_exports_have_selectable_text_and_consistent_structure(tmp_path, font):
    from docx import Document
    from pypdf import PdfReader

    rows = presentation_rows(resume())
    pdf, docx = tmp_path / "resume.pdf", tmp_path / "resume.docx"
    write_docx(rows, docx)
    write_pdf(rows, pdf, font, bold_font=default_bold_font())
    verify_docx(rows, docx)
    assert verify_pdf(rows, pdf, 1) == 1
    document = Document(docx)
    assert not document.tables
    assert document.styles["Resume Name"].font.size.pt == 30
    assert document.styles["Heading 1"].font.bold
    assert document.styles["Resume Role"].paragraph_format.keep_with_next
    assert document.styles["Resume Detail"].paragraph_format.keep_with_next
    assert document.styles["Resume Claim"].font.size.pt == 11
    reader = PdfReader(pdf)
    resources = reader.pages[0]["/Resources"]["/Font"].get_object().values()
    if default_bold_font():
        assert any("Bold" in str(ref.get_object().get("/BaseFont")) for ref in resources)


def test_multi_page_layout_does_not_strand_role_details(tmp_path, font):
    from pypdf import PdfReader

    rows = presentation_rows(resume(roles=9, per_role=3), private=True)
    pdf = tmp_path / "long.pdf"
    write_pdf(rows, pdf, font)
    assert verify_pdf(rows, pdf, 2) == 2
    with pytest.raises(ValueError, match="1-page limit"):
        verify_pdf(rows, pdf, 1)
    page_texts = [page.extract_text() for page in PdfReader(pdf).pages]
    assert sum(page.count(PRIVATE_LABEL) for page in page_texts) == 1
    for i in range(9):
        page = next(page for page in page_texts if f"Operational Review Coordinator {i}" in page)
        assert f"Fictional Health Cooperative {i}" in page
        assert f"Workflow record {i}-0." in page
