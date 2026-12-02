# assets

`SourceHanSansCN-Regular.otf` —— 思源黑体（Source Han Sans）简体中文 Regular。

- 来源：https://github.com/adobe-fonts/source-han-sans （release 分支 SubsetOTF/CN）
- 授权：SIL Open Font License 1.1（可随软件分发，保留本声明即可）
- 为什么放进仓库：Streamlit Cloud 的 Debian 镜像装不上 `fonts-noto-cjk`，
  把字体随代码分发，渲染就不再依赖系统包。

`ForgeUI-CN.woff` —— 从上述字体生成的网页界面字形子集，保留原版权与 OFL 授权。
派生字体已更名为 Forge UI CN，不使用原字体保留名称。
中文界面文字增加后，可安装开发依赖并运行 `python ui/build_font.py` 重新生成。
出图预览继续使用完整的 `SourceHanSansCN-Regular.otf`。
