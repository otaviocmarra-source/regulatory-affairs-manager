from html import escape
import re
from io import BytesIO
from types import MappingProxyType

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from regulatory import db


def printable(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value) if isinstance(value, str) else value


def pdf_markup(value):
    clean = escape(printable(str(value)))
    return re.sub(r"([가-힣ᄀ-ᇿ]+)", r'<font name="HYSMyeongJo-Medium">\1</font>', clean).replace("\n", "<br/>")


def sheets(groups):
    stream = BytesIO()
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, (columns, rows) in groups.items():
        sheet = workbook.create_sheet(name[:31])
        sheet.append(list(columns.values()))
        for row in rows:
            sheet.append([printable(row.get(key, "")) for key in columns])
            for cell in sheet[sheet.max_row]:
                # Text from an upload must remain text when opened in Excel.
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for column, header in enumerate(columns.values(), 1):
            sheet.column_dimensions[get_column_letter(column)].width = max(19, min(47, len(header) + 12))
        for cell in sheet[1]:
            cell.data_type = "s"
            cell.fill = PatternFill(fill_type="solid", fgColor="153A4B")
            cell.font = Font(bold=True, color="FFFFFF")
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    workbook.save(stream)
    return stream.getvalue()


def pdf(title, groups):
    stream = BytesIO()
    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    style = getSampleStyleSheet()
    style.add(ParagraphStyle(name="ReportText", parent=style["Normal"], fontSize=9, leading=13, splitLongWords=True))
    style.add(ParagraphStyle(name="HeaderDetail", parent=style["Normal"], textColor=HexColor("#506475"), alignment=TA_CENTER))
    contents = [
        Paragraph(escape(title), style["Title"]),
        Paragraph(f"Regulatory Affairs Manager · Emitido em {db.today().strftime('%d/%m/%Y')}", style["HeaderDetail"]),
        Spacer(1, 12),
    ]
    for name, (columns, rows) in groups.items():
        contents.append(Paragraph(escape(name), style["Heading2"]))
        if not rows:
            contents.append(Paragraph("Nenhum registro para o recorte.", style["ReportText"]))
        for number, row in enumerate(rows, 1):
            contents.append(Paragraph(f"Registro {number}", style["Heading3"]))
            for key, label in columns.items():
                value = row.get(key)
                text = pdf_markup("—" if value in (None, "") else value)
                contents.append(Paragraph(f"<b>{escape(label)}</b> — {text}", style["ReportText"]))
            contents.append(Spacer(1, 7))

    def page_number(canvas, document):
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(HexColor("#567182"))
        canvas.drawRightString(document.pagesize[0] - 44, 26, str(document.page))

    SimpleDocTemplate(stream, title=title, rightMargin=44, leftMargin=44, topMargin=35, bottomMargin=44).build(
        contents, onFirstPage=page_number, onLaterPages=page_number
    )
    return stream.getvalue()


def word(title, groups):
    stream = BytesIO()
    document = Document()
    document.add_heading(title, 0)
    document.add_paragraph(f"Regulatory Affairs Manager · {db.today().strftime('%d/%m/%Y')}")
    for name, (columns, rows) in groups.items():
        document.add_heading(name, level=1)
        if not rows:
            document.add_paragraph("Nenhum registro para o recorte.")
        for number, row in enumerate(rows, 1):
            document.add_heading(f"Registro {number}", level=2)
            for key, label in columns.items():
                paragraph = document.add_paragraph()
                paragraph.add_run(f"{label} — ").bold = True
                value = row.get(key)
                paragraph.add_run(printable("—" if value in (None, "") else str(value)))
    document.save(stream)
    return stream.getvalue()


FORMATS = MappingProxyType({
    "Excel": (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda title, groups: sheets(groups)),
    "PDF": (".pdf", "application/pdf", pdf),
    "Word": (".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", word),
})
