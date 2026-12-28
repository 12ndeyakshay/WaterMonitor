"""Turns a finished report into an Excel, CSV or PDF download."""

from datetime import date, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from core.exports import csv_response, safe_cell

PROJECT_NAME = "WaterMonitor"
MAX_PDF_ROWS = 2_000  # About 60 pages. Longer lists suit Excel or CSV better.
BLUE = "0c3f6e"


def as_text(value):
    """Show a value to people. Times are shown in Indian Standard Time."""
    if value is None:
        return "–"
    if isinstance(value, datetime):
        return f"{timezone.localtime(value):%d %b %Y, %H:%M}"
    if isinstance(value, date):
        return f"{value:%d %b %Y}"
    return str(value)


def report_details(report_type, form):
    """The lines every report starts with: [(label, value)]."""
    chosen = form.cleaned_data
    filters = "; ".join(f"{label}: {value}" for label, value in form.applied_filters())
    return [
        ("Report", report_type.title),
        ("Period", f"{as_text(chosen['from_date'])} to {as_text(chosen['to_date'])}"),
        ("Generated", f"{as_text(timezone.now())} IST"),
        ("Filters", filters or "None"),
    ]


def file_name(report_type, form, extension):
    chosen = form.cleaned_data
    return (
        f"{report_type.slug}-report_{chosen['from_date']}_{chosen['to_date']}.{extension}"
    )


def download(content, content_type, name):
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


def export_csv(report_type, form, report):
    def cell(value):
        # Empty cells and year-month-day dates are easiest for other programs.
        if value is None:
            return ""
        if isinstance(value, datetime):
            return f"{timezone.localtime(value):%Y-%m-%d %H:%M}"
        return value

    lines = [
        *report_details(report_type, form),
        [],
        ["Summary"],
        *[[label, cell(value)] for label, value in report.summary],
        [],
        *[["Note", note] for note in report.notes],
        [],
        [column.name for column in report.columns],
        *[[cell(value) for value in row] for row in report.rows],
    ]
    return csv_response(file_name(report_type, form, "csv"), [PROJECT_NAME], lines)


def export_excel(report_type, form, report):
    def cell(value):
        if isinstance(value, datetime):
            # Excel has no time zones, so give it the Indian clock time.
            return timezone.localtime(value).replace(tzinfo=None)
        return safe_cell(value) if isinstance(value, str) else value

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Report"
    sheet.append([PROJECT_NAME])
    sheet["A1"].font = Font(bold=True, size=16, color=BLUE)
    for label, value in report_details(report_type, form):
        sheet.append([label, cell(value)])
    sheet.append([])
    sheet.append(["Summary"])
    sheet.cell(sheet.max_row, 1).font = Font(bold=True)
    for label, value in report.summary:
        sheet.append([label, cell(value)])
        sheet.cell(sheet.max_row, 2).alignment = Alignment(horizontal="left")
        if isinstance(value, datetime):
            sheet.cell(sheet.max_row, 2).number_format = "dd mmm yyyy, hh:mm"
    for note in report.notes:
        sheet.append(["Note", note])
    sheet.append([])

    sheet.append([column.name for column in report.columns])
    header_row = sheet.max_row
    for heading in sheet[header_row]:
        heading.font = Font(bold=True, color="ffffff")
        heading.fill = PatternFill("solid", fgColor=BLUE)
        heading.alignment = Alignment(wrap_text=True, vertical="center")
    # Count the rows here: asking the sheet for max_row each time is very slow.
    for row_number, row in enumerate(report.rows, start=header_row + 1):
        sheet.append([cell(value) for value in row])
        for position, value in enumerate(row, start=1):
            if isinstance(value, datetime):
                sheet.cell(row_number, position).number_format = "dd mmm yyyy, hh:mm"
            elif isinstance(value, date):
                sheet.cell(row_number, position).number_format = "dd mmm yyyy"
    last_column = get_column_letter(len(report.columns))
    last_row = header_row + len(report.rows)
    sheet.auto_filter.ref = f"A{header_row}:{last_column}{last_row}"
    for position, column in enumerate(report.columns, start=1):
        width = max(12, column.width * 9)
        sheet.column_dimensions[get_column_letter(position)].width = width

    output = BytesIO()
    workbook.save(output)
    return download(
        output.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        file_name(report_type, form, "xlsx"),
    )


NORMAL = ParagraphStyle("normal", fontName="Helvetica", fontSize=8, leading=10)
NUMBER = ParagraphStyle("number", parent=NORMAL, alignment=TA_RIGHT)
HEADING = ParagraphStyle(
    "heading", parent=NORMAL, fontName="Helvetica-Bold", textColor=colors.white
)
NUMBER_HEADING = ParagraphStyle("number_heading", parent=HEADING, alignment=TA_RIGHT)
TITLE = ParagraphStyle(
    "title", fontName="Helvetica-Bold", fontSize=16, leading=20,
    textColor=colors.HexColor(f"#{BLUE}"),
)
SUBTITLE = ParagraphStyle("subtitle", parent=TITLE, fontSize=11, leading=16, spaceBefore=8)


def export_pdf(report_type, form, report):
    # Paragraph reads tags such as <b>, so text from users must be escaped.
    def labelled(label, value):
        return Paragraph(f"<b>{escape(label)}:</b> {escape(as_text(value))}", NORMAL)

    def cell(value, column):
        text = as_text(value)
        if column.numeric:
            # Plain text is much faster. Only long numbers need wrapping.
            return Paragraph(escape(text), NUMBER) if len(text) > 11 else text
        return Paragraph(escape(text), NORMAL)

    def draw_footer(canvas, document):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#56657a"))
        canvas.drawString(12 * mm, 8 * mm, f"{PROJECT_NAME} – {report_type.title}")
        canvas.drawRightString(page[0] - 12 * mm, 8 * mm, f"Page {document.page}")

    page = landscape(A4)
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=page, title=report_type.title, author=PROJECT_NAME,
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=15 * mm,
    )
    headings = [
        Paragraph(escape(column.name), NUMBER_HEADING if column.numeric else HEADING)
        for column in report.columns
    ]
    body = [
        [cell(value, column) for value, column in zip(row, report.columns)]
        for row in report.rows
    ]
    total_width = sum(column.width for column in report.columns)
    table_width = document.width - 12  # ReportLab keeps 6 points free on each side
    table = LongTable(
        [headings, *body],
        colWidths=[table_width * column.width / total_width for column in report.columns],
        repeatRows=1,  # Repeat the headings on every page
    )
    styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{BLUE}")),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8, 10),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, colors.HexColor("#dde3ea")),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for position, column in enumerate(report.columns):
        if column.numeric:
            styles.append(("ALIGN", (position, 1), (position, -1), "RIGHT"))
    table.setStyle(TableStyle(styles))

    document.build(
        [
            Paragraph(PROJECT_NAME, TITLE),
            *[labelled(*line) for line in report_details(report_type, form)],
            Paragraph("Summary", SUBTITLE),
            *[labelled(*line) for line in report.summary],
            Spacer(1, 4 * mm),
            *[Paragraph(escape(note), NORMAL) for note in report.notes],
            Spacer(1, 4 * mm),
            table if body else Paragraph("No data for these filters.", NORMAL),
        ],
        onFirstPage=draw_footer,
        onLaterPages=draw_footer,
    )
    return download(output.getvalue(), "application/pdf", file_name(report_type, form, "pdf"))


EXPORTERS = {"xlsx": export_excel, "csv": export_csv, "pdf": export_pdf}
