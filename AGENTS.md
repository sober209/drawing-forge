# DrawingForge 工作约定

图纸验收台：参数或 DXF 进 → 出图 → **独立读图程序回读比对** → 给结论。
核心原则：**画图的代码和验图的代码是两套**，结论不能由生成方自证。

## 运行

```powershell
# 解释器固定用 3.12（3.15 是 alpha）
& 'C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe' -m streamlit run app.py

# 命令行：生成 + 验收 + 报告
python cli.py examples\flange_160.json
python cli.py examples\flange_160.json --tamper        # 删一个孔
python cli.py examples\flange_160.json --shift-holes 3 # 整组孔偏移
python cli.py --audit-only --dxf out\flange_160.dxf --spec examples\flange_160.json

# 测试（改动后必须全绿，当前 18 项）
python -m unittest discover -s tests
```

## 代码结构

- `forge/schema.py` — Manifest 与参数校验（几何边界、孔重叠、净距、未知字段拒绝）
- `forge/render.py` — ezdxf 出图（图框/标题栏/技术要求/孔表），预览用 matplotlib + 仓库内自带中文字体
- `forge/extract.py` — 独立读图：图元、图层、BOM、标题栏
- `forge/oqa.py` — 验收规则（逐孔直径、同心、均布、PCD、孔落在材料内、板厚精确匹配）
- `forge/frame.py` — A3 图框、标题栏、分区
- `forge/report.py` — Markdown 验收报告（含 DXF 哈希与规则版本）
- `forge/intake.py` — 对话/CSV → 参数候选（每个值带来源与状态）
- `app.py` — Streamlit 三 tab：生成并验收 / 上传 DXF 验收 / 需求与参数表

## 硬规则

1. **不许说「可交付」**。只对已覆盖项下结论：`检查未通过` / `存在提示` / `本次检查全部通过`，并列出未覆盖范围。
2. **不许用编造值**。图号、比例、页码、文件名一律取自真实数据；没有就留空或写「—」。
3. **验收依据必须显式**。尺寸判定要用户确认的参数，不能从待验图本身反推再自证。
4. 预览图按图纸实际范围定画布比例，不留大片白边。
5. 中文靠仓库内 `assets/SourceHanSansCN-Regular.otf`，**不要依赖系统字体或 apt 包**（云端 Debian 装不到 `fonts-noto-cjk`）。
6. 任何改动先跑 `python -m unittest discover -s tests`，再手工截图验证三 tab。
7. 提交信息写清楚「改了什么、为什么」，不要 `update` / `fix`。

## 已知边界（不要在演示里越过）

支持：法兰 / 安装底板 / L 形支架展开图；DXF 模型空间；OUTLINE、HOLE 图层；可识别标题栏。
不支持：凸台、倒角、制造公差、粗糙度、热处理、焊接符号、三维装配、外部参照、图纸空间布局。
