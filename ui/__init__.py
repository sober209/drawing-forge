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
    before = st.session_state.get("design_mode", "after") == "before"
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
    shell(key="forge_shell", data={"mode": "before" if before else "after", "part": selected, "examples": examples, "sources": sources}, on_mode_change=_change_mode, on_template_change=_choose_template)
    return before


def render_gallery():
    st.markdown('<div id="design-system"></div>', unsafe_allow_html=True)
    _, gallery = _current_components()
    gallery(key="forge_gallery", data={})
