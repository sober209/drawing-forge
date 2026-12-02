"""DrawingForge · 网页版

设计取舍（codex 评审建议）：入口用**参数表单**，不用自然语言。
理由是语言只是入口，价值在"能不能判断图纸对不对"。
所以页面主次是：参数 → 出图 → 验收清单，三个破坏按钮用来现场证明验收真的有效。
"""
from __future__ import annotations

import io
import shutil
import tempfile
from pathlib import Path

import streamlit as st

from forge.extract import extract, bom, to_markdown
from forge.oqa import audit, summary
from forge.render import build, preview
from forge.schema import Manifest, ManifestError
from cli import tamper, shift_holes

st.set_page_config(page_title="DrawingForge · CAD 图纸生成与验收", page_icon="📐",
                   layout="centered", initial_sidebar_state="collapsed")

CSS = """
<style>
  .block-container { max-width: 880px; padding-top: 3.2rem; padding-bottom: 4rem; }
  h1, h2, h3 { letter-spacing: -.02em; }
  [data-testid="stMetricValue"] { font-size: 1.6rem; font-weight: 650; }
  [data-testid="stMetricLabel"] { text-transform: none; }
  hr { margin: 1.8rem 0; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

st.title("DrawingForge")
st.markdown(
    "把一句话变成一张**能被机器验收的图纸**：参数先进 manifest，由代码出图，"
    "再由独立读图程序回读比对。图画得对不对，不靠眼睛，靠证据。"
)


# ---------------------------------------------------------------- 参数区
part = st.radio("零件类型", ["法兰", "安装底板", "L 形支架"], horizontal=True)

with st.container(border=True):
    left, right = st.columns(2)
    if part == "法兰":
        with left:
            name = st.text_input("零件名称", "带凸台法兰")
            material = st.text_input("材料", "Q235B")
            od = st.number_input("外径 od (mm)", 40.0, 1000.0, 160.0, 5.0)
            idia = st.number_input("内孔 id (mm)", 5.0, 900.0, 50.0, 5.0)
        with right:
            thickness = st.number_input("厚度 (mm)", 1.0, 200.0, 20.0, 1.0)
            pcd = st.number_input("分布圆 PCD (mm)", 20.0, 950.0, 120.0, 5.0)
            hole_d = st.number_input("螺栓孔径 (mm)", 3.0, 40.0, 12.0, 1.0)
            hole_n = st.number_input("螺栓孔数", 0, 24, 6, 1)
        spec = dict(part="flange", name=name, material=material, qty=1, thickness=thickness,
                    od=od, id=idia, pcd=pcd, hole_d=hole_d, hole_n=int(hole_n))
    elif part == "安装底板":
        with left:
            name = st.text_input("零件名称", "安装底板")
            material = st.text_input("材料", "Q235B")
            length = st.number_input("长 (mm)", 40.0, 2000.0, 200.0, 10.0)
            width = st.number_input("宽 (mm)", 40.0, 2000.0, 120.0, 10.0)
        with right:
            thickness = st.number_input("板厚 (mm)", 1.0, 100.0, 6.0, 1.0)
            hole_d = st.number_input("四角孔径 (mm)", 3.0, 40.0, 8.0, 1.0)
            margin_max = max(5.0, min(length, width) / 2 - hole_d / 2 - 1.5)
            margin = st.number_input("孔心距边 (mm)", 5.0, float(margin_max), min(15.0, margin_max), 1.0)
            qty = st.number_input("数量", 1, 999, 2, 1)
        hx, hy = length / 2 - margin, width / 2 - margin
        holes = [dict(d=hole_d, x=-hx, y=-hy), dict(d=hole_d, x=hx, y=-hy),
                 dict(d=hole_d, x=-hx, y=hy), dict(d=hole_d, x=hx, y=hy)]
        spec = dict(part="plate", name=name, material=material, qty=int(qty),
                    thickness=thickness, length=length, width=width, holes=holes)
    else:
        with left:
            name = st.text_input("零件名称", "L 形支架")
            material = st.text_input("材料", "Q235B")
            length = st.number_input("长 (mm)", 40.0, 2000.0, 120.0, 10.0)
            width = st.number_input("宽 (mm)", 40.0, 2000.0, 80.0, 10.0)
        with right:
            thickness = st.number_input("料厚 (mm)", 1.0, 20.0, 3.0, 0.5)
            leg_max = max(10.0, min(length, width) - 10.0)
            leg = st.number_input("腿宽 (mm)", 10.0, float(leg_max), min(30.0, leg_max), 5.0)
            hole_d = st.number_input("孔径 (mm)", 3.0, 30.0, 9.0, 0.5)
            qty = st.number_input("数量", 1, 999, 4, 1)
        holes = [dict(d=hole_d, x=length * 0.25, y=-width / 2 + leg / 2),
                 dict(d=hole_d, x=-length * 0.125, y=-width / 2 + leg / 2),
                 dict(d=hole_d, x=-length / 2 + leg / 2, y=width * 0.19)]
        spec = dict(part="bracket", name=name, material=material, qty=int(qty),
                    thickness=thickness, length=length, width=width, leg=leg, holes=holes)

# ---------------------------------------------------------------- 破坏方式
st.markdown("**演示破坏**（用来证明验收不是摆设）")
mode = st.radio("选择", ["不动它（正常出图）", "删掉一个孔", "整组孔偏移 3 mm"],
                horizontal=True, label_visibility="collapsed")

go = st.button("生成并验收", type="primary", use_container_width=True)


def run_once(spec: dict, mode: str) -> dict:
    """生成一次，结果全部转成 bytes / 纯数据返回。

    临时目录用完立刻删（云端长期运行会累积）；
    结果存进 session_state，这样点下载按钮触发重跑时结果不会消失。
    """
    m = Manifest.from_dict(spec)
    outdir = Path(tempfile.mkdtemp(prefix="df_"))
    try:
        dxf = build(m, outdir / "part.dxf")
        if mode == "删掉一个孔":
            tamper(dxf)
        elif mode.startswith("整组孔"):
            shift_holes(dxf, 3.0)

        png = preview(dxf, outdir / "part.png")
        facts = extract(dxf)
        checks = audit(m, facts)
        return {
            "png": Path(png).read_bytes(),
            "dxf": Path(dxf).read_bytes(),
            "summary": summary(checks),
            "checks": checks,
            "bom_rows": bom(facts, dxf),
            "manifest": m.dump(),
            "name": m.name,
            "mode": mode,
            "n_circles": len(facts.circles),
            "n_polylines": len(facts.polylines),
            "n_texts": len(facts.texts),
            "layers": list(facts.layers),
        }
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


if go:
    try:
        st.session_state["run"] = run_once(spec, mode)
        st.session_state["run_spec"] = dict(spec)
    except ManifestError as e:
        st.session_state.pop("run", None)
        st.error(f"参数不合法：{e}")

r = st.session_state.get("run")
if r:
    if st.session_state.get("run_spec") != dict(spec):
        st.info("参数已改，点上面的「生成并验收」重新出图。下面仍是上一次的结果。")

    s = r["summary"]
    st.divider()
    a, b, c, d = st.columns(4)
    a.metric("检查项", s["检查项"])
    b.metric("通过", s["通过"])
    c.metric("硬性错误", s["硬性错误"])
    d.metric("得分", s["得分"])

    if s["硬性错误"]:
        st.error(f"结论：{s['结论']}——这张图不该进车间")
    else:
        st.success(f"结论：{s['结论']}")

    st.image(r["png"], caption=f"{r['name']} · {s['结论']}")

    st.markdown("#### 验收清单")
    rows = [{"检查项": c_.name, "要求": c_.expected, "实测": c_.actual,
             "结果": "通过" if c_.ok else "不通过",
             "级别": "硬性" if c_.severity == "hard" else "提示"} for c_ in r["checks"]]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    st.markdown("#### 从图纸反读出的 BOM")
    st.dataframe(r["bom_rows"], use_container_width=True, hide_index=True)

    tampered = r["mode"] != "不动它（正常出图）"
    suffix = {"删掉一个孔": "-tampered-missing-hole",
              "整组孔偏移 3 mm": "-tampered-shifted-3mm"}.get(r["mode"], "")
    if tampered:
        st.warning("这是**演示破坏品**：图纸已被故意改坏，不能当合格图交付。"
                   "下载仅用于你自己在 CAD 里对照检查。")
    st.download_button(
        "下载演示破坏品（不可交付）" if tampered else "下载已验收 DXF",
        data=r["dxf"],
        file_name=f"{(Path(spec['name']).stem or 'part')}{suffix}.dxf",
        mime="application/octet-stream")

    st.caption("以下两段是给工程师看的证据链，面向业务演示时可以跳过。")
    with st.expander("这张图是怎么生成的（manifest 原文）"):
        st.json(r["manifest"])
    with st.expander("独立读图的证据（extract 结果）"):
        st.code(f"圆 {r['n_circles']} / 多段线 {r['n_polylines']} / 文字 {r['n_texts']}"
                f"\n图层：{', '.join(r['layers'])}")

st.divider()
st.caption("姚鸿韬 · 2027 届本科 · 数学与应用数学 · 求职方向：AI 应用开发 / CAD 自动化")
st.caption(
    "当前版本验证的是：轮廓尺寸、孔的直径与位置、法兰同心度与分布圆、标题栏信息、"
    "孔是否落在材料内。**不验证**倒角、公差、表面粗糙度、三维装配——报告里不会假装验过。"
)



