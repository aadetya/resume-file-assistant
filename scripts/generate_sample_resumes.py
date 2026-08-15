"""Regenerate the seven fictional resumes shipped with the assignment.

The corpus is intentionally mixed: three TXT files, two PDF files, and two DOCX
files.  Names, employers, email addresses, and metrics are invented.  Each file
contains a different skill profile so search results can be checked by hand.
"""

from __future__ import annotations

import os
import zipfile
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "resumes"
FIXED_TIMESTAMP = datetime(2026, 8, 15, 9, 0, tzinfo=UTC)
FIXED_EPOCH = FIXED_TIMESTAMP.timestamp()

# Keep PDF IDs and timestamps stable when the corpus is regenerated.
rl_config.invariant = 1

NAVY = RGBColor(11, 37, 69)
BLUE = RGBColor(46, 116, 181)
DARK_BLUE = RGBColor(31, 77, 120)
GRAY = RGBColor(82, 89, 98)
GOLD = RGBColor(166, 111, 18)


RESUMES: dict[str, dict[str, Any]] = {
    "amina_yusuf_backend.txt": {
        "format": "txt",
        "name": "Amina Yusuf",
        "role": "Backend Engineer",
        "contact": "Kochi, India | amina.yusuf@example.test | +91 00000 11001",
        "summary": (
            "Backend engineer with six years of experience building payment and logistics "
            "services. Works mainly in Python and treats observability as part of the API design."
        ),
        "experience": [
            {
                "title": "Senior Backend Engineer | Northline Systems | 2023-2026",
                "bullets": [
                    "Built Python and FastAPI services that processed a fictional peak of 4,200 events per minute.",
                    "Moved retry handling into Kafka consumers and reduced duplicate shipment events in the test environment.",
                    "Added OpenTelemetry traces and service-level alerts for PostgreSQL and Redis dependencies.",
                ],
            },
            {
                "title": "Software Engineer | Cedar Labs | 2020-2023",
                "bullets": [
                    "Maintained Django APIs, wrote contract tests, and reviewed database migrations.",
                    "Introduced a queue-based export path that kept large reports away from web workers.",
                ],
            },
        ],
        "skills": "Python, FastAPI, Django, PostgreSQL, Kafka, Redis, Docker, OpenTelemetry, pytest",
        "education": "B.Tech., Computer Science | Example Institute of Technology | 2020",
    },
    "lucas_meyer_data_engineer.pdf": {
        "format": "pdf",
        "name": "Lucas Meyer",
        "role": "Data Engineer",
        "contact": "Berlin, Germany | lucas.meyer@example.test | +49 000 221100",
        "summary": (
            "Data engineer focused on dependable batch pipelines, explicit data contracts, and "
            "cost-aware warehouse design. Uses Python for orchestration and quality checks."
        ),
        "experience": [
            {
                "title": "Data Engineer | Elm Harbor Analytics | 2022-2026",
                "bullets": [
                    "Developed Python and Apache Spark pipelines for a fictional 1.8 TB daily event feed.",
                    "Added dbt tests and ownership metadata to 140 Snowflake models.",
                    "Cut avoidable warehouse scans by restructuring incremental models and partition filters.",
                ],
            },
            {
                "title": "Analytics Engineer | Kite Street Media | 2020-2022",
                "bullets": [
                    "Built Airflow DAGs with idempotent backfills and visible retry policies.",
                    "Worked with analysts to turn metric definitions into versioned SQL models.",
                ],
            },
        ],
        "skills": "Python, SQL, Apache Spark, dbt, Snowflake, Airflow, Kafka, Great Expectations",
        "education": "M.Sc., Data Science | Example University Berlin | 2020",
    },
    "priya_shah_ml_engineer.docx": {
        "format": "docx",
        "name": "Priya Shah",
        "role": "Machine Learning Engineer",
        "contact": "Pune, India | priya.shah@example.test | +91 00000 22002",
        "summary": (
            "Machine learning engineer who takes models from experiment notebooks to monitored "
            "services. Strongest in Python, PyTorch, evaluation design, and production ML systems."
        ),
        "experience": [
            {
                "title": "Machine Learning Engineer | Aster Ridge Research | 2022-2026",
                "bullets": [
                    "Trained PyTorch ranking models in Python and documented slice-level evaluation before release.",
                    "Packaged inference services with Docker and deployed them to Kubernetes on AWS.",
                    "Added MLflow lineage, drift checks, and a rollback threshold agreed with product owners.",
                ],
            },
            {
                "title": "Data Scientist | Monsoon Retail Lab | 2020-2022",
                "bullets": [
                    "Built demand forecasts and exposed uncertainty ranges instead of single-point estimates.",
                    "Created reusable feature tests in pandas and scikit-learn.",
                ],
            },
        ],
        "skills": "Python, PyTorch, scikit-learn, pandas, MLflow, Docker, Kubernetes, AWS, SQL",
        "education": "M.Tech., Artificial Intelligence | Example Technical University | 2020",
    },
    "sofia_alvarez_product_analyst.txt": {
        "format": "txt",
        "name": "Sofia Alvarez",
        "role": "Product Analyst",
        "contact": "Madrid, Spain | sofia.alvarez@example.test | +34 000 331100",
        "summary": (
            "Product analyst who turns vague questions into measurable decisions. Experienced in "
            "experiment design, behavioral SQL, and explaining trade-offs to product teams."
        ),
        "experience": [
            {
                "title": "Product Analyst | Lantern Mobile | 2021-2026",
                "bullets": [
                    "Designed activation experiments with written hypotheses, guardrail metrics, and stopping rules.",
                    "Built SQL cohorts and Tableau views for onboarding, retention, and subscription health.",
                    "Found a fictional 11 percent checkout drop concentrated in one device class and verified the fix.",
                ],
            }
        ],
        "skills": "SQL, Tableau, BigQuery, Amplitude, experiment design, statistics, stakeholder facilitation",
        "education": "B.Sc., Economics and Statistics | Example University Madrid | 2021",
    },
    "daniel_kim_platform_engineer.pdf": {
        "format": "pdf",
        "name": "Daniel Kim",
        "role": "Platform Engineer",
        "contact": "Seoul, South Korea | daniel.kim@example.test | +82 00 441100",
        "summary": (
            "Platform engineer building paved roads for service teams. Focused on Kubernetes, "
            "Terraform, release safety, and reducing the work needed to operate software."
        ),
        "experience": [
            {
                "title": "Platform Engineer | Cloud Orchard | 2021-2026",
                "bullets": [
                    "Maintained Kubernetes clusters and Terraform modules across three fictional environments.",
                    "Created Go controllers for namespace policy and Python checks for deployment manifests.",
                    "Introduced progressive delivery with automatic rollback on latency and error-budget signals.",
                ],
            }
        ],
        "skills": "Kubernetes, Terraform, Go, Python, AWS, Argo CD, Prometheus, Grafana, Linux",
        "education": "B.Eng., Software Systems | Example University Seoul | 2021",
    },
    "noor_hassan_security_engineer.docx": {
        "format": "docx",
        "name": "Noor Hassan",
        "role": "Security Engineer",
        "contact": "Dubai, UAE | noor.hassan@example.test | +971 00 551100",
        "summary": (
            "Security engineer working across application review, detection engineering, and "
            "incident learning. Writes small Python tools when repeatable evidence matters."
        ),
        "experience": [
            {
                "title": "Security Engineer | Sandbar Commerce | 2022-2026",
                "bullets": [
                    "Led threat-model reviews for identity, payment, and webhook changes before implementation.",
                    "Wrote Python enrichment jobs for Splunk alerts and documented every external lookup.",
                    "Turned incident findings into tested controls instead of one-time checklist items.",
                ],
            },
            {
                "title": "Security Analyst | Quiet Harbor Networks | 2020-2022",
                "bullets": [
                    "Triaged endpoint and cloud alerts using evidence-preserving investigation notes.",
                    "Built detection tests mapped to attacker behavior and expected telemetry.",
                ],
            },
        ],
        "skills": "Threat modeling, Python, Splunk, AWS, detection engineering, incident response, OWASP ASVS",
        "education": "B.Sc., Cybersecurity | Example Gulf Institute | 2020",
    },
    "emma_wilson_frontend.txt": {
        "format": "txt",
        "name": "Emma Wilson",
        "role": "Frontend Engineer",
        "contact": "Edinburgh, UK | emma.wilson@example.test | +44 0000 661100",
        "summary": (
            "Frontend engineer building accessible product interfaces and maintainable design "
            "systems. Comfortable tracing a browser issue through API and monitoring layers."
        ),
        "experience": [
            {
                "title": "Frontend Engineer | North Glass Studio | 2021-2026",
                "bullets": [
                    "Built React and TypeScript workflows with keyboard and screen-reader acceptance tests.",
                    "Reduced the fictional median settings-page bundle by 28 percent through route-level splitting.",
                    "Added Storybook interaction tests and clear ownership for shared components.",
                ],
            }
        ],
        "skills": "TypeScript, React, Next.js, CSS, Storybook, Playwright, WCAG, web performance",
        "education": "B.Sc., Computing | Example University Edinburgh | 2021",
    },
}


def _set_run_font(
    run: Any,
    *,
    name: str = "Calibri",
    size: float | None = None,
    color: RGBColor | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
) -> None:
    run.font.name = name
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), name)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), name)
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic


def _configure_docx_styles(document: Document) -> None:
    tokens = {
        "Normal": (11, None, 0, 6),
        "Heading 1": (16, BLUE, 18, 10),
        "Heading 2": (13, BLUE, 14, 7),
        "Heading 3": (12, DARK_BLUE, 10, 5),
    }
    for style_name, (size, color, before, after) in tokens.items():
        style = document.styles[style_name]
        style.font.name = "Calibri"
        style._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), "Calibri")
        style._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), "Calibri")
        style.font.size = Pt(size)
        if color is not None:
            style.font.color.rgb = color
        if style_name.startswith("Heading"):
            style.font.bold = True
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.25
        style.paragraph_format.keep_with_next = style_name.startswith("Heading")


def _install_bullet_numbering(document: Document) -> int:
    numbering = document.part.numbering_part.element
    abstract_ids = [
        int(node.get(qn("w:abstractNumId"))) for node in numbering.findall(qn("w:abstractNum"))
    ]
    num_ids = [int(node.get(qn("w:numId"))) for node in numbering.findall(qn("w:num"))]
    abstract_id = max(abstract_ids, default=0) + 1
    num_id = max(num_ids, default=0) + 1

    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), str(abstract_id))
    multi = OxmlElement("w:multiLevelType")
    multi.set(qn("w:val"), "singleLevel")
    abstract.append(multi)
    level = OxmlElement("w:lvl")
    level.set(qn("w:ilvl"), "0")
    start = OxmlElement("w:start")
    start.set(qn("w:val"), "1")
    level.append(start)
    num_fmt = OxmlElement("w:numFmt")
    num_fmt.set(qn("w:val"), "bullet")
    level.append(num_fmt)
    level_text = OxmlElement("w:lvlText")
    level_text.set(qn("w:val"), "•")
    level.append(level_text)
    alignment = OxmlElement("w:lvlJc")
    alignment.set(qn("w:val"), "left")
    level.append(alignment)
    ppr = OxmlElement("w:pPr")
    tabs = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "num")
    tab.set(qn("w:pos"), "540")
    tabs.append(tab)
    ppr.append(tabs)
    indent = OxmlElement("w:ind")
    indent.set(qn("w:left"), "540")
    indent.set(qn("w:hanging"), "271")
    ppr.append(indent)
    spacing = OxmlElement("w:spacing")
    spacing.set(qn("w:before"), "0")
    spacing.set(qn("w:after"), "80")
    spacing.set(qn("w:line"), "300")
    spacing.set(qn("w:lineRule"), "auto")
    ppr.append(spacing)
    level.append(ppr)
    abstract.append(level)
    numbering.append(abstract)

    num = OxmlElement("w:num")
    num.set(qn("w:numId"), str(num_id))
    abstract_ref = OxmlElement("w:abstractNumId")
    abstract_ref.set(qn("w:val"), str(abstract_id))
    num.append(abstract_ref)
    numbering.append(num)
    return num_id


def _add_bullet(document: Document, text: str, num_id: int) -> None:
    paragraph = document.add_paragraph()
    ppr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), "0")
    num_id_element = OxmlElement("w:numId")
    num_id_element.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl)
    num_pr.append(num_id_element)
    ppr.append(num_pr)
    paragraph.paragraph_format.left_indent = Inches(0.375)
    paragraph.paragraph_format.first_line_indent = Inches(-0.188)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.paragraph_format.line_spacing = 1.25
    _set_run_font(paragraph.add_run(text), size=10.5)


def _set_core_properties(document: Document, title: str) -> None:
    properties = document.core_properties
    properties.title = title
    properties.subject = "Fictional resume fixture for a file-tool assignment"
    properties.author = "Resume File Assistant sample generator"
    properties.keywords = "fictional, sample, resume, assignment"
    properties.comments = "All people, companies, contact details, and metrics are invented."
    properties.created = FIXED_TIMESTAMP.replace(tzinfo=None)
    properties.modified = FIXED_TIMESTAMP.replace(tzinfo=None)
    properties.last_modified_by = "Resume File Assistant sample generator"


def _normalize_docx_zip(path: Path) -> None:
    replacement = path.with_suffix(".normalized.docx")
    with (
        zipfile.ZipFile(path, "r") as source,
        zipfile.ZipFile(
            replacement, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as target,
    ):
        for name in sorted(source.namelist()):
            info = zipfile.ZipInfo(name, date_time=(2026, 8, 15, 9, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            target.writestr(info, source.read(name))
    os.replace(replacement, path)


def _create_docx(path: Path, resume: dict[str, Any]) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(1)
    section.right_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)
    _configure_docx_styles(document)
    bullet_num_id = _install_bullet_numbering(document)
    _set_core_properties(document, f"Resume - {resume['name']}")

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.LEFT
    header.paragraph_format.space_after = Pt(0)
    _set_run_font(header.add_run("RESUME DOSSIER"), size=8.5, color=GRAY, bold=True)
    _set_run_font(header.add_run(f"  |  {resume['role'].upper()}"), size=8.5, color=GRAY)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(
        footer.add_run("Fictional sample resume | No real personal data"),
        size=8,
        color=GRAY,
    )

    kicker = document.add_paragraph()
    kicker.paragraph_format.space_after = Pt(0)
    _set_run_font(kicker.add_run(resume["role"].upper()), size=9.5, color=GOLD, bold=True)

    title = document.add_paragraph()
    title.paragraph_format.space_after = Pt(4)
    _set_run_font(title.add_run(resume["name"]), size=28, color=NAVY, bold=True)

    subtitle = document.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(7)
    _set_run_font(subtitle.add_run(resume["role"]), size=13.5, color=GRAY)

    contact = document.add_paragraph()
    contact.paragraph_format.space_after = Pt(12)
    _set_run_font(contact.add_run(resume["contact"]), size=9.5, color=GRAY)

    document.add_heading("Profile", level=2)
    profile = document.add_paragraph(resume["summary"])
    profile.paragraph_format.space_after = Pt(6)
    profile.paragraph_format.line_spacing = 1.25

    document.add_heading("Experience", level=2)
    for job in resume["experience"]:
        heading = document.add_paragraph(job["title"], style="Heading 3")
        heading.paragraph_format.keep_with_next = True
        for bullet in job["bullets"]:
            _add_bullet(document, bullet, bullet_num_id)

    document.add_heading("Skills", level=2)
    skills = document.add_paragraph(resume["skills"])
    skills.paragraph_format.space_after = Pt(6)
    skills.paragraph_format.line_spacing = 1.25

    document.add_heading("Education", level=2)
    education = document.add_paragraph(resume["education"])
    education.paragraph_format.space_after = Pt(0)
    education.paragraph_format.line_spacing = 1.25

    document.save(path)
    _normalize_docx_zip(path)


def _pdf_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "kicker": ParagraphStyle(
            "Kicker",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            textColor=colors.HexColor("#A66F12"),
            leading=10,
            spaceAfter=2,
        ),
        "name": ParagraphStyle(
            "Name",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=24,
            leading=27,
            textColor=colors.HexColor("#0B2545"),
            alignment=TA_LEFT,
            spaceAfter=3,
        ),
        "role": ParagraphStyle(
            "Role",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=12,
            leading=15,
            textColor=colors.HexColor("#525962"),
            spaceAfter=5,
        ),
        "contact": ParagraphStyle(
            "Contact",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#525962"),
            spaceAfter=10,
        ),
        "section": ParagraphStyle(
            "Section",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            leading=14,
            textColor=colors.HexColor("#2E74B5"),
            spaceBefore=9,
            spaceAfter=4,
            keepWithNext=True,
        ),
        "job": ParagraphStyle(
            "Job",
            parent=base["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=12,
            textColor=colors.HexColor("#1F4D78"),
            spaceBefore=5,
            spaceAfter=3,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#1F252B"),
            spaceAfter=4,
        ),
        "bullet": ParagraphStyle(
            "Bullet",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=8.8,
            leading=11.5,
            leftIndent=0,
            firstLineIndent=0,
            textColor=colors.HexColor("#1F252B"),
            spaceAfter=2.5,
        ),
    }


def _pdf_footer(pdf_canvas: canvas.Canvas, document: SimpleDocTemplate) -> None:
    pdf_canvas.saveState()
    pdf_canvas.setFont("Helvetica", 7.5)
    pdf_canvas.setFillColor(colors.HexColor("#6B7280"))
    pdf_canvas.drawString(
        0.75 * inch, 0.45 * inch, "Fictional sample resume | No real personal data"
    )
    pdf_canvas.drawRightString(7.75 * inch, 0.45 * inch, f"Page {document.page}")
    pdf_canvas.restoreState()


def _create_pdf(path: Path, resume: dict[str, Any]) -> None:
    styles = _pdf_styles()
    document = SimpleDocTemplate(
        str(path),
        pagesize=LETTER,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.68 * inch,
        title=f"Resume - {resume['name']}",
        author="Resume File Assistant sample generator",
        subject="Fictional resume fixture",
    )
    story: list[Any] = [
        Paragraph(resume["role"].upper(), styles["kicker"]),
        Paragraph(resume["name"], styles["name"]),
        Paragraph(resume["role"], styles["role"]),
        Paragraph(resume["contact"], styles["contact"]),
        Paragraph("PROFILE", styles["section"]),
        Paragraph(resume["summary"], styles["body"]),
        Paragraph("EXPERIENCE", styles["section"]),
    ]
    for job in resume["experience"]:
        story.append(Paragraph(job["title"], styles["job"]))
        items = [
            ListItem(Paragraph(text, styles["bullet"]), leftIndent=9) for text in job["bullets"]
        ]
        story.append(
            ListFlowable(
                items,
                bulletType="bullet",
                start="circle",
                leftIndent=14,
                bulletFontName="Helvetica",
                bulletFontSize=6,
                bulletOffsetY=1.5,
                spaceAfter=2,
            )
        )
    story.extend(
        [
            Paragraph("SKILLS", styles["section"]),
            Paragraph(resume["skills"], styles["body"]),
            Paragraph("EDUCATION", styles["section"]),
            Paragraph(resume["education"], styles["body"]),
            Spacer(1, 3),
        ]
    )
    invariant_canvas = partial(canvas.Canvas, invariant=1)
    document.build(
        story,
        onFirstPage=_pdf_footer,
        onLaterPages=_pdf_footer,
        canvasmaker=invariant_canvas,
    )


def _create_txt(path: Path, resume: dict[str, Any]) -> None:
    lines = [
        resume["name"],
        resume["role"],
        resume["contact"],
        "",
        "PROFILE",
        resume["summary"],
        "",
        "EXPERIENCE",
    ]
    for job in resume["experience"]:
        lines.append(job["title"])
        lines.extend(f"- {bullet}" for bullet in job["bullets"])
        lines.append("")
    lines.extend(
        [
            "SKILLS",
            resume["skills"],
            "",
            "EDUCATION",
            resume["education"],
            "",
            "DATA NOTICE",
            "This is a fictional sample resume. All people, companies, contact details, and metrics are invented.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8", newline="")


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for filename, resume in RESUMES.items():
        path = OUTPUT_DIR / filename
        if resume["format"] == "txt":
            _create_txt(path, resume)
        elif resume["format"] == "pdf":
            _create_pdf(path, resume)
        elif resume["format"] == "docx":
            _create_docx(path, resume)
        else:
            raise ValueError(f"Unknown format for {filename}")
        os.utime(path, (FIXED_EPOCH, FIXED_EPOCH))
        print(f"created {path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
