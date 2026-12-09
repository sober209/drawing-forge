"""DrawingForge 图纸验收台：独立回读验收与可交互设计展示。"""
from __future__ import annotations

import shutil
import time
from datetime import date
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
from forge.delivery import decision, batch_rows, batch_csv
from forge.pdf_report import build_pdf
from forge.schema import Manifest, ManifestError
from cli import tamper, shift_holes
from ui.presentation import render_shell, render_gallery, showcase_enabled
from ui.ai_settings import configs as ai_configs
from ui.ai_review import render_confirmation, render_usage
from ui.workbench import render_workbench
from ui.photo import render_photo

st.set_page_config(page_title="DrawingForge · 图纸验收台", page_icon=":material/design_services:",
                   layout="wide", initial_sidebar_state="collapsed")

BEFORE_DESIGN = render_shell()


def verdict_text(s):
    """与检查范围一致的说法：只对已覆盖项下结论。"""
    if s["硬性错误"]:
        return "fail", f"检查未通过：{s['硬性错误']} 项硬性错误", "先处理异常项，再重新验收"
    warn = s["检查项"] - s["通过"]
    if warn:
        return "warn", f"存在 {warn} 项提示，未发现硬性错误", "提示项可能影响后续加工或归档，建议逐条确认"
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
    conclusion = r.get("delivery_decision") or decision(r["checks"], r.get("facts"))
    st.subheader(conclusion.verdict)
    if conclusion.issues:
        st.markdown("**优先处理的问题**")
        for issue in conclusion.issues:
            st.write(f"- {issue}")
    st.caption(f"建议动作：{conclusion.action}")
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
    st.download_button("下载验收报告 PDF", data=build_pdf(
        number=r.get("report_number", f"DF-{date.today():%Y%m%d}-001"),
        filename=r.get("filename", f"{r['name']}.dxf"), dxf_bytes=r["dxf"],
        verdict=conclusion.verdict, checks=r.get("pdf_checks", r["checks"])),
        file_name=f"{r.get('report_number', f'DF-{date.today():%Y%m%d}-001')}.pdf",
        mime="application/pdf", key=f"{key_prefix}_pdf")


def run_generate(spec: dict, mode: str = "不动它（正常出图）",
                 extra_lines: list[str] | None = None, on_stage=None) -> dict:
    if on_stage:
        on_stage("校验用户确认参数…")
    m = Manifest.from_dict(spec)
    outdir = Path(tempfile.mkdtemp(prefix="df_"))
    try:
        if on_stage:
            on_stage("按确认参数生成 DXF…")
        dxf = build(m, outdir / "part.dxf")
        if mode == "删掉一个孔":
            tamper(dxf)
        elif mode.startswith("整组孔"):
            shift_holes(dxf, 3.0)
        if on_stage:
            on_stage("渲染真实 DXF 预览…")
        png = preview(dxf, outdir / "part.png")
        if on_stage:
            on_stage("由独立读图程序提取图元并逐项验收…")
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
            "facts": facts,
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
        st.markdown('<div class="df-workspace-intro">选择「出图」描述需求、上传单视图照片或手动填写；已有 DXF 在「验图」读取与检查。</div>', unsafe_allow_html=True)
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

tab_gen, tab_upload = st.tabs(["出图", "验图"])
tab_chat = tab_gen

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
    generation_mode = st.radio("出图方式", ["模型出图", "手动填写"], horizontal=True,
                               key="generation_mode")
    if generation_mode == "手动填写":
        col_form, col_result = st.columns(LEFT_RIGHT, gap="large")

        with col_form, st.container(border=not BEFORE_DESIGN, key="df_col_form"):
            part, spec = param_form(prefix="gen")
            st.markdown("**可编辑确认单**")
            st.caption("上方参数可直接修改；核对后再确认生成。")
            st.dataframe([{"参数": k, "值": str(v)} for k, v in spec.items()
                          if k != "holes"], hide_index=True, width="stretch")
            with st.expander("演示：把图改坏，看能不能抓到"):
                mode = st.radio("破坏方式", ["不动它（正常出图）", "删掉一个孔", "整组孔偏移 3 mm"],
                                horizontal=True, label_visibility="collapsed", key="gen_mode")
            current_confirmation = {"spec": spec, "mode": mode}
            if st.session_state.get("manual_confirmation_input") != current_confirmation:
                st.session_state.manual_confirm = False
                st.session_state.manual_confirmation_input = current_confirmation
            confirmed = st.checkbox("我已核对以上参数，按本版需求生成并独立回读", key="manual_confirm")
            go = st.button("确认并生成", type="primary", use_container_width=True, disabled=not confirmed)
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
                _placeholder("核对左侧参数后点「确认并生成」，图纸与验收结果出现在这里。")
            else:
                if st.session_state.get("run_spec") != dict(spec):
                    st.warning("参数已更新，当前结果对应上次确认；请重新生成。")
                render_result(r, "gen", allow_dxf=st.session_state.get("run_spec") == dict(spec))

# ---------------------------------------------------------------- 上传 DXF
def inspect_upload(filename: str, data: bytes, spec: dict | None, number: str) -> dict:
    started = time.perf_counter()
    result = {"filename": filename, "dxf": data, "report_number": number,
              "checks": [], "general_checks": [], "hard_count": 0, "warning_count": 0}
    outdir = Path(tempfile.mkdtemp(prefix="dfup_"))
    try:
        p = outdir / "upload.dxf"
        p.write_bytes(data)
        gchk = general.inspect(p)
        facts = extract(p)
        result.update(general_checks=gchk, facts=facts, bom_rows=bom(facts, p))
        if spec is not None and facts.read_level >= 2:
            manifest = Manifest.from_dict(spec)
            checks = audit(manifest, facts)
            result["checks"] = checks
            result["audit_result"] = {
                "png": Path(preview(p, outdir / "upload.png")).read_bytes(),
                "dxf": data, "summary": summary(checks, facts), "checks": checks,
                "bom_rows": result["bom_rows"], "manifest": manifest.dump(),
                "name": filename.rsplit(".", 1)[0], "filename": filename,
                "facts": facts, "report_number": number,
                "n_circles": len(facts.circles), "n_polylines": len(facts.polylines),
                "n_texts": len(facts.texts), "layers": list(facts.layers),
                "report": build_report(filename=filename, dxf_bytes=data,
                                       name=filename, material=manifest.material,
                                       qty=manifest.qty, part=manifest.part,
                                       checks=checks, summary_=summary(checks, facts),
                                       extra_lines=["文件由用户上传，SHA-256：" + sha256(data),
                                                    "读到的图层：" + "、".join(list(facts.layers)[:12]),
                                                    "只读取模型空间；嵌套块最多递归 4 层；不支持外部参照与三维实体。"]),
            }
        all_checks = result["checks"] + gchk
        missing = (facts.assessment_reason() if facts.read_level < 2 else "已确认的验收依据")
        result["decision"] = decision(all_checks, facts) if result["checks"] else decision(missing=missing)
        result["hard_count"] = sum(not c.ok and c.severity == "hard" for c in all_checks)
        result["warning_count"] = sum(not c.ok and c.severity != "hard" for c in all_checks)
        if result.get("audit_result"):
            result["audit_result"]["delivery_decision"] = result["decision"]
            result["audit_result"]["pdf_checks"] = all_checks
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        result["decision"] = decision(missing="有效 DXF 文件")
    finally:
        result["elapsed"] = time.perf_counter() - started
        shutil.rmtree(outdir, ignore_errors=True)
    return result


with tab_upload:
    col_in, col_out = st.columns(LEFT_RIGHT, gap="large")
    with col_in, st.container(border=not BEFORE_DESIGN, key="df_col_in"):
        uploads = st.file_uploader("上传 DXF", type=["dxf"], accept_multiple_files=True,
                                   max_upload_size=8, key="batch_uploads")
        st.caption("一次最多 20 个 DXF；单个最大 8 MB")
        st.divider()
        st.markdown("**尺寸验收**")
        st.caption("同一批图使用下方已确认参数；不同零件或尺寸请分批验收。")
        part2, spec2 = param_form(prefix="up", ask_first=True)
        do_audit = st.button("开始尺寸验收", type="primary", use_container_width=True,
                             disabled=not uploads or part2 is None)
    with col_out, st.container(border=not BEFORE_DESIGN, key="df_col_out"):
        if not uploads:
            _placeholder("上传 DXF 后，这里先做文件检查；填好验收依据再做尺寸验收。")
        elif len(uploads) > 20:
            st.error("一次最多上传 20 个 DXF，请分批验收。")
        else:
            files = [(up.name, up.getvalue()) for up in uploads]
            oversize = [name for name, data in files if len(data) > 8 * 1024 * 1024]
            if oversize:
                st.error("文件超过 8 MB：" + "、".join(oversize))
            else:
                signature = tuple((name, sha256(data)) for name, data in files)
                if do_audit:
                    try:
                        Manifest.from_dict(spec2)
                    except ManifestError as error:
                        st.error(f"请检查验收依据：{error}")
                    else:
                        st.session_state["batch_audit_signature"] = (signature, repr(spec2))
                audit_ready = (part2 is not None and
                               st.session_state.get("batch_audit_signature") == (signature, repr(spec2)))
                cache_key = (signature, repr(spec2) if audit_ready else None)
                if st.session_state.get("batch_cache_key") != cache_key:
                    st.session_state["batch_results"] = [
                        inspect_upload(name, data, spec2 if audit_ready else None,
                                       f"DF-{date.today():%Y%m%d}-{i:03d}")
                        for i, (name, data) in enumerate(files, 1)]
                    st.session_state["batch_cache_key"] = cache_key
                results = st.session_state["batch_results"]
                st.subheader("批量验收汇总")
                st.dataframe(batch_rows(results), hide_index=True, width="stretch")
                st.download_button("下载汇总 CSV", batch_csv(results),
                                   file_name=f"DF-{date.today():%Y%m%d}-汇总.csv",
                                   mime="text/csv", key="batch_csv")
                selected = st.selectbox("查看图纸明细", range(len(results)),
                                        format_func=lambda i: f"{i + 1}. {results[i]['filename']}")
                item = results[selected]
                if not item.get("audit_result"):
                    st.subheader(item["decision"].verdict)
                    for issue in item["decision"].issues:
                        st.write(f"- {issue}")
                    st.caption(f"建议动作：{item['decision'].action}")
                if item.get("error"):
                    st.error("无法解析 DXF，请检查文件是否有效。")
                    with st.expander("错误详情"):
                        st.code(item["error"])
                else:
                    facts = item["facts"]
                    if facts.read_level < 2:
                        st.info(f"已完成 Level {facts.read_level} 读取：识别到 {len(item['bom_rows'])} 行 BOM、{len(facts.title)} 个标题栏字段。本图当前不做尺寸判定。")
                        with st.expander(f"读取结果（Level {facts.read_level}）", expanded=True):
                            if facts.title:
                                st.dataframe([{"字段": k, "读取值": v} for k, v in facts.title.items()], hide_index=True)
                            if item["bom_rows"]:
                                st.dataframe(item["bom_rows"], hide_index=True)
                            st.caption(f"单位：{facts.unit_name}（INSUNITS={facts.insunits}）；图层：{'、'.join(facts.layers)}")
                            st.caption(f"尺寸判定状态：{facts.assessment_reason()}。")
                    with st.expander(f"文件检查（{len(item['general_checks'])}）"):
                        st.dataframe([{"检查项": c.name, "要求": c.expected, "检测值": c.actual,
                                       "结果": "通过" if c.ok else "提示"}
                                      for c in item["general_checks"]], hide_index=True)
                    if item.get("audit_result"):
                        render_result(item["audit_result"], f"up_{selected}", allow_dxf=False,
                                      meta=f"文件 {item['filename']}")
                    else:
                        st.download_button("下载读取报告",
                                           external_read_report(item["filename"], facts, item["bom_rows"], item["general_checks"]).encode("utf-8"),
                                           file_name=f"{item['filename']}-读取报告.md", mime="text/markdown",
                                           key=f"up_external_report_{selected}")
                        st.download_button("下载验收报告 PDF", build_pdf(
                            number=item["report_number"], filename=item["filename"],
                            dxf_bytes=item["dxf"], verdict=item["decision"].verdict,
                            checks=item["general_checks"], missing=item["decision"].verdict),
                            file_name=f"{item['report_number']}.pdf", mime="application/pdf",
                            key=f"up_pdf_{selected}")

# ---------------------------------------------------------------- 模型出图
if generation_mode == "模型出图":
    with tab_chat:
        model_source = st.radio("模型出图方式", ["描述生成", "照片生成"], horizontal=True,
                                format_func=lambda value: "照片生成（实验性）" if value == "照片生成" else value,
                                key="model_source")
        if model_source == "描述生成":
            render_workbench(run_generate, render_result, _placeholder)
        else:
            render_photo()
if showcase_enabled() and not BEFORE_DESIGN:
    render_gallery()

st.divider()
st.markdown(f'<div class="df-foot"><span><strong>DrawingForge.</strong> 精确，始于每个细节。</span>'
            f'<span>规则版本 {RULE_VERSION}</span></div>', unsafe_allow_html=True)
