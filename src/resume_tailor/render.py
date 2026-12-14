"""Render source-backed content using one single-column layout for PDF and Word."""

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

from .contracts import ResumeContent, WorkSample
from .resume_style import DEFAULT_RESUME_STYLE, ResumeStyle

TEMPLATE_VERSION = "single_column@0.2"
MARGIN_PT = 50
INK = "172831"
BODY = "26343E"
MUTED = "475965"
ACCENT = "245760"
SEPARATOR = "  /  "
PRIVATE_LABEL = "PRIVATE REVIEW DRAFT"
CREDENTIAL_HEADINGS = {"licensure": "Licensure", "education": "Education"}
WORK_HEADINGS = {"project": "Selected Projects", "community": "Community Work"}
HEADINGS = {"name", "section", "role"}
DEFAULT_SECTION_ORDER = ("licensure", "education", "experience")
PROJECT_SECTION_ORDER = (*DEFAULT_SECTION_ORDER, "projects")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class PageLimitExceeded(ValueError):
    def __init__(self, pages: int, limit: int):
        self.pages = pages
        self.limit = limit
        super().__init__(f"PDF uses {pages} pages, exceeding the {limit}-page limit")


@dataclass(frozen=True)
class Type:
    size: float
    leading: float
    color: str = BODY
    before: float = 0
    after: float = 0
    bold: bool = False
    keep_next: bool = False


TYPE = {
    "name": Type(30, 35, INK, after=5, bold=True, keep_next=True),
    "private": Type(10.5, 13.5, MUTED, after=2, keep_next=True),
    "contact": Type(10.5, 14, MUTED, after=1, keep_next=True),
    "section": Type(12, 15.5, ACCENT, before=10, after=5, bold=True, keep_next=True),
    "role": Type(11.5, 14.5, INK, before=7, bold=True, keep_next=True),
    "detail": Type(10.5, 14, MUTED, after=3, keep_next=True),
    "credential": Type(11, 14.5, after=2),
    "claim": Type(11, 14.5, after=3),
}


@dataclass(frozen=True)
class Piece:
    text: str
    href: str | None = None


@dataclass(frozen=True)
class Row:
    kind: str
    parts: tuple[Piece, ...]

    @property
    def text(self) -> str:
        content = "".join(piece.text for piece in self.parts)
        return f"• {content}" if self.kind == "claim" else content


def validate_section_order(order: tuple[str, ...]) -> tuple[str, ...]:
    for allowed in (DEFAULT_SECTION_ORDER, PROJECT_SECTION_ORDER):
        if len(order) == len(allowed) and set(order) == set(allowed):
            return order
    raise ValueError("Put each résumé section in the layout exactly once.")


def canonical_lines(content: ResumeContent, *, section_order: tuple[str, ...] = DEFAULT_SECTION_ORDER) -> list[str]:
    """Keep archived plain-text serialization stable for existing release replay."""
    lines = [content.display_name, *content.contacts]
    for kind, heading, entries in layout_sections(content, section_order):
        lines.append(heading)
        if kind not in {"experience", "projects"}:
            lines.extend(item.text for item in entries)
            continue
        for entry in entries:
            role = entry.role
            if isinstance(role, WorkSample):
                lines.append(role.title)
                if role.url:
                    lines.append(f"View project: {role.url}" if role.kind == "project" else f"Learn more: {role.url}")
            else:
                end = role.end_date[:7] if role.end_date else "Present"
                lines.extend([f"{role.official_title} | {role.organization}", f"{role.start_date[:7]} - {end}"])
            lines.extend(f"- {claim.text}" for claim in entry.claims)
    return lines


def work_sections(content: ResumeContent):
    sections = {}
    for entry in content.experience:
        role = entry.role
        heading = WORK_HEADINGS[role.kind] if isinstance(role, WorkSample) else "Experience"
        sections.setdefault(heading, []).append(entry)
    return sections.items()


def layout_sections(content: ResumeContent, order: tuple[str, ...]):
    split_projects = "projects" in order
    for kind in validate_section_order(order):
        if kind in {"experience", "projects"}:
            for heading, entries in work_sections(content):
                is_project = isinstance(entries[0].role, WorkSample)
                if not split_projects or is_project == (kind == "projects"):
                    yield kind, heading, entries
        else:
            credentials = [item for item in content.credentials if item.kind == kind]
            if credentials:
                yield kind, CREDENTIAL_HEADINGS[kind], credentials


def _contact(text: str) -> Piece:
    # Candidate records may contain other kinds of contact details; don't guess links for those.
    if re.fullmatch(r"[^@\s:]+@[^@\s]+\.[^@\s]+", text):
        return Piece(text, f"mailto:{text}")
    try:
        url = urlsplit(text)
    except ValueError:
        return Piece(text)
    if url.scheme in {"https", "http"} and url.hostname and not url.username and not url.password:
        if not any(char.isspace() for char in text):
            return Piece(text, text)
    return Piece(text)


def _display_date(value: str | None) -> str:
    if value is None:
        return "Present"
    if len(value) == 4:
        return value
    return f"{MONTHS[int(value[5:7]) - 1]} {value[:4]}"


def presentation_rows(content: ResumeContent, *, private: bool = False,
                      section_order: tuple[str, ...] = DEFAULT_SECTION_ORDER) -> list[Row]:
    """Prepare visible rows; never synthesize evidence or alter the underlying model."""
    def row(kind: str, text: str) -> Row:
        return Row(kind, (Piece(text),))

    rows = [row("name", content.display_name)]
    if private:
        rows.append(row("private", PRIVATE_LABEL))

    contacts = [_contact(line) for line in content.contacts]
    # A separate line for web links keeps URLs legible and out of the same
    # dense row as city, email and telephone. Order within each group is stable.
    web = [piece for piece in contacts if (piece.href or "").startswith(("https://", "http://"))]
    basic = [piece for piece in contacts if piece not in web]
    for group, maximum in ((basic, 3), (web, 2)):
        for offset in range(0, len(group), maximum):
            parts: list[Piece] = []
            for piece in group[offset:offset + maximum]:
                if parts:
                    parts.append(Piece(SEPARATOR))
                parts.append(piece)
            rows.append(Row("contact", tuple(parts)))

    for kind, heading, entries in layout_sections(content, section_order):
        rows.append(row("section", heading))
        if kind not in {"experience", "projects"}:
            rows.extend(row("credential", item.text) for item in entries)
            continue
        for entry in entries:
            role = entry.role
            if isinstance(role, WorkSample):
                lean = "View project" if role.kind == "project" else "Learn more"
                parts = (Piece(role.title), Piece(SEPARATOR), Piece(lean, role.url)) if role.url else (Piece(role.title),)
                rows.append(Row("role", parts))
            else:
                dates = f"{_display_date(role.start_date)} - {_display_date(role.end_date)}"
                rows.extend([row("role", role.official_title), row("detail", role.organization + SEPARATOR + dates)])
            rows.extend(row("claim", claim.text) for claim in entry.claims)
    return rows


def text_color(kind: str, style: ResumeStyle) -> str:
    override = style.heading_color if kind in HEADINGS else style.body_color
    return override[1:] if override else TYPE[kind].color


def link_color(style: ResumeStyle) -> str:
    return style.heading_color[1:] if style.heading_color else ACCENT


def _docx_link(p, piece: Piece, color: str) -> None:
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def node(tag, **attrs):
        e = OxmlElement(f"w:{tag}")
        for key, value in attrs.items():
            e.set(qn(f"w:{key}"), value)
        return e

    link = node("hyperlink")
    link.set(qn("r:id"), p.part.relate_to(piece.href, RT.HYPERLINK, is_external=True))
    run = node("r")
    props = node("rPr")
    props.append(node("color", val=color))
    props.append(node("u", val="single"))
    run.append(props)
    text = node("t")
    text.text = piece.text
    run.append(text)
    link.append(run)
    p._p.append(link)


def write_docx(rows: list[Row], output: Path, *, style: ResumeStyle = DEFAULT_RESUME_STYLE) -> None:
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Pt(MARGIN_PT)
    styles = {}
    for kind, spec in TYPE.items():
        name = "Heading 1" if kind == "section" else f"Resume {kind.title()}"
        s = doc.styles[name] if kind == "section" else doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        s.font.name, s.font.size = style.font, Pt(spec.size)
        s.font.color.rgb, s.font.bold, s.font.italic = RGBColor.from_string(text_color(kind, style)), spec.bold, False
        fonts = s.element.get_or_add_rPr().find(qn("w:rFonts"))
        for key in list(fonts.attrib):
            if "theme" in key.lower():
                del fonts.attrib[key]
        pf = s.paragraph_format
        pf.space_before, pf.space_after = Pt(spec.before), Pt(spec.after)
        pf.line_spacing = Pt(spec.leading)
        pf.keep_with_next, pf.keep_together, pf.widow_control = spec.keep_next, True, True
        if kind == "claim":
            pf.left_indent, pf.first_line_indent = Pt(12), Pt(-12)
            pf.tab_stops.add_tab_stop(Pt(12))
        styles[kind] = s

    for index, row in enumerate(rows):
        p = doc.add_paragraph(style=styles[row.kind])
        if row.kind == "claim":
            p.add_run("•\t")
        if row.kind == "contact" and (index + 1 == len(rows) or rows[index + 1].kind != "contact"):
            # Restrained visual divider, not an image or part of the text stream.
            border = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            for k, v in {"val": "single", "sz": "4", "space": "4", "color": "AEC4C7"}.items():
                bottom.set(qn(f"w:{k}"), v)
            border.append(bottom)
            p._p.get_or_add_pPr().append(border)
        for piece in row.parts:
            if piece.href:
                _docx_link(p, piece, link_color(style))
            else:
                p.add_run(piece.text)
    doc.save(output)


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def verify_docx(rows: list[Row], output: Path, *, clean: bool = False, style: ResumeStyle = DEFAULT_RESUME_STYLE) -> None:
    from docx import Document
    from docx.text.hyperlink import Hyperlink

    doc = Document(output)
    if clean:
        from zipfile import ZipFile
        from docx.oxml.ns import qn

        with ZipFile(output) as package:
            if any(name.startswith(("word/comments", "word/header", "word/footer", "word/footnotes",
                                    "word/endnotes", "word/embeddings", "word/vba"))
                   for name in package.namelist()):
                raise ValueError("DOCX contains internal or extra document parts")
        if any(part.tag not in {qn("w:p"), qn("w:sectPr")} for part in doc.element.body):
            raise ValueError("DOCX contains content outside the reviewed paragraph layout")
        if doc.element.xpath(".//w:ins | .//w:del | .//w:vanish | .//w:drawing | .//w:object | .//w:fldSimple | .//w:fldChar"):
            raise ValueError("DOCX contains unreviewed hidden, tracked, or embedded content")
    actual = [p.text for p in doc.paragraphs]
    links = [(link.text, link.url) for p in doc.paragraphs for link in p.iter_inner_content()
             if isinstance(link, Hyperlink)]
    expected_links = [(piece.text, piece.href) for row in rows for piece in row.parts if piece.href]
    if len(actual) != len(rows) or any(normalize(a) != normalize(row.text) for a, row in zip(actual, rows)):
        raise ValueError("DOCX text or reading order differs from the layout")
    if links != expected_links:
        raise ValueError("DOCX links differ from the layout")
    if style != DEFAULT_RESUME_STYLE:
        for paragraph, row in zip(doc.paragraphs, rows):
            font = paragraph.style.font
            if font.name != style.font or str(font.color.rgb) != text_color(row.kind, style):
                raise ValueError("DOCX font or text color differs from the reviewed style")


def write_pdf(rows: list[Row], output: Path, font_path: Path, *, bold_font: Path | None = None,
              style: ResumeStyle = DEFAULT_RESUME_STYLE) -> None:
    from html import escape
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import BaseDocTemplate, Frame, HRFlowable, PageTemplate, Paragraph

    regular = "ResumeText" if style.font == "Arial" else "ResumeText" + style.font.replace(" ", "")
    strong = regular + "Bold" if bold_font else regular
    pdfmetrics.registerFont(TTFont(regular, str(font_path)))
    if bold_font:
        pdfmetrics.registerFont(TTFont(strong, str(bold_font)))
    styles = {}
    for kind, spec in TYPE.items():
        styles[kind] = ParagraphStyle(
            kind, fontName=strong if spec.bold else regular, fontSize=spec.size,
            leading=spec.leading, textColor=HexColor("#" + text_color(kind, style)),
            spaceBefore=spec.before, spaceAfter=spec.after, keepWithNext=spec.keep_next,
            allowWidows=0, allowOrphans=0, splitLongWords=0,
            leftIndent=12 if kind == "claim" else 0,
            firstLineIndent=-12 if kind == "claim" else 0,
        )
    doc = BaseDocTemplate(str(output), pagesize=letter, invariant=True)
    width, height = letter
    frame = Frame(MARGIN_PT, MARGIN_PT, width - 2 * MARGIN_PT, height - 2 * MARGIN_PT,
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates(PageTemplate(id="resume", frames=[frame]))
    content_width = width - 2 * MARGIN_PT
    blocks = []
    for index, row in enumerate(rows):
        row_style = styles[row.kind]
        face = pdfmetrics.getFont(row_style.fontName).face
        if any(ord(char) not in face.charWidths for char in row.text):
            raise ValueError("PDF font misses characters used in the layout")
        if any(pdfmetrics.stringWidth(word, row_style.fontName, row_style.fontSize) > content_width - row_style.leftIndent
               for word in row.text.split()):
            raise ValueError("A résumé word or link is too wide for the PDF layout")
        parts = ['•&nbsp;&nbsp;'] if row.kind == "claim" else []
        for piece in row.parts:
            s = escape(piece.text)
            if piece.href:
                s = f'<link href="{escape(piece.href, quote=True)}" color="#{link_color(style)}"><u>{s}</u></link>'
            parts.append(s)
        blocks.append(Paragraph("".join(parts), row_style))
        if row.kind == "contact" and (index + 1 == len(rows) or rows[index + 1].kind != "contact"):
            rule = HRFlowable(width="100%", thickness=0.5, color=HexColor("#AEC4C7"),
                              spaceBefore=4, spaceAfter=0)
            rule.keepWithNext = True
            blocks.append(rule)
    doc.build(blocks)


def verify_pdf(rows: list[Row], output: Path, page_limit: int, *, clean: bool = False) -> int:
    from pypdf import PdfReader

    reader = PdfReader(output)
    count = len(reader.pages)
    if not 1 <= count <= page_limit:
        raise PageLimitExceeded(count, page_limit)
    text = "\n".join(page.extract_text() for page in reader.pages)
    if normalize(text) != normalize("\n".join(row.text for row in rows)):
        raise ValueError("PDF text or reading order differs from the layout")
    annotations = [annot.get_object() for page in reader.pages for annot in page.get("/Annots", [])]
    if clean and (any(item.get("/Subtype") != "/Link" or item.get("/A", {}).get("/S") != "/URI"
                      for item in annotations)
                  or reader.trailer["/Root"].get("/AcroForm") or reader.attachments):
        raise ValueError("PDF contains internal annotations, forms, or attachments")
    links = {item.get("/A", {}).get("/URI") for item in annotations}
    expected_links = {piece.href for row in rows for piece in row.parts if piece.href}
    if links != expected_links:
        raise ValueError("PDF links differ from the layout")
    return count
