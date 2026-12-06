"""Presentation of independent drawing checks for production review."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from .oqa import TOL
from .tolerance import linear_tolerance


@dataclass(frozen=True)
class Decision:
    verdict: str
    action: str
    issues: tuple[str, ...]


def _deviation(check, facts):
    """Return a comparable deviation only for an unambiguous linear measurement."""
    expected = re.fullmatch(r"Ø?(\d+(?:\.\d+)?)", check.expected.strip())
    actual = re.fullmatch(r"Ø?(\d+(?:\.\d+)?)(?: mm)?", check.actual.strip())
    if not expected or not actual:
        return None
    wanted, measured = float(expected.group(1)), float(actual.group(1))
    tolerance = linear_tolerance(facts.tol_grade, wanted) or TOL
    return abs(wanted - measured), abs(wanted - measured) / tolerance


def decision(checks=None, facts=None, *, missing: str = "验收依据") -> Decision:
    if checks is None:
        return Decision(f"需补证据（缺 {missing}）", "补齐并确认验收依据后再送审", ())
    failed = [check for check in checks if not check.ok]
    ranked = []
    for index, check in enumerate(failed):
        deviation = _deviation(check, facts) if facts is not None else None
        if deviation:
            delta, ratio = deviation
            issue = (f"{check.name}：要求 {check.expected}，图纸 {check.actual}"
                     f" → 差 {delta:.1f} mm（超差 {ratio:.1f} 倍）")
        else:
            ratio = -1.0
            issue = f"{check.name}：要求 {check.expected}，图纸 {check.actual}"
        ranked.append((-ratio, index, issue))
    issues = tuple(row[2] for row in sorted(ranked)[:3])
    if any(check.severity == "hard" for check in failed):
        return Decision("本次检查未通过", "先修正硬性错误，再送审", issues)
    if failed:
        return Decision("需补证据（缺提示项确认）", "确认提示项后再决定是否送审", issues)
    return Decision("本次检查通过", "按已确认参数准备生产前，请核对未覆盖范围", ())


def batch_rows(results: list[dict]) -> list[dict]:
    return [{"文件名": result["filename"], "结论": result["decision"].verdict,
             "硬性错误数": result["hard_count"], "提示数": result["warning_count"],
             "用时": f"{result['elapsed']:.2f} s"} for result in results]


def batch_csv(results: list[dict]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["文件名", "结论", "硬性错误数", "提示数", "用时"])
    writer.writeheader()
    writer.writerows(batch_rows(results))
    return output.getvalue().encode("utf-8-sig")
