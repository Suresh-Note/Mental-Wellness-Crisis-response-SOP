"""Produce an on-demand PDF from the verified Markdown manual."""

from io import BytesIO
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate


def manual_pdf(result, markdown):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title="Mentall wellness SOP", leftMargin=44,
                            rightMargin=44, topMargin=60, bottomMargin=48)
    styles = [
        ParagraphStyle("body", fontSize=10, leading=15, spaceAfter=8, textColor=colors.HexColor("#263850")),
        ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=21, leading=26, spaceAfter=12),
        ParagraphStyle("chapter", fontName="Helvetica-Bold", fontSize=15, leading=19,
                       spaceBefore=14, spaceAfter=8, textColor=colors.HexColor("#0F766E")),
        ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=12, leading=16,
                       spaceBefore=7, spaceAfter=5),
    ]

    bullet = ParagraphStyle("bullet", parent=styles[0], leftIndent=15, bulletIndent=3, spaceAfter=5)

    def footer(canvas, document):
        canvas.setFillColor(colors.HexColor("#0F766E"))
        canvas.setFont("Helvetica-Bold", 11)
        canvas.drawString(44, A4[1] - 36, "Mentall wellness SOP   /   Synthetic case   /   For professional review")
        canvas.setFont("Helvetica", 8)
        canvas.drawString(44, 26, result["run_id"])
        canvas.drawRightString(A4[0] - 44, 26, f"Page {document.page}")

    story = []
    for line in markdown.splitlines():
        if not line.strip():
            continue
        heading = re.match(r"^(#{1,3}) ", line)
        level = len(heading[1]) if heading else 0
        line = line[heading.end():] if heading else line.removeprefix("> ")
        line = re.sub(r"\[([^]]+)\]\(references\.md[^)]*\)", r"[\1]", line)
        text = escape(line.replace("**", "").replace("→", "to"))
        if not level and text.startswith("- "):
            story.append(Paragraph(text[2:], bullet, bulletText="•"))
        else:
            story.append(Paragraph(text, styles[level]))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
