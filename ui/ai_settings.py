"""仅从服务端读取 AI 配置，不在公开页面收集或显示密钥。"""
import streamlit as st

from forge.ai_intake import load_configs


def configs():
    try:
        values = {"ai": st.secrets.get("ai", {})}
    except (FileNotFoundError, KeyError, st.errors.StreamlitSecretNotFoundError):
        values = {}
    return load_configs(values)
