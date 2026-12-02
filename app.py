"""DrawingForge · 网页版

产品定位（codex 评审后重排）：
  这不是"参数表单小玩具"，是**图纸验收台**——出图只是入口，价值在"能不能判断图纸对不对"。
  所以页面顺序是：结论 → 指标 → 图纸 → 逐项证据 → 报告下载。
  演示破坏移到折叠区，避免看起来像自测玩具。

两个入口：
  1) 生成并验收：按参数出图，再由独立读图程序回读比对
  2) 上传 DXF 验收：把已有图纸传进来，用同一套规则查
     —— 这一条才是领导会当场问的那个问题：「把我们厂里的图传进去，你能看出什么？」
"""
from __future__ import annotations

import io
import shutil
import tempfile
from pathlib import Path

import streamlit as st

from forge import general
from forge.extract import extract, bom, to_markdown
from forge.oqa import audit, summary
from forge.render import build, preview
from forge.report import build_report, sha256, RULE_VERSION
from forge import intake
from forge.schema import Manifest, ManifestError
from cli import tamper, shift_holes

st.set_page_config(page_title="DrawingForge · 图纸验收台", page_icon="📐",
                   layout="centered", initial_sidebar_state="collapsed")

CSS = """
<style>
  .block-container { max-width: 900px; padding-top: 2.4rem; padding-bottom: 4rem; }
  h1 { letter-spacing: -.03em; margin-bottom: .2rem; }
  h1 + div p { color: #5b6470; }
  [data-testid="stMetricValue"] { font-size: 1.55rem; font-weight: 650; }
  [data-testid="stMetricLabel"] { color: #5b6470; }
  hr { margin: 1.6rem 0; }
  .df-badge { display:inline-block; padding:.28rem .6rem; border-radius:6px;
              font-size:.78rem; font-weight:600; letter-spacing:.02em; }
  .df-pass { background:#e7f6ec; color:#11663a; }
  .df-fail { background:#fdecec; color:#8f1d1d; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

st.title("DrawingForge")
st.markdown(
    "**图纸验收台**：参数或 DXF 进来，逐项几何判定出去。"
    "图纸画得对不对，不靠眼睛，靠回读比对。"
)

st.markdown(
    f"""<div style="font-size:.86rem;color:#5b6470;line-height:1.75;margin:.6rem 0 1.2rem">
<b>会检查</b>：轮廓尺寸 · 孔径与孔位 · 法兰同心度与分布圆 · 孔均布 · 孔是否落在材料内 · 标题栏信息 · 板厚标注<br>
<b>不检查</b>：倒角 · 未注公差 · 表面粗糙度 · 材料热处理 · 三维装配 · 外部参照 —— 结论不会在这几项上假装合格
</div>""",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------- 参数区
def param_form(default_part: str = "法兰", prefix: str = "p"):
    part = st.radio("零件类型", ["法兰", "安装底板", "L 形支架"], horizontal=True,
                    index=["法兰", "安装底板", "L 形支架"].index(default_part),
                    key=f"{prefix}_part")
    with st.container(border=True):
        left, right = st.columns(2)
        if part == "法兰":
            with left:
                name = st.text_input("零件名称", "带凸台法兰", key=f"{prefix}_n1")
                material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
                od = st.number_input("外径 od (mm)", 40.0, 1000.0, 160.0, 5.0, key=f"{prefix}_od")
                idia = st.number_input("内孔 id (mm)", 5.0, 900.0, 50.0, 5.0, key=f"{prefix}_id")
            with right:
                thickness = st.number_input("厚度 (mm)", 1.0, 200.0, 20.0, 1.0, key=f"{prefix}_th")
                pcd = st.number_input("分布圆 PCD (mm)", 20.0, 950.0, 120.0, 5.0, key=f"{prefix}_pcd")
                hole_d = st.number_input("螺栓孔径 (mm)", 3.0, 40.0, 12.0, 1.0, key=f"{prefix}_hd")
                hole_n = st.number_input("螺栓孔数", 0, 24, 6, 1, key=f"{prefix}_hn")
            spec = dict(part="flange", name=name, material=material, qty=1,
                        thickness=thickness, od=od, id=idia, pcd=pcd,
                        hole_d=hole_d, hole_n=int(hole_n))
        elif part == "安装底板":
            with left:
                name = st.text_input("零件名称", "安装底板", key=f"{prefix}_n2")
                material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
                length = st.number_input("长 (mm)", 40.0, 2000.0, 200.0, 10.0, key=f"{prefix}_L2")
                width = st.number_input("宽 (mm)", 40.0, 2000.0, 120.0, 10.0, key=f"{prefix}_W2")
            with right:
                thickness = st.number_input("板厚 (mm)", 1.0, 100.0, 6.0, 1.0, key=f"{prefix}_th2")
                hole_d = st.number_input("四角孔径 (mm)", 3.0, 40.0, 8.0, 1.0, key=f"{prefix}_hd2")
                margin_max = max(5.0, min(length, width) / 2 - hole_d / 2 - 1.5)
                margin = st.number_input("孔心距边 (mm)", 5.0, float(margin_max),
                                         min(15.0, margin_max), 1.0, key=f"{prefix}_mg")
                qty = st.number_input("数量", 1, 999, 2, 1, key=f"{prefix}_q2")
            hx, hy = length / 2 - margin, width / 2 - margin
            holes = [dict(d=hole_d, x=-hx, y=-hy), dict(d=hole_d, x=hx, y=-hy),
                     dict(d=hole_d, x=-hx, y=hy), dict(d=hole_d, x=hx, y=hy)]
            spec = dict(part="plate", name=name, material=material, qty=int(qty),
                        thickness=thickness, length=length, width=width, holes=holes)
        else:
            with left:
                name = st.text_input("零件名称", "L 形支架", key=f"{prefix}_n3")
                material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
                length = st.number_input("长 (mm)", 40.0, 2000.0, 120.0, 10.0, key=f"{prefix}_L3")
                width = st.number_input("宽 (mm)", 40.0, 2000.0, 80.0, 10.0, key=f"{prefix}_W3")
            with right:
                thickness = st.number_input("料厚 (mm)", 1.0, 20.0, 3.0, 0.5, key=f"{prefix}_tk")
                leg_max = max(10.0, min(length, width) - 10.0)
                leg = st.number_input("腿宽 (mm)", 10.0, float(leg_max), min(30.0, leg_max), 5.0, key=f"{prefix}_leg")
                hole_d = st.number_input("孔径 (mm)", 3.0, 30.0, 9.0, 0.5, key=f"{prefix}_hb")
                qty = st.number_input("数量", 1, 999, 4, 1, key=f"{prefix}_q3")
            holes = [dict(d=hole_d, x=length * 0.25, y=-width / 2 + leg / 2),
                     dict(d=hole_d, x=-length * 0.125, y=-width / 2 + leg / 2),
                     dict(d=hole_d, x=-length / 2 + leg / 2, y=width * 0.19)]
            spec = dict(part="bracket", name=name, material=material, qty=int(qty),
                        thickness=thickness, length=length, width=width, leg=leg, holes=holes)
    return part, spec


def verdict_block(s, extra_note: str = ""):
    if s["硬性错误"]:
        st.markdown(
            f'<div style="padding:1rem 1.1rem;border-radius:10px;background:#fdecec;'
            f'border-left:4px solid #c62828;margin:.4rem 0 1rem">'
            f'<div style="font-size:.78rem;color:#8f1d1d;letter-spacing:.06em">结论</div>'
            f'<div style="font-size:1.25rem;font-weight:700;color:#8f1d1d">不可交付 · '
            f'{s["硬性错误"]} 项硬性错误</div>'
            f'<div style="font-size:.86rem;color:#8f1d1d;margin-top:.25rem">'
            f'这张图不该进车间 → {extra_note or "见下方逐项清单"}</div></div>',
            unsafe_allow_html=True)
    else:
        st.markdown(
            f'<div style="padding:1rem 1.1rem;border-radius:10px;background:#e7f6ec;'
            f'border-left:4px solid #1b7f4c;margin:.4rem 0 1rem">'
            f'<div style="font-size:.78rem;color:#11663a;letter-spacing:.06em">结论</div>'
            f'<div style="font-size:1.25rem;font-weight:700;color:#11663a">可交付 · '
            f'{s["检查项"]} 项已覆盖检查全部通过</div>'
            f'<div style="font-size:.86rem;color:#11663a;margin-top:.25rem">'
            f'不能据此认为倒角、公差、粗糙度合格——那些本版不验</div></div>',
            unsafe_allow_html=True)


def render_result(r: dict, key_prefix: str):
    s = r["summary"]
    verdict_block(s)

    a, b, c, d = st.columns(4)
    a.metric("检查项", s["检查项"])
    b.metric("通过", s["通过"])
    c.metric("硬性错误", s["硬性错误"])
    d.metric("覆盖得分", s["得分"], help="只用来横向比较同一零件的不同版本，不能抵消硬性错误")

    st.image(r["png"], caption=f"{r['name']} · A3 1:1 · 图号 {r['number']}")

    bad = [x for x in r["checks"] if not x.ok]
    if bad:
        st.markdown("#### 不合格项（先看这里）")
        st.dataframe([{"检查项": x.name, "要求": x.expected, "实测": x.actual,
                       "级别": "硬性" if x.severity == "hard" else "提示"}
                      for x in bad], use_container_width=True, hide_index=True)
    else:
        st.markdown("#### 不合格项")
        st.caption("无。以下全部检查项逐条通过。")

    with st.expander(f"全部 {s['检查项']} 项检查（给工程师看）", expanded=bool(bad)):
        st.dataframe([{"检查项": x.name, "要求": x.expected, "实测": x.actual,
                       "级别": "硬性" if x.severity == "hard" else "提示",
                       "结果": "通过" if x.ok else "不通过"} for x in r["checks"]],
                     use_container_width=True, hide_index=True)

    with st.expander("从图纸反读出的 BOM"):
        st.dataframe(r["bom_rows"], use_container_width=True, hide_index=True)

    c1, c2 = st.columns(2)
    c1.download_button("下载 DXF", data=r["dxf"], file_name=f"{r['name']}.dxf",
                       mime="application/octet-stream", use_container_width=True,
                       key=f"{key_prefix}_dxf")
    c2.download_button("下载验收报告 (.md)", data=r["report"].encode("utf-8"),
                       file_name=f"{r['name']}-验收报告.md", mime="text/markdown",
                       use_container_width=True, key=f"{key_prefix}_rep")

    with st.expander("这张图是怎么来的（manifest 原文 · 证据链）"):
        st.json(r["manifest"])
        st.code(f"回读到：圆 {r['n_circles']} / 多段线 {r['n_polylines']} / 文字 {r['n_texts']}"
                f"\n图层：{', '.join(r['layers'])}")


def run_generate(spec: dict, mode: str, extra_lines: list[str] | None = None) -> dict:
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
        s = summary(checks)
        dxf_bytes = Path(dxf).read_bytes()
        tampered = mode != "不动它（正常出图）"
        extra = ["本图由参数生成；验收由独立读图程序回读完成。"]
        if tampered:
            extra.insert(0, "⚠ 这是演示破坏品（人工改坏），不能作为合格图使用。")
        return {
            "png": Path(png).read_bytes(),
            "dxf": dxf_bytes,
            "summary": s,
            "checks": checks,
            "bom_rows": bom(facts, dxf),
            "manifest": m.dump(),
            "name": m.name,
            "number": f"DF-{m.part.upper()}-001",
            "mode": mode,
            "n_circles": len(facts.circles),
            "n_polylines": len(facts.polylines),
            "n_texts": len(facts.texts),
            "layers": list(facts.layers),
            "report": build_report(filename=f"{m.name}.dxf", dxf_bytes=dxf_bytes,
                                   name=m.name, material=m.material, qty=m.qty,
                                   part=m.part, checks=checks, summary_=s,
                                   extra_lines=extra),
        }
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


# ---------------------------------------------------------------- 主流程
tab_gen, tab_upload, tab_chat = st.tabs(
    ["① 生成并验收", "② 上传 DXF 验收", "③ 对话 · 参数表"]
)

with tab_gen:
    part, spec = param_form(prefix="gen")
    with st.expander("演示模式：故意把图改坏，看验收能不能抓到", expanded=False):
        mode = st.radio("破坏方式", ["不动它（正常出图）", "删掉一个孔", "整组孔偏移 3 mm"],
                        horizontal=True, label_visibility="collapsed", key="gen_mode")
    if "mode" not in dir():
        mode = "不动它（正常出图）"

    go = st.button("生成并验收", type="primary", use_container_width=True)


    if go:
        try:
            st.session_state["run"] = run_generate(spec, mode)
            st.session_state["run_spec"] = dict(spec)
        except ManifestError as e:
            st.session_state.pop("run", None)
            st.error(f"参数不合法：{e}")

    r = st.session_state.get("run")
    if r:
        if st.session_state.get("run_spec") != dict(spec):
            st.info("参数已改，点上面按钮重新出图。下面仍是上一次的结果。")
        st.divider()
        render_result(r, "gen")


with tab_upload:
    st.markdown(
        "两件事，分开做：**先做通用体检**（不认零件，任何 DXF 都能跑），"
        "**再做专项验收**（要指定零件类型与期望参数，才判得了尺寸对不对）。"
        "没有依据时只能报『读到了什么』，不能判合格——这条写在报告里。"
    )
    up = st.file_uploader("上传 DXF（单个文件）", type=["dxf"], accept_multiple_files=False)
    part2, spec2 = param_form(default_part="法兰", prefix="up")

    if up is not None:
        data = up.getvalue()
        if len(data) > 8 * 1024 * 1024:
            st.error("文件超过 8 MB。演示版只处理中小图纸，避免解析拖垮页面。")
        else:
            try:
                m2 = Manifest.from_dict(spec2)
            except ManifestError as e:
                st.error(f"验收依据参数不合法：{e}")
                m2 = None
            if m2 is not None:
                outdir = Path(tempfile.mkdtemp(prefix="dfup_"))
                gchk = []
                try:
                    p = outdir / "upload.dxf"
                    p.write_bytes(data)

                    # ---- 第一层：通用体检（不认零件）
                    gchk = general.inspect(p)
                    gs = general.summary(gchk)
                    st.markdown("#### 通用体检 · 不认零件，只查规范性")
                    g1, g2, g3 = st.columns(3)
                    g1.metric("检查项", gs["检查项"])
                    g2.metric("通过", gs["通过"])
                    g3.metric("提示", gs["提示"])
                    st.dataframe(
                        [{"检查项": c.name, "要求": c.expected, "实测": c.actual,
                          "结果": "通过" if c.ok else "提示"} for c in gchk],
                        use_container_width=True, hide_index=True)
                    st.caption(
                        "提示项不代表图纸一定错了，但会影响下料、加工或归档。"
                        "通用体检**不判断尺寸对不对**——那需要下面这组期望参数。")
                    st.divider()

                    st.markdown("#### 专项验收 · 按零件类型与期望参数判尺寸")
                    facts2 = extract(p)
                    if not facts2.circles and not facts2.polylines:
                        st.error("这个文件里没读到圆或多段线——可能不是 2D 图纸，"
                                 "或实体在图纸空间/外部参照里。本版不验收这类文件。")
                    else:
                        checks2 = audit(m2, facts2)
                        s2 = summary(checks2)
                        png2 = preview(p, outdir / "upload.png")
                        extra = [
                            f"文件由用户上传，SHA-256 见上表（可用于追溯是否为同一版图纸）。",
                            "读到的图层：" + "、".join(facts2.layers[:12]) +
                            ("…" if len(facts2.layers) > 12 else ""),
                            "只读取模型空间；嵌套块最多递归 4 层；不支持外部参照与三维实体。",
                        ]
                        r2 = {
                            "png": Path(png2).read_bytes(),
                            "dxf": data,
                            "summary": s2,
                            "checks": checks2,
                            "bom_rows": bom(facts2, p),
                            "manifest": m2.dump(),
                            "name": up.name.rsplit(".", 1)[0],
                            "number": f"DF-{m2.part.upper()}-001",
                            "n_circles": len(facts2.circles),
                            "n_polylines": len(facts2.polylines),
                            "n_texts": len(facts2.texts),
                            "layers": list(facts2.layers),
                            "report": build_report(filename=up.name, dxf_bytes=data,
                                                   name=up.name, material=m2.material,
                                                   qty=m2.qty, part=m2.part,
                                                   checks=checks2, summary_=s2,
                                                   extra_lines=extra),
                        }
                        st.divider()
                        render_result(r2, "up")
                except Exception as e:
                    st.error(f"这个文件读不了：{type(e).__name__}: {e}")
                    st.caption("常见原因：文件不是 ASCII/二进制 DXF、版本过新、"
                               "或实体都在块/外部参照里。本版直接报错，不会假装通过。")
                finally:
                    shutil.rmtree(outdir, ignore_errors=True)

# ---------------------------------------------------------------- ③ 对话 · 参数表
with tab_chat:
    st.markdown(
        "**说一句需求**，或者传一张参数表（CSV）。系统只做一件事：把话变成一套**待确认的参数**——"
        "缺什么问什么，两个来源对不上就拦下来，你点头之后才出图。"
    )
    st.caption(
        "当前对话入口只支持**四角等径通孔的安装底板**。圆柱、盲孔、沉孔、装配体、钣金折弯一律明确拒绝，"
        "不偷偷降级成别的零件——那才是最容易糊弄人的地方。"
    )

    ss = st.session_state
    ss.setdefault("chat_log", [])
    ss.setdefault("draft", {})
    ss.setdefault("confirm_snap", None)
    ss.setdefault("chat_run", None)

    def _say(role: str, text: str) -> None:
        ss.chat_log.append((role, text))

    with st.form("chat_form", clear_on_submit=True):
        msg = st.text_input(
            "一句话需求（底板）",
            placeholder="例：安装底板，长 20 厘米、宽 12 厘米、厚 6 毫米，"
                        "四角通孔直径 8 毫米，孔心距边 15 毫米，Q235B，数量 2",
        )
        sent = st.form_submit_button("发送", type="primary", use_container_width=True)
    if sent and msg.strip():
        _say("user", msg.strip())
        fixed = intake.apply_unit_statement(ss.draft, msg)
        if fixed:
            ss.confirm_snap = None
            _say("system", "补上单位了：" + "、".join(intake.LABEL[f] for f in fixed)
                 + "。按毫米计。")
            st.rerun()
        try:
            cand = intake.parse_plate_message(msg)
        except intake.UnsupportedError as e:
            _say("system", "🔵 **这一段不支持**\n\n" + str(e))
        except intake.IntakeError as e:
            _say("system", f"🔴 没读出来：{e}")
        else:
            draft, conf, revs = intake.merge(ss.draft, cand)
            ss.draft = draft
            ss.confirm_snap = None
            for _f, _old, _new in revs:
                _say("system",
                     f"「{intake.LABEL[_f]}」按你这次说的改了：{_old.value}{_old.unit} → "
                     f"{_new.value}{_new.unit}。同一来源后说的算修改，不当冲突。")
            _say("system", "读到 " + str(len(cand)) + " 个字段："
                 + "、".join(intake.LABEL[k] for k in cand) + "。")
            if conf:
                _say("system", "⚠️ 和已有来源冲突：" + "、".join(intake.LABEL[c] for c in conf)
                     + "。先选一个，我不替你猜。")

    with st.form("csv_form", clear_on_submit=True):
        up_csv = st.file_uploader("或用参数表（CSV，单行；列名固定）", type=["csv"])
        st.caption("列名：" + ", ".join(intake.CSV_COLS) + "（units 只能是 mm 或 cm）")
        if st.form_submit_button("读入这张表"):
            if up_csv is None:
                st.warning("还没选文件。")
            else:
                try:
                    cand = intake.parse_plate_csv(up_csv.getvalue())
                except intake.IntakeError as e:
                    _say("system", f"🔴 参数表读不了：{e}")
                else:
                    draft, conf, revs = intake.merge(ss.draft, cand)
                    ss.draft = draft
                    ss.confirm_snap = None
                    for _f, _old, _new in revs:
                        _say("system", f"「{intake.LABEL[_f]}」按表里的值改了："
                             f"{_old.value}{_old.unit} → {_new.value}{_new.unit}")
                    _say("system", f"已读入 {up_csv.name}：" + str(len(cand)) + " 个字段。")
                    if conf:
                        _say("system", "⚠️ 和对话里的值冲突："
                             + "、".join(intake.LABEL[c] for c in conf) + "。")

    if ss.chat_log:
        for role, text in ss.chat_log[-12:]:
            with st.chat_message("user" if role == "user" else "assistant"):
                st.markdown(text)

    if not ss.draft:
        st.info("还没读到参数。上面说一句，或者传一张参数表。")
    else:
        st.markdown("#### 参数候选（每个值都带来源）")
        st.dataframe(intake.confirm_rows(ss.draft), use_container_width=True, hide_index=True)

        conflicts = [f for f, c in ss.draft.items() if c.status == "conflict"]
        for f in conflicts:
            opts = intake.conflict_options(ss.draft[f])
            st.warning(f"**{intake.LABEL[f]}有两个来源，对不上。** 选一个再往下走。")
            pick = st.radio(intake.LABEL[f], opts, key=f"cf_{f}", horizontal=True,
                            label_visibility="collapsed")
            if st.button(f"采用这个{intake.LABEL[f]}", key=f"cfb_{f}"):
                ss.draft[f] = intake.resolve_conflict(ss.draft[f], opts.index(pick))
                ss.confirm_snap = None
                _say("system", f"{intake.LABEL[f]} 按你选的定了：{ss.draft[f].value} {ss.draft[f].unit}")
                st.rerun()

        miss = intake.missing(ss.draft)
        if miss:
            if conflicts:
                st.info("先把上面的冲突选定，剩下的我再问。")
            else:
                unitless = [f for f in miss
                            if ss.draft.get(f) is not None and ss.draft[f].status == "unit_missing"]
                others = [f for f in miss if f not in unitless]
                lines = []
                if unitless:
                    lines.append("**" + "、".join(intake.LABEL[f] for f in unitless)
                                 + "** 都没写单位——是毫米还是厘米？回一句「都是毫米」就行。")
                for f in others:
                    lines.append(intake.question(f))
                st.info("还差这些：\n\n" + "\n\n".join(lines))
        else:
            spec = intake.to_spec(ss.draft)
            _m = float(ss.draft["margin"].value)
            st.success(
                f"**确认单**：安装底板 {spec['length']:g} × {spec['width']:g} × {spec['thickness']:g} mm，"
                f"四角通孔 Ø{spec['hole_d']:g}，孔心距边 {_m:g} mm，"
                f"{spec['material']}，数量 {spec['qty']}。\n\n"
                "四孔位置是按「孔心距边」用模板算出来的——这一点写在确认单里，不藏在代码里。"
            )
            if ss.confirm_snap and ss.confirm_snap != spec:
                ss.confirm_snap = None
                st.info("参数变了，上一次的确认作废。重新点下面的按钮。")
            if st.button("确认并生成", type="primary", use_container_width=True, key="chat_go"):
                ss.confirm_snap = dict(spec)
                ss.chat_run = run_generate(
                    spec, "不动它（正常出图）",
                    extra_lines=["本图来自对话 / 参数表入口。",
                                 "需求依据：" + intake.source_digest(ss.draft)],
                )
            if ss.chat_run:
                st.divider()
                render_result(ss.chat_run, "chat")

st.divider()
st.caption(
    f"规则版本 {RULE_VERSION} · 写图与读图是两套独立代码（ezdxf 生成 / 独立回读），"
    "结论不来自生成方自证。"
)
st.caption("姚鸿韬 · 数学与应用数学 2027 届 · 求职方向：AI 应用开发 / CAD 自动化")
