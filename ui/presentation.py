"""DrawingForge 的界面组件；不参与图纸生成或验收判定。"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import streamlit as st
import streamlit.components.v2 as components

ROOT = Path(__file__).resolve().parent
PART_NAMES = {"flange": "法兰", "plate": "安装底板", "bracket": "L 形支架"}


def showcase_enabled() -> bool:
    return st.query_params.get("showcase") == "1"


def _reset_appearance():
    st.session_state.update(ui_appearance="跟随系统", ui_accent="蓝色",
                            ui_font="标准字体", ui_size="标准", ui_solid=False)


def _render_settings():
    """原生侧边栏控件保存本次会话的整站外观偏好。"""
    with st.sidebar:
        st.header("设置")
        st.caption("调整外观，让图纸工作更舒适。")
        appearance = st.radio("外观模式", ["跟随系统", "浅色", "深色"], key="ui_appearance")
        accent = st.selectbox("主题色", ["蓝色", "靛蓝", "青绿"], key="ui_accent")
        font = st.selectbox("字体", ["标准字体", "工程字体"], key="ui_font")
        if font == "工程字体":
            st.caption("数字与英文使用等宽字体，中文使用内置字体。")
        size = st.selectbox("字号", ["标准", "较大", "大"], key="ui_size")
        solid = st.toggle("减少透明效果", key="ui_solid")
        st.button("恢复默认外观", key="ui_reset", on_click=_reset_appearance,
                  use_container_width=True)
        st.divider()
        st.caption("外观设置在本次会话中保留。")
        from .ai_settings import configs
        st.subheader("AI 服务")
        for provider, config in configs().items():
            label = "DeepSeek" if provider == "deepseek" else "OpenAI"
            st.caption(f"{label}：{'已配置' if config.ready else '待配置 API 密钥与模型'}")
        st.caption("在「需求与参数表」选择服务。API 按调用计费，密钥由网站管理员在服务端配置。")
    return {
        "appearance": {"跟随系统": "system", "浅色": "light", "深色": "dark"}[appearance],
        "accent": {"蓝色": "blue", "靛蓝": "indigo", "青绿": "teal"}[accent],
        "font": "mono" if font == "工程字体" else "standard",
        "scale": {"标准": 1, "较大": 1.125, "大": 1.25}[size],
        "solid": solid,
    }


@st.cache_resource(max_entries=2)
def _components(version):
    css = (ROOT / "showcase.css").read_text(encoding="utf-8")
    js = (ROOT / "showcase.js").read_text(encoding="utf-8")
    shell_html = (ROOT / "showcase.html").read_text(encoding="utf-8")
    gallery_html = (ROOT / "gallery.html").read_text(encoding="utf-8")
    digest = hashlib.sha256((css + js + shell_html + gallery_html).encode()).hexdigest()[:10]
    # Component definitions are keyed by name in Streamlit's asset registry.
    # A content suffix also makes changed JS/CSS refresh during development.
    shell = components.component(f"drawingforge.shell_{digest}", html=shell_html, css=css, js=js)
    gallery = components.component(f"drawingforge.gallery_{digest}", html=gallery_html, css=css, js=js)
    return shell, gallery


def _current_components():
    version = tuple((ROOT / name).stat().st_mtime_ns for name in ("showcase.css", "showcase.js", "showcase.html", "gallery.html"))
    return _components(version)


@st.cache_data
def _examples():
    sources = {"flange": "flange_160.json", "plate": "plate_200x120.json", "bracket": "bracket_120x80.json"}
    examples = {part: json.loads((ROOT.parent / "examples" / filename).read_text(encoding="utf-8")) for part, filename in sources.items()}
    return examples, sources


def _change_mode():
    st.session_state["design_mode"] = st.session_state["forge_shell"].mode


def _choose_template():
    part = st.session_state["forge_shell"].template
    if part in PART_NAMES:
        st.session_state["gen_part"] = PART_NAMES[part]


def render_shell() -> bool:
    """返回是否显示原始界面。两个模式共享同一套业务控件和会话结果。"""
    settings = _render_settings()
    before = showcase_enabled() and st.session_state.get("design_mode", "after") == "before"
    base_css = (ROOT / "app.css").read_text(encoding="utf-8")
    if before:
        # Keep the shell tokens, but restore the original workbench CSS exactly.
        base_css = base_css.split(':root[data-forge-theme="dark"]', 1)[0]
        base_css += "\n" + (ROOT / "legacy.css").read_text(encoding="utf-8")
        base_css += '\n[data-testid="stHeader"]{display:none!important;pointer-events:none!important}[data-testid="stToolbar"]{display:none}.block-container{padding-top:0}'
    font = base64.b64encode((ROOT.parent / "assets" / "ForgeUI-CN.woff").read_bytes()).decode("ascii")
    st.markdown(f'<style>@font-face{{font-family:"Forge CJK";src:url(data:font/woff;base64,{font}) format("woff");font-weight:400;font-display:swap;}}{base_css}</style>', unsafe_allow_html=True)
    shell, _ = _current_components()
    examples, sources = _examples()
    selected = next((key for key, name in PART_NAMES.items() if name == st.session_state.get("gen_part")), "flange")
    shell(key="forge_shell", data={"mode": "before" if before else "after", "part": selected, "examples": examples, "sources": sources, "showcase": showcase_enabled(), "settings": settings}, on_mode_change=_change_mode, on_template_change=_choose_template)
    return before


def render_gallery():
    st.markdown('<div id="design-system"></div>', unsafe_allow_html=True)
    _, gallery = _current_components()
    gallery(key="forge_gallery", data={})
