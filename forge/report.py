"""验收报告：一页纸，能在评审会上传阅、能归档、能追溯。

为什么单独做报告而不只是网页上的表格：
工程交付里"谁在什么时候、用哪版规则、验了哪个文件（哈希）、结论是什么"是责任链，
少了这几项，报告在公司里就没法签。网页展示是给人看的，报告是留档的。
"""
from __future__ import annotations

import hashlib
from datetime import datetime

RULE_VERSION = "DF-OQA-1.2"

NOT_CHECKED = (
    "倒角、未注公差、表面粗糙度、材料热处理、焊接符号、"
    "三维装配与干涉、外部参照（XREF）、图纸空间布局"
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_report(*, filename: str, dxf_bytes: bytes, name: str, material: str,
                 qty: int, part: str, checks, summary_, extra_lines=None,
                 general_checks=None) -> str:
    s = summary_
    when = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    warn = s["检查项"] - s["通过"]
    if s["硬性错误"]:
        verdict = f"检查未通过（{s['硬性错误']} 项硬性错误）"
    elif warn:
        verdict = f"存在 {warn} 项提示，未发现硬性错误"
    else:
        verdict = f"本次检查全部通过（共 {s['检查项']} 项）"

    lines: list[str] = []
    lines.append(f"# 图纸验收报告 · {name}")
    lines.append("")
    lines.append("| 项目 | 内容 |")
    lines.append("|---|---|")
    lines.append(f"| 文件 | `{filename}` |")
    lines.append(f"| 文件 SHA-256 | `{sha256(dxf_bytes)}` |")
    lines.append(f"| 零件 / 类型 | {name} / {part} |")
    lines.append(f"| 材料 / 数量 | {material} / {qty} |")
    lines.append(f"| 验收时间 | {when} |")
    lines.append(f"| 规则版本 | {RULE_VERSION} |")
    lines.append(f"| 容差依据 | {s.get('tolerance_source', '程序默认 0.5mm（图纸未注明公差等级）')} |")
    lines.append(f"| 检查项 | {s['检查项']} 项（通过 {s['通过']}，硬性错误 {s['硬性错误']}） |")
    lines.append("")
    lines.append(f"## 结论\n\n**{verdict}**")
    lines.append("")
    if extra_lines:
        lines.append("## 说明")
        lines.append("")
        for ln in extra_lines:
            lines.append(f"- {ln}")
        lines.append("")
    if general_checks:
        lines.append("## 通用体检（不依赖零件类型）")
        lines.append("")
        lines.append("| 检查项 | 要求 | 实测 | 结果 |")
        lines.append("|---|---|---|---|")
        for g in general_checks:
            lines.append(f"| {g.name} | {g.expected} | {g.actual} | "
                         f"{'通过' if g.ok else '提示'} |")
        lines.append("")

    lines.append("## 逐项检查")
    lines.append("")
    lines.append("| 检查项 | 要求 | 实测 | 级别 | 结果 |")
    lines.append("|---|---|---|---|---|")
    for c in checks:
        lvl = "硬性" if c.severity == "hard" else "提示"
        res = "通过" if c.ok else "**不通过**"
        lines.append(f"| {c.name} | {c.expected} | {c.actual} | {lvl} | {res} |")
    lines.append("")
    lines.append("## 未覆盖范围（本报告不代表这些已合格）")
    lines.append("")
    lines.append(NOT_CHECKED)
    lines.append("")
    lines.append("> 本报告由 DrawingForge 自动生成。图纸由参数生成，"
                 "验收由独立读图程序完成——写图与读图是两套代码，结论不来自生成方自证。")
    return "\n".join(lines)
