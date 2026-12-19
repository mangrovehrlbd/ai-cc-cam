"""Render report data as Excel (openpyxl) or PDF (reportlab)."""

import io
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.utils.time import local_tz


@dataclass
class ReportData:
    key: str
    title: str
    period: str
    columns: list[tuple[str, str]]  # (field, label)
    rows: list[dict[str, Any]]
    summary: dict[str, Any] = field(default_factory=dict)
    generated_at: datetime | None = None
    notes: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "period": self.period,
            "generated_at": self.generated_at,
            "columns": [{"key": k, "label": label} for k, label in self.columns],
            "rows": self.rows,
            "summary": self.summary,
            "notes": self.notes,
        }


def _fmt(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(local_tz()).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value) if not isinstance(value, int) else value


def _safe_cell(value: Any) -> Any:
    """Prevent spreadsheet formula injection from user-controlled strings."""
    value = _fmt(value)
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_xlsx(report: ReportData) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = report.key[:31] or "Report"
    ws.append([report.title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Period: {report.period}"])
    ws.append([f"Generated: {_fmt(report.generated_at)} ({local_tz().key})"])
    ws.append([])
    header_row = ws.max_row + 1
    ws.append([label for _, label in report.columns])
    fill = PatternFill("solid", fgColor="1F3864")
    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in report.rows:
        ws.append([_safe_cell(row.get(k)) for k, _ in report.columns])
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    for idx, (key, label) in enumerate(report.columns, start=1):
        width = max([len(label)] + [len(str(_fmt(r.get(key)))) for r in report.rows[:500]])
        ws.column_dimensions[get_column_letter(idx)].width = min(max(width + 2, 10), 50)

    if report.summary or report.notes:
        sws = wb.create_sheet("Summary")
        sws.append(["Metric", "Value"])
        for cell in sws[1]:
            cell.font = Font(bold=True)
        for k, v in report.summary.items():
            sws.append([k.replace("_", " ").title(), _safe_cell(v)])
        for note in report.notes:
            sws.append(["Note", note])
        sws.column_dimensions["A"].width = 40
        sws.column_dimensions["B"].width = 60

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def to_pdf(report: ReportData) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=report.title)
    styles = getSampleStyleSheet()
    cell_style = styles["BodyText"].clone("cell", fontSize=7, leading=8.5)
    head_style = styles["BodyText"].clone("head", fontSize=7.5, leading=9, textColor=colors.white)
    story: list[Any] = [
        Paragraph(escape(report.title), styles["Title"]),
        Paragraph(escape(f"Period: {report.period}  |  Generated: {_fmt(report.generated_at)} "
                         f"({local_tz().key})"), styles["Normal"]),
        Spacer(1, 4 * mm),
    ]
    if report.summary:
        summary_rows = [[Paragraph(escape(k.replace("_", " ").title()), cell_style),
                         Paragraph(escape(str(_fmt(v))), cell_style)] for k, v in report.summary.items()]
        st = Table(summary_rows, colWidths=[70 * mm, 90 * mm], hAlign="LEFT")
        st.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                                ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke)]))
        story += [st, Spacer(1, 4 * mm)]

    data = [[Paragraph(escape(label), head_style) for _, label in report.columns]]
    for row in report.rows:
        data.append([Paragraph(escape(str(_fmt(row.get(k)))), cell_style) for k, _ in report.columns])
    if len(data) == 1:
        data.append([Paragraph("No records for this period", cell_style)] + [""] * (len(report.columns) - 1))
    usable = landscape(A4)[0] - 20 * mm
    table = Table(data, colWidths=[usable / max(len(report.columns), 1)] * len(report.columns),
                  repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3864")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F4F8")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    for note in report.notes:
        story += [Spacer(1, 3 * mm), Paragraph(escape(note), styles["Italic"])]
    doc.build(story)
    return buffer.getvalue()
