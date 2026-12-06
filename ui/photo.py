"""Photo tracing UI. No secrets or model requests are sent to the browser."""
from __future__ import annotations

import hashlib
import io
import json

import streamlit as st
from PIL import Image

from forge import photo_cad, vision


def _switch_to_manual():
    st.session_state.generation_mode = "手动填写"


def _config():
    try:
        section = st.secrets.get("vision", {})
        return vision.VisionConfig(api_key=str(section.get("api_key", "")),
                                   base_url=str(section.get("base_url", "")),
                                   model=str(section.get("model", "")))
    except (FileNotFoundError, KeyError, st.errors.StreamlitSecretNotFoundError):
        return vision.VisionConfig()


def _empty_geometry_message(processed: bytes, config: vision.VisionConfig, fallback: str) -> str:
    try:
        multiple_views = vision.has_multiple_views(processed, config)
    except vision.VisionError:
        multiple_views = False
    if multiple_views:
        return ("这张图包含多个视图（主视/俯视/左视），请只截取其中一个视图再上传。"
                "可用截图工具框选单个视图，或在手机相册中裁剪后上传。")
    return fallback


def render_photo():
    st.subheader("照片生成（实验性）")
    config = _config()
    if not config.ready:
        st.info("视觉服务尚未配置。手动填写可直接生成当前支持的零件图。")
        st.button("改为手动填写", key="photo_manual_unconfigured", on_click=_switch_to_manual)
    left, right = st.columns([43, 57], gap="large")
    with left:
        upload = st.file_uploader("上传单个视图的照片；整张图纸请先截取一个视图", type=["png", "jpg", "jpeg", "webp"],
                                  max_upload_size=5, key="photo_upload")
        if upload is None:
            st.info("上传单视图或整张多视图图纸；系统尝试分离视图，选择其中一个核对并标定后生成 DXF。")
            return
        raw = upload.getvalue()
        image_hash = hashlib.sha256(raw).hexdigest()
        if st.session_state.get("photo_image_hash") != image_hash:
            st.session_state.photo_image_hash = image_hash
            st.session_state.pop("photo_geometry", None)
            st.session_state.pop("photo_result", None)
            st.session_state.pop("photo_error", None)
            st.session_state.pop("photo_views", None)
        angle = st.slider("摆正角度", -45.0, 45.0, 0.0, .5, key="photo_angle")
        try:
            processed = vision.preprocess(raw, angle)
        except vision.VisionError as error:
            st.warning(str(error))
            return
        st.image(processed, caption="去阴影 / 黑白化后", width="stretch")
        processed_hash = hashlib.sha256(processed).hexdigest()
        if st.button("识别外轮廓与孔", disabled=not config.ready, type="primary", key="photo_recognize"):
            with st.spinner("正在识别图形，多视图将分别描图…"):
                outcome = vision.recognize_views(processed, config)
            for key in ("photo_geometry", "photo_result", "photo_error", "photo_active_view",
                        "photo_vertices", "photo_holes", "photo_first", "photo_second", "photo_length", "photo_confirm", f"photo_view_choice_{processed_hash}"):
                st.session_state.pop(key, None)
            st.session_state.photo_views = outcome
            st.session_state.photo_views_key = processed_hash
            if outcome["error"]:
                st.session_state.photo_error = outcome["error"]
            st.rerun()
        outcome = st.session_state.get("photo_views")
        selected_view = None
        if outcome:
            if st.session_state.get("photo_views_key") != processed_hash:
                st.warning("照片处理角度已变化，请重新识别轮廓。")
                return
            views = outcome["views"]
            if views:
                if outcome["multiple"]:
                    st.markdown("**选择一个视图继续**")
                    selected = st.radio("图纸视图", range(len(views)),
                                        format_func=lambda i: f"视图 {i+1} · {'识别成功' if views[i]['geometry'] else '该视图识别失败'}",
                                        key=f"photo_view_choice_{processed_hash}")
                else:
                    selected = 0
                selected_view = views[selected]
                active = f"{processed_hash}:{selected}"
                if st.session_state.get("photo_active_view") != active:
                    for key in ("photo_geometry", "photo_result", "photo_vertices", "photo_holes",
                                "photo_first", "photo_second", "photo_length", "photo_confirm"):
                        st.session_state.pop(key, None)
                    st.session_state.photo_active_view = active
                    if selected_view["geometry"]:
                        st.session_state.photo_geometry = selected_view["geometry"]
                        st.session_state.photo_geometry_key = hashlib.sha256(selected_view["png"]).hexdigest()
                if outcome["multiple"]:
                    st.image(selected_view["png"], caption=f"视图 {selected+1} · 自动裁剪，请核对是否完整", width="stretch")
                    st.caption("各视图分别识别，不合并为三视图模型；切换视图需要重新核对标定。")
                if not selected_view["geometry"]:
                    st.warning("该视图识别失败，请选择其他视图或改为手动填写。")
                    if not st.session_state.get("photo_error"):
                        st.button("改为手动填写", key="photo_manual_view_error", on_click=_switch_to_manual)
            if selected_view:
                processed = selected_view["png"]
        if st.session_state.get("photo_error"):
            st.warning(st.session_state.photo_error)
            st.button("改为手动填写", key="photo_manual_error", on_click=_switch_to_manual)
        geometry = st.session_state.get("photo_geometry")
        if not geometry:
            return
        if st.session_state.get("photo_geometry_key") != hashlib.sha256(processed).hexdigest():
            st.warning("照片处理角度已变化，请重新识别轮廓。")
            return
        st.image(vision.overlay(processed, geometry), caption="红线为外轮廓，青线为孔；点号用于标定", width="stretch")
        st.caption("模型给出的坐标只是一份候选描图，请核对所有轮廓点和孔。")
        vertices = st.data_editor([{"x": p[0], "y": p[1]} for p in geometry["outline"]],
                                  num_rows="dynamic", width="stretch", key="photo_vertices")
        holes = st.data_editor(geometry["holes"], num_rows="dynamic", width="stretch", key="photo_holes")
        if st.button("应用坐标修改", key="photo_apply"):
            try:
                edited = vision.validate_geometry({"outline": [[float(p["x"]), float(p["y"])] for p in vertices],
                                                    "holes": [{k: float(h[k]) for k in ("x", "y", "r")} for h in holes]})
            except (vision.VisionError, KeyError, TypeError, ValueError) as error:
                st.warning(f"坐标无法应用：{error}")
            else:
                st.session_state.photo_geometry = edited
                st.session_state.pop("photo_result", None)
                st.rerun()
        count = len(geometry["outline"])
        a, b = st.columns(2)
        first = a.selectbox("已知尺寸起点", list(range(count)), format_func=lambda i: f"点 {i+1}", key="photo_first")
        second = b.selectbox("已知尺寸终点", list(range(count)), index=min(1, count-1),
                             format_func=lambda i: f"点 {i+1}", key="photo_second")
        length = st.number_input("两点实际距离（mm）", min_value=0.01, value=100.0, key="photo_length")
        calibrated = None
        try:
            with Image.open(io.BytesIO(processed)) as image:
                ratio = image.height / image.width
            calibrated = photo_cad.calibrate(geometry, first, second, length, ratio)
        except photo_cad.PhotoCadError as error:
            st.info(str(error))
        if calibrated:
            st.markdown("**可编辑确认单**")
            st.dataframe([{"项目": "标定长度", "值": f"{length:g} mm", "来源": "用户确认"},
                          {"项目": "外轮廓顶点", "值": str(len(geometry["outline"])), "来源": "视觉候选 / 人工核对"},
                          {"项目": "圆孔", "值": str(len(geometry["holes"])), "来源": "视觉候选 / 人工核对"}],
                         hide_index=True, width="stretch")
            st.caption("坐标可在上表修改；毫米比例仅由已知尺寸标定。照片其余真实尺寸没有独立依据。")
            confirmed = st.checkbox("我已核对单视图轮廓、全部孔和标定尺寸", key="photo_confirm")
            if st.button("确认并生成 DXF", disabled=not confirmed, type="primary", key="photo_generate"):
                try:
                    result = photo_cad.generate_and_check(calibrated)
                except (photo_cad.PhotoCadError, ValueError, OSError):
                    st.warning("生成或独立回读未完成，请检查轮廓坐标后重试。")
                else:
                    snapshot = {"image_sha256": image_hash, "view_box": selected_view["box"] if selected_view else None,
                                "view_sha256": hashlib.sha256(processed).hexdigest(), "geometry": geometry, "calibrated": calibrated,
                                "confirmed": True}
                    result["confirmation"] = snapshot
                    result["snapshot_sha256"] = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
                    st.session_state.photo_result = result
                    st.rerun()
    with right:
        result = st.session_state.get("photo_result")
        if not result:
            st.info("确认轮廓、孔与已知尺寸后，这里显示 DXF 预览和独立回读结果。")
            return
        current = {"image_sha256": image_hash, "view_box": selected_view["box"] if selected_view else None,
                   "view_sha256": hashlib.sha256(processed).hexdigest(), "geometry": geometry, "calibrated": calibrated, "confirmed": True}
        digest = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest() if calibrated else ""
        if digest != result["snapshot_sha256"]:
            st.warning("输入已变化，当前图纸对应上一次确认。请重新确认生成。")
        st.subheader(result["status"])
        st.caption("仅核对标定后的 DXF 结构和坐标；无法证明照片轮廓与其他真实尺寸准确。")
        st.image(result["png"], width="stretch")
        st.dataframe([{"检查项": name, "结果": "通过" if ok else "未通过"} for name, ok in result["checks"]],
                     hide_index=True, width="stretch")
        st.download_button("下载可编辑 DXF", result["dxf"], file_name="photo-trace.dxf",
                           mime="application/dxf", width="stretch", disabled=digest != result["snapshot_sha256"])
        st.download_button("下载回读报告", result["report"].encode(), file_name="photo-trace-report.md",
                           mime="text/markdown", width="stretch")
