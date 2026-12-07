import io
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
from reportlab.lib.enums import TA_LEFT


def _text(value: str) -> str:
    """Escape text for reportlab's Paragraph, which parses its input as markup.

    Unescaped AI output like "<5 years" or "R&D" either raises or renders
    wrongly, which turned PDF downloads into 500 errors.
    """
    return escape(value or "", {'"': "&quot;"})


def generate_cover_letter_pdf(name: str, content: str) -> bytes:
    """Generate a clean, minimal cover letter PDF and return bytes.

    Design: white page, generous margins, name as small-caps header,
    thin rule divider, body paragraphs in readable 11pt Helvetica.
    No colours, no decorations — ready for professional submission.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        rightMargin=1.1 * inch,
        leftMargin=1.1 * inch,
        topMargin=1.1 * inch,
        bottomMargin=1.1 * inch,
    )
    story = []

    name_style = ParagraphStyle(
        "name",
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#111111"),
        spaceAfter=2,
        alignment=TA_LEFT,
    )
    tagline_style = ParagraphStyle(
        "tagline",
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#888888"),
        spaceAfter=10,
        alignment=TA_LEFT,
    )
    body_style = ParagraphStyle(
        "body",
        fontName="Helvetica",
        fontSize=11,
        leading=17,
        textColor=colors.HexColor("#1a1a1a"),
        spaceAfter=10,
        alignment=TA_LEFT,
    )

    story.append(Paragraph(_text(name) or "Cover Letter", name_style))
    story.append(Paragraph("WorkfinderX · AI-tailored for this role", tagline_style))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
    story.append(Spacer(1, 0.18 * inch))

    for para in content.split("\n\n"):
        para = para.strip()
        if para:
            story.append(Paragraph(_text(para.replace("\n", " ")), body_style))

    doc.build(story)
    return buf.getvalue()
