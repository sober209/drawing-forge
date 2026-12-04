"""DrawingForge 图纸验收台：独立回读验收与可交互设计展示。"""
from __future__ import annotations

import shutil
from html import escape
import tempfile
from pathlib import Path

import streamlit as st

from forge import general
from forge import intake
from forge import ai_intake
from forge.extract import extract, bom, to_markdown
from forge.oqa import audit, summary
from forge.render import build, preview
from forge.report import build_report, sha256, RULE_VERSION
from forge.schema import Manifest, ManifestError
from cli import tamper, shift_holes
from ui.presentation import render_shell, render_gallery, showcase_enabled
from ui.ai_settings import configs as ai_configs
from ui.ai_review import render_confirmation, render_usage

st.set_page_config(page_title="DrawingForge · 图纸验收台", page_icon=":material/design_services:",
                   layout="wide", initial_sidebar_state="collapsed")

BEFORE_DESIGN = render_shell()


def verdict_text(s):
    """与检查范围一致的说法：只对已覆盖项下结论。"""
    if s["硬性错误"]:
        return "fail", f"检查未通过：{s['硬性错误']} 项硬性错误", "先处理异常项，再重新验收"
    warn = s["检查项"] - s["通过"]
    if warn:
        return "warn", f"存在 {warn} 项提示，未发现硬性错误", "提示项会影响下料或归档，建议逐条确认"
    return "pass", f"本次检查全部通过，共 {s['检查项']} 项", "范围见右上角「检查范围」"


def external_read_report(filename: str, facts, bom_rows: list[dict], general_checks: list) -> str:
    """外部图纸只读报告：读取结果不冒充尺寸验收。"""
    lines = [f"# 外部图纸读取报告 · {filename}", "", "## 读取分级", "",
             f"- Level {facts.read_level}：图层、图元、单位、标题栏与块属性已读取。",
             f"- 单位：{facts.unit_name}（INSUNITS={facts.insunits}）。"
             + ("单位未知，请确认，未默认按毫米解释。" if not facts.insunits else ""),
             f"- 图元统计：{facts.counts}。",
             f"- 尺寸判定状态：{facts.assessment_reason()}。"]
    if facts.title:
        lines += ["", "## 标题栏", "", "| 字段 | 读取值 |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in facts.title.items()]
    if bom_rows:
        cols = list(bom_rows[0])
        lines += ["", f"## BOM（{len(bom_rows)} 行）", "", "| " + " | ".join(cols) + " |",
                  "|" + "|".join(["---"] * len(cols)) + "|"]
        lines += ["| " + " | ".join(str(row.get(c, "")) for c in cols) + " |" for row in bom_rows]
    lines += ["", "## 通用检查提示", "", "| 检查项 | 实测 | 结果 |", "|---|---|---|"]
    lines += [f"| {c.name} | {c.actual} | {'通过' if c.ok else '提示'} |" for c in general_checks]
    lines += ["", "> 本报告只说明读取结果；未建立尺寸验收依据，不输出尺寸通过/不通过结论。"]
    return "\n".join(lines)


def param_form(default_part: str = "法兰", prefix: str = "p", ask_first: bool = False):
    parts = ["法兰", "安装底板", "L 形支架"]
    if ask_first:
        part = st.selectbox("零件类型", parts, index=None, placeholder="请选择零件类型",
                            key=f"{prefix}_part")
        if part is None:
            return None, None
    else:
        part = st.radio("零件类型", parts, horizontal=True,
                        index=parts.index(default_part), key=f"{prefix}_part")
    if part == "法兰":
        c1, c2 = st.columns(2, gap="medium")
        with c1:
            od = st.number_input("外径（mm）", 40.0, 1000.0, 160.0, 5.0, key=f"{prefix}_od")
            thickness = st.number_input("厚度（mm）", 1.0, 200.0, 20.0, 1.0, key=f"{prefix}_th")
            hole_d = st.number_input("螺栓孔直径（mm）", 3.0, 40.0, 12.0, 1.0, key=f"{prefix}_hd")
            name = st.text_input("零件名称", "法兰", key=f"{prefix}_n1")
        with c2:
            idia = st.number_input("内孔直径（mm）", 5.0, 900.0, 50.0, 5.0, key=f"{prefix}_id")
            pcd = st.number_input("分布圆直径（mm）", 20.0, 950.0, 120.0, 5.0, key=f"{prefix}_pcd")
            hole_n = st.number_input("螺栓孔数", 0, 24, 6, 1, key=f"{prefix}_hn")
            material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
        spec = dict(part="flange", name=name, material=material, qty=1,
                    thickness=thickness, od=od, id=idia, pcd=pcd,
                    hole_d=hole_d, hole_n=int(hole_n))
        return part, spec

    if part == "安装底板":
        c1, c2 = st.columns(2, gap="medium")
        with c1:
            length = st.number_input("长度（mm）", 40.0, 2000.0, 200.0, 10.0, key=f"{prefix}_L2")
            thickness = st.number_input("板厚（mm）", 1.0, 100.0, 6.0, 1.0, key=f"{prefix}_th2")
            margin_max = max(5.0, min(length, 120.0) / 2 - 8.0 / 2 - 1.5)
            margin = st.number_input("孔心距边（mm）", 5.0, float(margin_max),
                                     min(15.0, margin_max), 1.0, key=f"{prefix}_mg")
            name = st.text_input("零件名称", "安装底板", key=f"{prefix}_n2")
        with c2:
            width = st.number_input("宽度（mm）", 40.0, 2000.0, 120.0, 10.0, key=f"{prefix}_W2")
            hole_d = st.number_input("四角通孔直径（mm）", 3.0, 40.0, 8.0, 1.0, key=f"{prefix}_hd2")
            qty = st.number_input("数量", 1, 999, 2, 1, key=f"{prefix}_q2")
            material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
        hx, hy = length / 2 - margin, width / 2 - margin
        holes = [dict(d=hole_d, x=-hx, y=-hy), dict(d=hole_d, x=hx, y=-hy),
                 dict(d=hole_d, x=-hx, y=hy), dict(d=hole_d, x=hx, y=hy)]
        spec = dict(part="plate", name=name, material=material, qty=int(qty),
                    thickness=thickness, length=length, width=width, holes=holes)
        return part, spec

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        length = st.number_input("长度（mm）", 40.0, 2000.0, 120.0, 10.0, key=f"{prefix}_L3")
        thickness = st.number_input("料厚（mm）", 1.0, 20.0, 3.0, 0.5, key=f"{prefix}_tk")
        hole_d = st.number_input("孔径（mm）", 3.0, 30.0, 9.0, 0.5, key=f"{prefix}_hb")
        name = st.text_input("零件名称", "L 形支架", key=f"{prefix}_n3")
    with c2:
        width = st.number_input("宽度（mm）", 40.0, 2000.0, 80.0, 10.0, key=f"{prefix}_W3")
        leg_max = max(10.0, min(length, width) - 10.0)
        leg = st.number_input("腿宽（mm）", 10.0, float(leg_max), min(30.0, leg_max), 5.0, key=f"{prefix}_leg")
        qty = st.number_input("数量", 1, 999, 4, 1, key=f"{prefix}_q3")
        material = st.text_input("材料", "Q235B", key=f"{prefix}_m1")
    holes = [dict(d=hole_d, x=length * 0.25, y=-width / 2 + leg / 2),
             dict(d=hole_d, x=-length * 0.125, y=-width / 2 + leg / 2),
             dict(d=hole_d, x=-length / 2 + leg / 2, y=width * 0.19)]
    spec = dict(part="bracket", name=name, material=material, qty=int(qty),
                thickness=thickness, length=length, width=width, leg=leg, holes=holes)
    return part, spec


def render_result(r: dict, key_prefix: str, allow_dxf: bool = True, meta: str = ""):
    s = r["summary"]
    kind, head, sub = verdict_text(s)
    st.markdown(
        f'<div class="df-status"><span class="t df-{kind}">{head}</span>'
        f'<span class="d">{sub}</span></div>', unsafe_allow_html=True)
    if meta:
        st.markdown(f'<div class="df-meta">{escape(meta)}</div>', unsafe_allow_html=True)

    warn = s["检查项"] - s["通过"]
    st.caption(f"共 {s['检查项']} 项，通过 {s['通过']} 项，硬性错误 {s['硬性错误']} 项，提示 {warn} 项")

    bad = [x for x in r["checks"] if not x.ok]
    if bad:
        st.markdown("**异常项**")
        st.dataframe([{"检查项": x.name, "要求": x.expected, "检测值": x.actual,
                       "级别": "硬性" if x.severity == "hard" else "提示"}
                      for x in bad], use_container_width=True, hide_index=True)

    st.image(r["png"])

    with st.expander(f"全部检查（{s['检查项']}）"):
        st.dataframe([{"检查项": x.name, "要求": x.expected, "检测值": x.actual,
                       "级别": "硬性" if x.severity == "hard" else "提示",
                       "结果": "通过" if x.ok else "不通过"} for x in r["checks"]],
                     use_container_width=True, hide_index=True)

    with st.expander("物料信息"):
        st.dataframe(r["bom_rows"], use_container_width=True, hide_index=True)

    with st.expander("验收依据"):
        st.markdown(f'<div class="df-meta">文件 SHA-256：{sha256(r["dxf"])}</div>',
                    unsafe_allow_html=True)
        st.json(r["manifest"])
        st.caption(f"回读到：圆 {r['n_circles']}，多段线 {r['n_polylines']}，文字 {r['n_texts']}")

    c1, c2 = st.columns(2)
    if allow_dxf:
        c1.download_button("下载 DXF", data=r["dxf"], file_name=f"{r['name']}.dxf",
                           mime="application/octet-stream", use_container_width=True,
                           key=f"{key_prefix}_dxf")
        c2.download_button("下载验收报告", data=r["report"].encode("utf-8"),
                           file_name=f"{r['name']}-验收报告.md", mime="text/markdown",
                           use_container_width=True, key=f"{key_prefix}_rep")
    else:
        c1.download_button("下载验收报告", data=r["report"].encode("utf-8"),
                           file_name=f"{r['name']}-验收报告.md", mime="text/markdown",
                           use_container_width=True, key=f"{key_prefix}_rep")


def run_generate(spec: dict, mode: str = "不动它（正常出图）",
                 extra_lines: list[str] | None = None) -> dict:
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
        s = summary(checks, facts)
        dxf_bytes = Path(dxf).read_bytes()
        tampered = mode != "不动它（正常出图）"
        extra = list(extra_lines or [])
        extra.append("本图由参数生成，验收由独立读图程序回读完成。")
        if tampered:
            extra.insert(0, "这是演示用的改坏件，不能作为合格图使用。")
        return {
            "png": Path(png).read_bytes(), "dxf": dxf_bytes, "summary": s,
            "checks": checks, "bom_rows": bom(facts, dxf), "manifest": m.dump(),
            "name": m.name, "mode": mode,
            "n_circles": len(facts.circles), "n_polylines": len(facts.polylines),
            "n_texts": len(facts.texts), "layers": list(facts.layers),
            "report": build_report(filename=f"{m.name}.dxf", dxf_bytes=dxf_bytes,
                                   name=m.name, material=m.material, qty=m.qty,
                                   part=m.part, checks=checks, summary_=s,
                                   extra_lines=extra),
        }
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


# ---------------------------------------------------------------- 页头
st.markdown('<div id="workspace"></div>', unsafe_allow_html=True)
if not BEFORE_DESIGN:
    st.markdown('<div class="df-overline">YOUR WORKSPACE</div>', unsafe_allow_html=True)
head_l, head_r = st.columns([5, 1], vertical_alignment="center")
with head_l:
    st.title("图纸验收台" if BEFORE_DESIGN else "开始一张新图纸。")
    if not BEFORE_DESIGN:
        st.markdown('<div class="df-workspace-intro">选择下方功能：从参数生成图纸、验收已有 DXF，或从需求整理参数。</div>', unsafe_allow_html=True)
with head_r:
    with st.popover("检查范围"):
        st.markdown("**支持的零件**\n\n法兰、安装底板、L 形支架展开图。")
        st.markdown("**检查项目**\n\n按零件类型检查轮廓尺寸、孔径、孔数、孔位、标题栏，"
                    "以及同心度、均布、孔是否落在材料内等几何关系。")
        st.markdown("**未覆盖**\n\n凸台、倒角、制造公差、表面粗糙度、热处理、焊接符号、"
                    "三维装配与干涉。")
        st.markdown("**文件读取**\n\n外部 DXF 先做 Level 0/1 通用读取，可识别单位、标题栏、块属性与 BOM；"
                    "只有识别到单一零件轮廓和孔几何、并填写验收依据后，才进入尺寸验收。")
        st.markdown("**边界**\n\n不支持外部参照、图纸空间布局和三维实体尺寸验收。")

tab_gen, tab_upload, tab_chat = st.tabs(["生成并验收", "上传 DXF 验收", "需求与参数表"])

LEFT_RIGHT = [34, 66]


def _placeholder(text: str) -> None:
    if BEFORE_DESIGN:
        st.markdown(f'<div class="df-empty">{text}</div>', unsafe_allow_html=True)
        return
    st.markdown(
        '<div class="df-empty"><div class="df-empty-symbol">'
        '<svg viewBox="0 0 36 36" aria-hidden="true"><path d="M22 4H9a3 3 0 0 0-3 3v23a3 3 0 0 0 3 3h18a3 3 0 0 0 3-3V12Z"/>'
        '<path d="M22 4v8h8"/><circle cx="17" cy="21" r="6"/><path d="M8 21h18M17 13v16"/></svg>'
        '</div><h3>图纸将在这里展开。</h3>'
        f'<p>{text}</p><span class="df-empty-note">生成 → 独立回读 → 逐项比对</span></div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- 生成并验收
with tab_gen:
    col_form, col_result = st.columns(LEFT_RIGHT, gap="large")

    with col_form, st.container(border=not BEFORE_DESIGN, key="df_col_form"):
        part, spec = param_form(prefix="gen")
        with st.expander("演示：把图改坏，看能不能抓到"):
            mode = st.radio("破坏方式", ["不动它（正常出图）", "删掉一个孔", "整组孔偏移 3 mm"],
                            horizontal=True, label_visibility="collapsed", key="gen_mode")
        go = st.button("生成并验收", type="primary", use_container_width=True)
        if go:
            try:
                st.session_state["run"] = run_generate(spec, mode)
                st.session_state["run_spec"] = dict(spec)
            except ManifestError as e:
                st.session_state.pop("run", None)
                st.error(f"请检查参数：{e}")

    with col_result, st.container(border=not BEFORE_DESIGN, key="df_col_result"):
        r = st.session_state.get("run")
        if not r:
            _placeholder("填好左侧参数后点「生成并验收」，图纸与验收结果出现在这里。")
        else:
            if st.session_state.get("run_spec") != dict(spec):
                st.caption("参数已更新，当前结果对应上次参数。")
            render_result(r, "gen", allow_dxf=True)

# ---------------------------------------------------------------- 上传 DXF
with tab_upload:
    up = None
    data = None
    part2 = None
    spec2 = None
    do_audit = False

    col_in, col_out = st.columns(LEFT_RIGHT, gap="large")

    with col_in, st.container(border=not BEFORE_DESIGN, key="df_col_in"):
        up = st.file_uploader("上传 DXF", type=["dxf"], accept_multiple_files=False,
                              max_upload_size=8)
        st.caption("单个 DXF 文件，最大 8 MB")
        st.divider()
        st.markdown("**尺寸验收**")
        st.caption("尺寸判定需要验收依据。填写后提交，才判尺寸对不对。")
        part2, spec2 = param_form(prefix="up", ask_first=True)
        if part2 is None:
            st.caption("先选择零件类型。")
        else:
            do_audit = st.button("开始尺寸验收", type="primary", use_container_width=True)

    with col_out, st.container(border=not BEFORE_DESIGN, key="df_col_out"):
        if up is None:
            _placeholder("上传 DXF 后，这里先做文件检查；填好验收依据再做尺寸验收。")
        else:
            data = up.getvalue()
            if len(data) > 8 * 1024 * 1024:
                st.error("文件超过 8 MB，请上传较小的文件。")
            else:
                outdir = Path(tempfile.mkdtemp(prefix="dfup_"))
                try:
                    p = outdir / "upload.dxf"
                    p.write_bytes(data)
                    gchk = general.inspect(p)
                    gs = general.summary(gchk)
                    facts_read = extract(p)
                    bom_read = bom(facts_read, p)
                    if facts_read.read_level < 2:
                        st.info(f"已完成 Level {facts_read.read_level} 读取：识别到 {len(bom_read)} 行 BOM、{len(facts_read.title)} 个标题栏字段。"
                                "本图属于外部装配/多零件格式，当前不做尺寸判定。")
                        with st.expander(f"读取结果（Level {facts_read.read_level}）", expanded=True):
                            if facts_read.title:
                                st.dataframe([{"字段": k, "读取值": v} for k, v in facts_read.title.items()],
                                             use_container_width=True, hide_index=True)
                            if bom_read:
                                st.dataframe(bom_read, use_container_width=True, hide_index=True)
                            unit_note = "单位未知，请确认，未默认按毫米解释。" if not facts_read.insunits else ""
                            st.caption(f"单位：{facts_read.unit_name}（INSUNITS={facts_read.insunits}）；{unit_note}图层：{'、'.join(facts_read.layers)}")
                            st.caption(f"尺寸判定状态：{facts_read.assessment_reason()}。")
                        st.download_button("下载读取报告",
                                           data=external_read_report(up.name, facts_read, bom_read, gchk).encode("utf-8"),
                                           file_name=f"{up.name}-读取报告.md", mime="text/markdown",
                                           use_container_width=True, key="up_external_report")
                    warn_n = gs["检查项"] - gs["通过"]
                    head = "文件检查完成，尺寸未验收。"
                    if warn_n:
                        head += f"发现 {warn_n} 项提示。"
                    st.markdown(f'<div class="df-status"><span class="t">{head}</span></div>',
                                unsafe_allow_html=True)
                    with st.expander(f"文件检查（{gs['检查项']}）"):
                        st.dataframe([{"检查项": c.name, "要求": c.expected, "检测值": c.actual,
                                       "结果": "通过" if c.ok else "提示"} for c in gchk],
                                     use_container_width=True, hide_index=True)

                    if part2 is not None and do_audit and facts_read.read_level >= 2:
                        facts2 = facts_read
                        if not facts2.circles and not facts2.polylines:
                            st.error("未读取到可用于尺寸验收的圆或多段线。")
                        else:
                            m2 = Manifest.from_dict(spec2)
                            checks2 = audit(m2, facts2)
                            s2 = summary(checks2, facts2)
                            png2 = preview(p, outdir / "upload.png")
                            extra = [
                                f"文件由用户上传，SHA-256：{sha256(data)}",
                                "读到的图层：" + "、".join(list(facts2.layers)[:12]),
                                "只读取模型空间；嵌套块最多递归 4 层；不支持外部参照与三维实体。",
                            ]
                            r2 = {
                                "png": Path(png2).read_bytes(), "dxf": data, "summary": s2,
                                "checks": checks2, "bom_rows": bom(facts2, p),
                                "manifest": m2.dump(), "name": up.name.rsplit(".", 1)[0],
                                "n_circles": len(facts2.circles),
                                "n_polylines": len(facts2.polylines),
                                "n_texts": len(facts2.texts), "layers": list(facts2.layers),
                                "report": build_report(filename=up.name, dxf_bytes=data,
                                                       name=up.name, material=m2.material,
                                                       qty=m2.qty, part=m2.part,
                                                       checks=checks2, summary_=s2,
                                                       extra_lines=extra),
                            }
                            st.divider()
                            render_result(r2, "up", allow_dxf=False, meta=f"文件 {up.name}")
                except ManifestError as e:
                    st.error(f"请检查验收依据：{e}")
                except Exception as e:
                    st.error("无法解析 DXF，请检查文件是否有效。")
                    with st.expander("错误详情"):
                        st.code(f"{type(e).__name__}: {e}")
                finally:
                    shutil.rmtree(outdir, ignore_errors=True)

# ---------------------------------------------------------------- 需求与参数表
with tab_chat:
    ss = st.session_state
    ss.setdefault("chat_log", [])
    ss.setdefault("draft", {})
    ss.setdefault("confirm_snap", None)
    ss.setdefault("chat_run", None)
    ss.setdefault("ai_usage", None)
    if ss.ai_usage and ss.ai_usage.get("服务") != "DeepSeek":
        ss.ai_usage = None

    def _say(role: str, text: str) -> None:
        ss.chat_log.append((role, text))

    col_chat, col_chat_result = st.columns(LEFT_RIGHT, gap="large")

    with col_chat, st.container(border=not BEFORE_DESIGN, key="df_col_chat"):
        available_ai = ai_configs()
        modes = ["DeepSeek AI", "规则识别"]
        default_mode = 0 if available_ai["deepseek"].ready else 1
        if "intake_engine" in ss and ss.intake_engine not in modes:
            del ss["intake_engine"]
        engine = st.selectbox("需求识别方式", modes, index=default_mode, key="intake_engine")
        provider = "deepseek" if engine == "DeepSeek AI" else None
        ready = provider is None or available_ai[provider].ready
        if provider:
            if ready:
                st.caption(f"模型：{available_ai[provider].model}。发送后仅本条需求文字会提交给 {ai_intake.LABELS[provider]}；AI 提出的参数需要你确认。")
            else:
                st.info(f"{ai_intake.LABELS[provider]} 尚未配置，请由管理员在 Streamlit Cloud 的 Secrets 中添加 API 密钥和模型 ID。当前可选择「规则识别」。")
        else:
            st.caption("本地规则识别，不调用 AI 服务。")
        with st.form("chat_form", clear_on_submit=True):
            msg = st.text_input("底板需求", placeholder="描述尺寸、孔径、孔心距边、材料和数量", max_chars=ai_intake.MAX_TEXT)
            sent = st.form_submit_button("发送", type="primary", use_container_width=True, disabled=not ready)
        st.caption("当前仅支持四角等径通孔的安装底板。")
        with st.expander("查看示例"):
            st.caption("安装底板，长 200 毫米、宽 120 毫米、板厚 6 毫米，孔径 8 毫米，"
                       "孔心距边 15 毫米，Q235B，数量 2。")

        if sent and msg.strip():
            _say("user", msg.strip())
            fixed = intake.apply_unit_statement(ss.draft, msg)
            if fixed:
                ss.confirm_snap = None
                _say("system", "已统一换算为 mm。")
                st.rerun()
            try:
                if provider:
                    with st.spinner(f"{ai_intake.LABELS[provider]} 正在整理需求…"):
                        ai_result = ai_intake.parse_message(msg, available_ai[provider])
                    cand = ai_result.candidates
                    ss.ai_usage = {"服务": ai_intake.LABELS[provider], "模型": ai_result.model,
                                   **ai_result.usage, "费用估算": ai_result.cost}
                    _say("system", f"{ai_intake.LABELS[provider]} 已提取 {len(cand)} 项候选参数，请核对下方原文依据；缺失项不会自动补齐。")
                else:
                    cand = intake.parse_plate_message(msg)
                    ss.ai_usage = None
            except intake.UnsupportedError:
                _say("system", "当前仅支持四角等径通孔的安装底板。")
            except intake.IntakeError as e:
                _say("system", f"未识别出参数：{e}")
            else:
                draft, conf, revs = intake.merge(ss.draft, cand)
                ss.draft = draft
                ss.confirm_snap = None
                for _f, _old, _new in revs:
                    _say("system", f"已更新{intake.LABEL[_f]}：{_old.value}{_old.unit} → "
                                   f"{_new.value}{_new.unit}。")
                if conf:
                    _say("system", "、".join(intake.LABEL[c] for c in conf) + " 不一致，请选择采用值。")

        with st.expander("导入 CSV 参数表"):
            with st.form("csv_form", clear_on_submit=True):
                up_csv = st.file_uploader("选择 CSV 文件", type=["csv"])
                with st.expander("CSV 格式"):
                    st.code(",".join(intake.CSV_COLS) + "\n250,100,6,10,20,Q235B,9,mm")
                if st.form_submit_button("导入参数"):
                    if up_csv is None:
                        st.warning("请先选择文件。")
                    else:
                        try:
                            cand = intake.parse_plate_csv(up_csv.getvalue())
                        except intake.IntakeError as e:
                            _say("system", f"参数表无法读取：{e}")
                        else:
                            draft, conf, revs = intake.merge(ss.draft, cand)
                            ss.draft = draft
                            ss.confirm_snap = None
                            for _f, _old, _new in revs:
                                _say("system", f"已更新{intake.LABEL[_f]}：{_old.value}{_old.unit} → "
                                               f"{_new.value}{_new.unit}。")
                            if conf:
                                _say("system", "、".join(intake.LABEL[c] for c in conf)
                                     + " 不一致，请选择采用值。")

        if ss.chat_log:
            for role, text in ss.chat_log[-10:]:
                with st.chat_message("user" if role == "user" else "assistant"):
                    st.markdown(text)
        if ss.ai_usage:
            render_usage(ss.ai_usage)

        if ss.draft:
            st.markdown("**待确认参数**")
            render_confirmation(ss.draft)

            conflicts = [f for f, c in ss.draft.items() if c.status == "conflict"]
            picks = {}
            if conflicts:
                st.markdown("**请选择采用值**")
                for f in conflicts:
                    opts = intake.conflict_options(ss.draft[f])
                    picks[f] = st.radio(intake.LABEL[f], opts, key=f"cf_{f}",
                                        horizontal=True, label_visibility="collapsed")
                if st.button("应用选择", key="cf_apply"):
                    for f, pick in picks.items():
                        opts = intake.conflict_options(ss.draft[f])
                        ss.draft[f] = intake.resolve_conflict(ss.draft[f], opts.index(pick))
                    ss.confirm_snap = None
                    st.rerun()

            miss = intake.missing(ss.draft)
            if miss and not conflicts:
                unitless = [f for f in miss
                            if ss.draft.get(f) is not None and ss.draft[f].status == "unit_missing"]
                others = [f for f in miss if f not in unitless]
                lines = []
                if unitless:
                    lines.append("请选择 " + "、".join(intake.LABEL[f] for f in unitless)
                                 + " 的单位。")
                for f in others:
                    lines.append(intake.question(f))
                st.caption("待补充：" + "；".join(lines))

            if not miss and not conflicts:
                try:
                    spec = intake.to_spec(ss.draft)
                    Manifest.from_dict(spec)
                except (intake.IntakeError, ManifestError) as error:
                    st.error(f"参数检查未通过：{error}。请补充或修改需求。")
                else:
                    _m = float(ss.draft["margin"].value)
                    st.caption(f"四角各一孔，孔心到相邻两边的距离均为 {_m:g} mm。")
                    if st.button("确认参数并生成验收", type="primary",
                                 use_container_width=True, key="chat_go"):
                        ss.confirm_snap = dict(spec)
                        ss.chat_run = run_generate(
                            spec, "不动它（正常出图）",
                            extra_lines=["需求依据：" + intake.source_digest(ss.draft)],
                        )

    with col_chat_result, st.container(border=not BEFORE_DESIGN, key="df_col_chat_result"):
        if ss.chat_run:
            if ss.confirm_snap is None:
                st.caption("需求已更新，当前图纸对应上一次确认参数。请重新核对参数后生成。")
            render_result(ss.chat_run, "chat", allow_dxf=True)
        else:
            _placeholder("说完需求、确认参数后，图纸与验收结果出现在这里。")

if showcase_enabled() and not BEFORE_DESIGN:
    render_gallery()

st.divider()
st.markdown(f'<div class="df-foot"><span><strong>DrawingForge.</strong> 精确，始于每个细节。</span>'
            f'<span>规则版本 {RULE_VERSION}</span></div>', unsafe_allow_html=True)
