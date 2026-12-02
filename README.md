# DrawingForge · 图纸交付前的自动校验环节

## 工作台与外观设置

首页聚焦参数确认、图纸生成和独立验收。右上角“设置”打开侧边栏，可调整浅色/深色/跟随系统、主题色、字体、字号和透明效果，偏好在本次会话中保留。原有 UI Showcase 与优化前后对比仅在 `?showcase=1` 设计预览中显示，正式首页不再展示。

```powershell
& 'C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe' -m streamlit run app.py
```

设计依据、实测颜色对比度、浏览器验证及未覆盖范围见 [界面审查记录](docs/UI_REVIEW.md)。页面组件位于 `ui/`，生产运行使用原有 `requirements.txt`；浏览器复查工具的可选依赖在 `requirements-dev.txt`。

“需求与参数表”支持 DeepSeek / OpenAI 的 AI 参数候选提取，也保留本地规则识别。AI 服务需管理员配置 API 密钥与模型，操作步骤见 [AI 配置说明](docs/AI_SETUP.md)。模型输出要经原文、单位和几何规则校验，再由用户确认；生成与独立验收保持原有流程。

> 把一句话变成一张能进车间的图纸，然后把图纸读回来，**证明它跟需求一致**。

不是"AI 画图"，是**生成 + 验收**的闭环。核心价值不在画得多漂亮，在于出图之后那张**问题清单**。

## 为什么不是"让大模型直接画图"

直接让模型吐 DXF，结果是坐标错位、组码缺失、CAD 打不开。这里的做法分三层：

| 层 | 谁来做 | 产物 |
|---|---|---|
| 需求 | 人 / 大模型 | `manifest`（JSON：尺寸、孔位、材料、数量） |
| 参数校验 | 代码（`schema.py`） | 拦掉不合法参数，例如孔超出轮廓、孔间距小于孔径 |
| 出图 | 代码（`render.py`，ezdxf） | DXF + PNG，图层规范、标题栏齐全 |
| 回读 | 代码（`extract.py`） | 图元、图层、文字、BOM |
| 验收 | 代码（`oqa.py`） | 逐项比对 manifest 与实测，出问题清单 |

**写图和读图是两套代码。** 自己画的图自己说对，不算证据。

## 快速开始

```bash
pip install -r requirements.txt

python cli.py examples/flange_160.json          # 生成 + 自检
python cli.py examples/plate_200x120.json
python cli.py examples/bracket_120x80.json
```

输出在 `out/`：`*.dxf`（可进 AutoCAD / 浩辰 / 中望）、`*.png`（预览）、`*.report.json`（验收记录）。

示例输出：

```
[1/4] 出图  out/flange_160.dxf
[2/4] 预览  out/flange_160.png
[3/4] 回读  9 圆 / 1 多段线 / 15 文字 / 8 图层
[4/4] 验收  100.0 分 · 可交付

检查项       要求                实测                结果
--------------------------------------------------------------
外径        Ø160              Ø160.00           OK
内孔        Ø50               Ø50.00            OK
螺栓孔数      6                 6                 OK
分布圆 PCD   120               120.00            OK
```

## 杀手锏：故意弄坏一张图

```bash
python cli.py examples/flange_160.json --tamper
```

程序会出图后**删掉一个孔**，模拟车间最常发生的事故，然后自检：

```
[!] 破坏注入：已删掉 1 个孔（原本 6 个）
[4/4] 验收  75.0 分 · 不可交付（存在硬性错误）

螺栓孔数      6                 5                 FAIL
分布圆 PCD   120               116.64            FAIL
```

这才是这个工具存在的理由：**图纸看起来是对的，但它不是。**

## 适用范围

| 等级 | 任务 | 状态 |
|---|---|---|
| L1 | 单零件、单视图、基础标注（板件 / 法兰 / 支架 / 轴套 / 垫片） | 已支持 |
| L2 | 常规件复绘、图层整理 | 部分支持 |
| L3 | 多视图、装配 BOM | 规划 |
| L4 | 三维模型、STEP/IGES 提取 | 规划（下一步） |

不做：曲面建模、结构计算、规范全面审查。

## 技术栈

纯 Python：`ezdxf`（读写 DXF）+ `matplotlib`（预览）+ 标准库。**不需要安装 AutoCAD。**
这也是和 CAD-MCP 那类方案的关键差别——它们的演示要求先装 CAD，我们的打开网页就能跑。

## 目录

```
forge/
  schema.py    manifest 定义与校验
  render.py    manifest → DXF（确定性）
  extract.py   DXF → 事实（独立回读）
  oqa.py       事实 vs manifest → 检查项
cli.py         命令行
examples/      三个零件样例
```

## 下一步

- [ ] 接大模型：一句话 / 一张草图 → manifest
- [ ] Streamlit 网页 + 公网部署
- [ ] 三维：STEP / STL → 零件与体积提取
- [ ] MCP 接口：让 Copilot / Claude 直接调用

## 许可

MIT

## 网页版

```
python -m streamlit run app.py
```

左栏改参数（法兰 / 安装底板 / L 形支架），右侧出图并给出验收清单。
「演示破坏」三个选项用于现场证明验收有效：

| 选项 | 会发生什么 | 期望结果 |
|---|---|---|
| 不动它 | 正常出图 | 硬性错误 0，可交付 |
| 删掉一个孔 | 删一个 HOLE 圆 | 螺栓孔数 6→5，不可交付 |
| 整组孔偏移 3 mm | 所有孔平移 | 分布圆 PCD 偏差，不可交付 |

最后一个演示是关键：孔数没变、孔径没变，只有位置错了——只测数量和高度的检查发现不了。
