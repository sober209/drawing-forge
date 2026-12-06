"""Conversation-first requirement UI; the domain owns facts and confirmation rules."""
from __future__ import annotations

import json

import streamlit as st

from forge import ai_intake, conversation_ai, intake, workbench
from ui import ai_settings
from ui.ai_review import render_confirmation, render_usage


def render_workbench(generate, render_result, placeholder):
    ss = st.session_state
    if "workbench" not in ss:
        ss.workbench = workbench.new_workspace()
    state = ss.workbench
    left, right = st.columns([43, 57], gap="large")
    with left, st.container(border=True, key="df_workbench_chat"):
        st.subheader("上传草图，商量后生成 CAD")
        st.caption("上传草图 → 补充并确认尺寸 → 生成 DXF → 独立回读")
        with st.container(key="wb_sketch_upload"):
            st.markdown("**上传草图**")
            st.caption("图片用于参考，暂不自动识别图中尺寸。请在下方对话补充准确尺寸。")
            upload = st.file_uploader("上传手写或草图照片", type=["jpg", "jpeg", "png", "webp"],
                                      max_upload_size=5,
                                      key=f"wb_image_{state['session_id']}")
            if st.button("使用这张草图", key="wb_attach", disabled=upload is None):
                try:
                    workbench.add_attachment(state, upload.getvalue(), upload.name)
                except (intake.IntakeError, ValueError) as error:
                    st.error(str(error))
                else:
                    ss.wb_notice = "图片已绑定本次会话，仅作参考。"
                    st.rerun()
            for attachment in state["attachments"]:
                st.image(attachment["data"], caption=attachment["name"], width=240)
                st.caption(f"参考文件 SHA-256：{attachment['sha256'][:16]}…")
                if st.button("移除此参考图", key=f"wb_remove_{attachment['id']}"):
                    workbench.remove_attachment(state, attachment["id"])
                    st.rerun()
        config = ai_settings.configs()["deepseek"]
        engine = st.selectbox("商量方式", ["DeepSeek 多轮商量", "本地规则整理"],
                              index=0 if config.ready else 1, key="wb_engine")
        use_ai = engine == "DeepSeek 多轮商量"
        if use_ai:
            st.caption(f"模型：{config.model}。仅点击发送时提交本会话历史文字与候选参数；图片不发送。")
            if not config.ready:
                st.info("尚未配置 DeepSeek，可先选择本地规则整理。")
        else:
            st.caption("不调用模型。可分多次描述；自由表达理解范围有限，未理解内容会留待确认。")


        if ss.get("wb_notice"):
            st.caption(ss.pop("wb_notice"))

        if state["messages"]:
            with st.container(height=340):
                for message in state["messages"]:
                    with st.chat_message("user" if message["role"] == "user" else "assistant"):
                        if message["id"].startswith("ai-"):
                            st.caption("DeepSeek 需求理解")
                        st.markdown(message["text"])
        else:
            st.markdown("可以先说：**我想做一块安装底板，四角各一个等径通孔，长度 200 毫米，其他尺寸我们逐步确认。**")
        with st.form("wb_message", clear_on_submit=True):
            text = st.text_area("说说你的需求或补充", max_chars=4000, height=110,
                                placeholder="也可以修改已有尺寸、询问缺什么，不需要写 JSON。", key="wb_text")
            sent = st.form_submit_button("发送到工作台", type="primary", width="stretch",
                                         disabled=use_ai and not config.ready)
        if sent and text.strip():
            result = None
            failure = None
            if use_ai:
                try:
                    with st.spinner("正在结合前文整理…"):
                        result = conversation_ai.parse_turn(text.strip(), config, state["messages"],
                                                            state["draft"], state.get("asked"), state["issues"])
                except intake.IntakeError as error:
                    failure = str(error)
            try:
                workbench.submit(state, text.strip(), candidates=result.candidates if result else None,
                                 error=failure, pending=result.pending if result else None)
            except (intake.IntakeError, ValueError) as error:
                st.error(str(error))
            else:
                if result:
                    # Keep the deterministic next question last, so short answers bind to it.
                    state["messages"].insert(len(state["messages"]) - 1,
                                             {"role": "assistant", "text": result.reply,
                                              "id": f"ai-{state['revision']}"})
                    ss.wb_usage = {"服务": "DeepSeek", "模型": result.model,
                                   **result.usage, "费用估算": result.cost}
                else:
                    ss.wb_usage = None
                if failure:
                    ss.wb_notice = failure
                st.rerun()
        if ss.get("wb_usage"):
            render_usage(ss.wb_usage)

        st.markdown("**当前需求**")
        missing = intake.missing(state["draft"])
        st.caption(f"已知 {len(intake.FIELDS) - len(missing)} / {len(intake.FIELDS)} 项参数 · "
                   f"需求修订 {state['revision']} · 孔布局：{'已明确四角等径通孔' if state['layout'] else '待明确'}")
        known = [f"{intake.LABEL[name]} {c.value} {c.unit}" for name, c in state["draft"].items()
                 if c.status == "ok"]
        if known:
            st.write(" · ".join(known))
        with st.expander("核对参数与逐条原文依据"):
            render_confirmation(state["draft"])
            if state["layout"]:
                st.write("孔布局依据：", state["layout"])

        with st.expander("编辑确认单"):
            rows = [{"参数": intake.LABEL[field], "值": str(state["draft"][field].value)
                     if field in state["draft"] and state["draft"][field].status == "ok" else "",
                     "单位": "" if field in ("qty", "material") else "mm",
                     "来源": state["draft"][field].source if field in state["draft"] else "待填写"}
                    for field in intake.FIELDS]
            edited = st.data_editor(rows, disabled=["参数", "单位", "来源"], hide_index=True,
                                    width="stretch", key=f"wb_sheet_{state['revision']}")
            if st.button("应用确认单修改", key="wb_apply_sheet"):
                try:
                    changes = [(field, edited[i]["值"]) for i, field in enumerate(intake.FIELDS)
                               if str(edited[i]["值"]).strip() and str(edited[i]["值"]).strip() != rows[i]["值"]]
                    for field, value in changes:
                        workbench.edit_field(state, field, value)
                except (intake.IntakeError, ValueError, TypeError) as error:
                    st.warning(str(error))
                else:
                    st.rerun()

        for field, options in list(state["conflicts"].items()):
            st.warning(f"{intake.LABEL[field]}存在冲突，请选择实际采用值。")
            choice = st.radio(f"采用哪个{intake.LABEL[field]}", range(len(options)), index=None,
                              format_func=lambda i, opts=options: f"{opts[i].value} {opts[i].unit} · {opts[i].raw}",
                              key=f"wb_conflict_{field}_{state['revision']}")
            if st.button("确认此项选择", key=f"wb_pick_{field}", disabled=choice is None):
                workbench.resolve_conflict(state, field, choice)
                st.rerun()
        open_issues = [issue for issue in state["issues"] if issue["status"] == "open"]
        if open_issues:
            st.markdown("**尚未落实的要求**")
        for issue in open_issues:
            st.warning(issue["text"])
            st.caption(f"原文：{issue['evidence']}")
            with st.expander("这项不再需要？明确撤回"):
                reason = st.text_input("撤回原因", key=f"wb_reason_{issue['id']}",
                                       placeholder="例如：本版不制作长槽，后续另行设计")
                if st.button("撤回此项要求", key=f"wb_withdraw_{issue['id']}", disabled=not reason.strip()):
                    workbench.withdraw_issue(state, issue["id"], reason.strip())
                    st.rerun()

        problems = workbench.blockers(state)
        if problems:
            st.info("待确认：" + "；".join(problems))
        else:
            st.success("参数齐全，可核对后生成。仍仅覆盖当前支持范围。")
        st.caption("本阶段出图：矩形安装底板、四角等径通孔。长槽、其他孔阵列和自由轮廓仍待实现；不会自动忽略。")
        image_ack = not state["attachments"]
        if state["attachments"]:
            image_ack = st.checkbox("我确认文字参数已完整描述本版形状，图片仅供参考", key=f"wb_image_ack_{state['revision']}")
        confirmed = st.checkbox("我已逐项核对参数、孔布局与原文依据，按本版需求生成并独立回读",
                                key=f"wb_confirm_{state['revision']}")
        if st.button("确认本版需求并生成", type="primary", width="stretch", key="wb_generate",
                     disabled=bool(problems) or not confirmed or not image_ack or len(state["versions"]) >= 8):
            try:
                confirmation = workbench.make_confirmation(state, image_ack=image_ack)
                with st.status("准备生成图纸…", expanded=True) as status:
                    def stage(label):
                        status.update(label=label)
                        st.write(label)
                    result = generate(confirmation["spec"],
                                      extra_lines=[f"需求确认快照 SHA-256：{confirmation['snapshot_sha256']}",
                                                   f"需求修订：{confirmation['revision']}"], on_stage=stage)
                    version = workbench.record_version(state, confirmation, result)
                    status.update(label=f"{version['id']} 已生成并完成独立回读", state="complete", expanded=False)
                ss.wb_selected_version = version["id"]
                st.rerun()
            except Exception:
                st.error("本版生成或独立回读未完成，未保存新版本。已有版本保留；请检查参数后重试。")
        if len(state["versions"]) >= 8:
            st.caption("本会话已保存 8 版，请先下载归档，再开启新会话。")
        with st.popover("⋯"):
            st.caption("会话仅在当前连接中保留。需要留存时，请下载版本归档。")
            if st.button("开启新会话", key="wb_reset"):
                ss.workbench = workbench.new_workspace()
                ss.wb_usage = None
                ss.pop("wb_selected_version", None)
                st.rerun()

    with right, st.container(border=True, key="df_workbench_preview"):
        st.subheader("图纸与独立回读")
        if not state["versions"]:
            placeholder("需求确认后，真实图纸预览、验收覆盖项和版本归档出现在这里。")
            st.caption("状态：商量需求 → 核对确认 → 参数出图 → 独立回读 → 版本归档。未确认不会生成。")
        else:
            options = [v["id"] for v in state["versions"]]
            if ss.get("wb_selected_version") not in options:
                ss.wb_selected_version = options[-1]
            selected = st.selectbox("图纸版本", options, key="wb_selected_version")
            version = next(v for v in state["versions"] if v["id"] == selected)
            if version["revision"] != state["revision"]:
                st.warning(f"{selected} 已过期：对应需求修订 {version['revision']}，当前为 {state['revision']}。请重新确认生成。")
            else:
                st.caption(f"{selected} 对应当前已确认需求 · 修订 {version['revision']}")
            render_result(version["result"], f"wb_{selected}")
            st.download_button("下载本版完整归档", workbench.archive_bytes(version),
                               file_name=f"DrawingForge-{selected}.zip", mime="application/zip", key=f"wb_zip_{selected}",
                               width="stretch")
            with st.expander("本版确认快照与绑定证据"):
                st.json(json.dumps(version["confirmation"], ensure_ascii=False, indent=2))
                st.caption(f"图纸 SHA-256：{version['dxf_sha256']}")
