"""Compact signable PDF for an independently read DXF."""
from __future__ import annotations

from datetime import date
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether

from .report import NOT_CHECKED, RULE_VERSION, sha256


def build_pdf(*, number: str, filename: str, dxf_bytes: bytes, verdict: str,
              checks, missing: str = "", report_date: date | None = None) -> bytes:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    today = report_date or date.today()
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=38, rightMargin=38,
                            topMargin=36, bottomMargin=42)
    doc.title = f"{number} {verdict}"
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("cn", parent=styles["Normal"], fontName="STSong-Light",
                            fontSize=9, leading=14, wordWrap="CJK")
    title = ParagraphStyle("cn-title", parent=normal, fontSize=17, leading=24,
                           alignment=TA_CENTER, spaceAfter=15)
    heading = ParagraphStyle("cn-heading", parent=normal, fontSize=11, leading=17,
                             spaceBefore=12, spaceAfter=6)
    cell = ParagraphStyle("cn-cell", parent=normal, fontSize=8, leading=12)
    para = lambda value: Paragraph(str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), cell)
    story = [Paragraph("图纸验收报告", title)]
    metadata = [("报告编号", number), ("日期", today.isoformat()), ("文件名", filename),
                ("规则版本", RULE_VERSION), ("SHA-256", sha256(dxf_bytes)), ("结论", verdict)]
    table = Table([[para(k), para(v)] for k, v in metadata], colWidths=[78, 438], hAlign="LEFT")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf2f1")),
                               ("LINEBELOW", (0, 0), (-1, -1), .4, colors.HexColor("#c9d2d0")),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7),
                               ("TOPPADDING", (0, 0), (-1, -1), 6),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [table, Paragraph("异常项", heading)]
    rows = [[para(v) for v in ("检查项", "要求", "检测值", "级别", "结果")]]
    for check in checks:
        if not check.ok:
            rows.append([para(v) for v in (check.name, check.expected, check.actual,
                                           "硬性" if check.severity == "hard" else "提示", "未通过")])
    if len(rows) == 1:
        rows.append([para("无"), para("—"), para("—"), para("—"), para("—")])
    issue_table = Table(rows, colWidths=[83, 130, 187, 54, 62], repeatRows=1, hAlign="LEFT")
    issue_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf2f1")),
                                     ("LINEBELOW", (0, 0), (-1, 0), .6, colors.HexColor("#859b96")),
                                     ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8faf9")]),
                                     ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story += [issue_table, Paragraph("未覆盖范围", heading), Paragraph(NOT_CHECKED, normal)]
    if missing:
        story.append(Paragraph(f"尺寸验收依据：{missing}。本报告未作尺寸通过判定。", normal))
    story += [Spacer(1, 24), KeepTogether([Paragraph("审核：________________    日期：____________", normal),
                                           Spacer(1, 12),
                                           Paragraph("批准：________________    日期：____________", normal)])]
    doc.build(story)
    return buffer.getvalue()
