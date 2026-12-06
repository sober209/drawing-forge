# DrawingForge · 图纸生成与独立验收工作台

**一句话或一组参数生成 DXF 工程图纸，再由独立读图程序回读验收。**

[在线体验](https://drawing-forge.streamlit.app/) · [自由需求工作台说明（开发分支）](docs/WORKBENCH.md) · [AI 配置说明](docs/AI_SETUP.md) · [界面审查记录](docs/UI_REVIEW.md)

DrawingForge 是一个面向基础零件的**图纸生成与复核工具**。可以填写参数生成新图，也可以上传已有 DXF 进行检查；文字需求可由 DeepSeek 结合历史多轮整理，人工确认参数后再生成图纸。单视图照片可经服务端视觉模型提出归一化轮廓与孔，人工核对并用一条已知尺寸标定后生成 DXF。独立读图程序重新读取实际 DXF；照片链路只核对生成结果与确认坐标一致，不能证明照片中的其他真实尺寸准确。

当前支持法兰、安装底板和 L 形支架展开图的参数化出图；AI 文字入口仅支持四角等径通孔的安装底板。对外部装配图提供 Level 0/1 通用读取，可提取单位、标题栏、块属性与 BOM；未建立单一零件验收依据时只报告读取结果，不输出尺寸结论。项目提供可访问的网页、Python 处理模块、命令行入口和自动化测试，覆盖需求整理、参数校验、图纸生成、文件回读及结果追溯流程。

项目目前是功能范围明确的原型。检查结论只针对已执行的规则，不能替代工程师对工艺、制造要求和图纸整体的审核。

## 两个入口

**快速体验出图：** 打开[在线工作台](https://drawing-forge.streamlit.app/)，进入“出图 → 手动填写”，核对页面默认法兰参数并确认生成，即可下载 DXF 和检查报告。手动出图无需配置 AI 服务。

| 入口 | 使用方式 | 当前输出与边界 |
| --- | --- | --- |
| **出图 → 模型出图** | 选择描述生成或照片生成；核对可编辑确认单 | 描述入口保存版本与快照；照片入口需另配视觉服务，并由用户标定已知尺寸 |
| **出图 → 手动填写** | 选择零件类型，填写并确认尺寸、材料 | 生成 DXF、图纸预览、逐项检查清单和 Markdown 报告 |
| **验图** | 上传 DXF，先做文件检查，再提供独立尺寸依据 | 装配/多视图只做读取和 BOM；受支持的单零件才做尺寸验收 |

网页提供桌面与手机布局。主题色、字体、字号、浅色/深色及跟随系统等选项集中在“设置”侧边栏。组件展示和旧版对比仅保留在显式的 `?showcase=1` 设计预览中。

## 为什么要独立回读

只展示生成的图纸，不能证明文件内容与要求一致。项目把生成和读取分成不同模块：

- `forge/render.py` 根据确认的参数生成 DXF。
- `forge/extract.py` 重新打开 DXF，读取实际图元、图层和文字，不调用生成模块。
- `forge/oqa.py` 将回读事实与要求参数比较，得到检查项。

这是一种在实现上分离生成与验证的做法。生成和读取仍使用同一个 DXF 库 `ezdxf`，需要通过外部文件和人工复核继续验证可靠性。

```mermaid
flowchart TD
    A[表单参数 / 多轮文字需求与草图参考 / CSV] --> B[整理参数候选、来源与单位]
    B --> C[用户确认 + 参数校验]
    C --> D[生成 DXF]
    U[用户上传 DXF] --> E[独立读取 DXF]
    D --> E
    C --> F[按确认依据逐项比对]
    E --> F
    F --> G[问题清单、预览与检查报告]
```

上传文件的尺寸要求需要另外提供，不能把待验图中读取的尺寸直接当成“正确答案”。

## 技术栈与实际实现

### 前端：网页结构、样式与交互

项目使用 **Streamlit + HTML + CSS + JavaScript + SVG**。Streamlit 提供业务控件，自定义组件补充首页、导航和矢量示意。

| 技术与知识点 | 在项目中的具体应用 | 对应代码 |
| --- | --- | --- |
| Streamlit 页面与控件 | 三个业务 tab、参数表单、文件上传、聊天记录、表格、下载和设置侧边栏 | [`app.py`](app.py)、[`ui/presentation.py`](ui/presentation.py) |
| HTML 结构与语义 | 导航、按钮、卡片、可访问标签；设计预览中的输入框、菜单和弹窗 | [`ui/showcase.html`](ui/showcase.html)、[`ui/gallery.html`](ui/gallery.html) |
| CSS 布局与响应式设计 | Grid/Flex 排列、桌面双栏和手机单栏、主功能大按钮、字号层级与留白 | [`ui/app.css`](ui/app.css)、[`ui/showcase.css`](ui/showcase.css) |
| CSS 变量与媒体查询 | 浅色/深色语义颜色、主题色、字体和字号；响应减少动态效果与增强对比度偏好 | 同上 |
| JavaScript 事件与 DOM | 模板选择、导航跳转、侧边栏打开、外观更新；设计预览中的键盘操作与弹窗焦点管理 | [`ui/showcase.js`](ui/showcase.js) |
| SVG 矢量绘制 | 根据仓库示例参数绘制首页零件示意，切换模板时更新几何；该示意不作为验收依据 | [`ui/showcase.js`](ui/showcase.js)、[`examples/`](examples/) |
| 浏览器状态与本地字体 | 使用 `localStorage` 保存部分外观/导航状态；加载随仓库分发的中文字体，减少系统字体依赖 | [`ui/showcase.js`](ui/showcase.js)、[`assets/README.md`](assets/README.md) |

### 服务端：Python 业务逻辑与文件处理

服务端由 **Python 3.12 + Streamlit 运行时**承载，图纸处理与规则集中在 `forge/`，网页入口负责收集输入和展示结果。

| 技术与知识点 | 在项目中的具体应用 | 对应代码 |
| --- | --- | --- |
| Python 模块化与数据结构 | 用 `dataclass` 表达参数、孔信息、回读事实和检查项，分离输入、生成、读取、验收与报告 | [`forge/schema.py`](forge/schema.py)、[`forge/extract.py`](forge/extract.py)、[`forge/oqa.py`](forge/oqa.py) |
| 参数校验与异常处理 | 检查字段、数值类型、有限数值及部分几何关系；将参数错误与文件解析错误反馈到页面 | [`forge/schema.py`](forge/schema.py)、[`app.py`](app.py) |
| DXF 读写 | 使用 `ezdxf` 生成图元、图层、标题栏和孔表，重新读取模型空间及嵌套块中的支持图元 | [`forge/render.py`](forge/render.py)、[`forge/frame.py`](forge/frame.py)、[`forge/extract.py`](forge/extract.py) |
| 图形预览 | 使用 `matplotlib` 渲染实际 DXF，按图纸范围确定画布比例，使用仓库中的中文字体 | [`forge/render.py`](forge/render.py) |
| 文本与表格处理 | 正则提取、JSON 读写、CSV 导入、单位换算、缺失字段识别及不同来源参数冲突处理 | [`forge/intake.py`](forge/intake.py) |
| 文件生命周期 | 上传文件大小检查、临时目录处理、生成后读取字节供下载、结束时清理临时目录 | [`app.py`](app.py) |
| 会话状态与缓存 | 使用 `st.session_state` 保留参数、对话和部分结果；使用 `st.cache_data` / `st.cache_resource` 缓存示例与组件定义 | [`app.py`](app.py)、[`ui/presentation.py`](ui/presentation.py) |
| 报告与可追溯信息 | 网页下载报告包含 DXF SHA-256、规则版本、检查时间、要求值、检测值和未覆盖范围 | [`forge/report.py`](forge/report.py) |

图纸生成和预览不要求服务器安装 AutoCAD。生成的 DXF 在目标 CAD 软件中的显示和兼容性仍应使用实际环境复核。

### 页面与服务端如何连接

当前采用 **Streamlit 集成式架构**，并未独立部署 React/Vue 前端或 FastAPI/Flask REST 服务。

普通表单和上传控件通过 Streamlit 触发 Python 处理。自定义 HTML/CSS/JavaScript 使用 `st.components.v2` 挂载；例如点击模板后，JavaScript 调用 `setTriggerValue`，Python 回调更新 `st.session_state` 中的零件选择，再由页面重新渲染。

这部分实践涉及“页面事件 → 数据传递 → 服务端处理 → 状态更新 → 结果展示”的过程。当前已经实践了前端交互和服务端逻辑连接；独立 REST API、数据库持久化、用户权限和分布式任务仍是后续学习与开发内容。

### AI 接口：候选参数提取与结果校验

[`forge/ai_intake.py`](forge/ai_intake.py) 使用 Python 标准库 `urllib.request` 发出 HTTPS 请求，支持：

- **DeepSeek**：Chat Completions 接口和 JSON 输出，参数提取请求关闭思考模式。
- **本地规则识别**：无需 API，保留原来的确定性提取方式。

当前 AI 只参与底板需求整理。它返回的字段必须经过程序检查，包括字段范围、原文引用、数值与引用是否一致、单位和数量是否合法。检查后仍需用户确认，才进入几何校验、出图和独立验收。这些措施用于减少无依据参数进入流程，不能保证模型永远不出错。

接口实践还包括请求头认证、JSON 序列化、30 秒超时、错误状态处理、响应大小限制和服务商返回的 token 统计。单次费用按未缓存输入、缓存输入、输出分别估算，统一显示人民币，并展示价格来源和核对日期；DeepSeek 使用官方人民币峰谷价区间，无需汇率换算。其他 DeepSeek 模型可配置人民币单价，缺少用量或价格时不编造金额。只在提交需求时请求 DeepSeek，不在普通页面重跑时重复调用。

待确认参数表只显示原文依据，自动换行并支持悬浮查看；模型信息单独放在“完整依据与提取来源”中，来源也会保留到报告，避免窄栏中的模型名挤占实际参数依据。

API 密钥通过服务端 `st.secrets` 或项目专用环境变量读取。真实的 `.streamlit/secrets.toml` 和 `.env` 文件已加入 Git 忽略规则。原有 AI 入口仅发送本条文字；新工作台发送本会话历史文字和候选摘要。图片仅作会话参考，不调用视觉服务；不会发送上传的图片、DXF 或 CSV。详见 [AI 配置说明](docs/AI_SETUP.md)。

接口实现已通过模拟响应和页面测试；网站管理员已反馈使用真实 DeepSeek 账户跑通在线提取、生成验收和文件下载流程。页面显示“已配置”仅表示配置字段完整，更换账户或模型后仍需重新验证权限、余额和调用效果。

### 测试、版本管理与部署

| 工具 | 已有实践 |
| --- | --- |
| `unittest`、`unittest.mock` | 实际 DXF 回归测试、需求提取测试、模拟 AI 响应、接口错误和异常输入测试 |
| Streamlit `AppTest` | 模拟页面提交，验证候选参数需人工确认、请求失败保留草稿、页面重跑不重复调用模型 |
| Playwright | 检查三个业务 tab、真实生成与上传、外观设置、桌面/手机布局、键盘交互及截图 |
| Git / GitHub | 源码版本管理、提交记录、公开仓库和推送 |
| Streamlit Community Cloud | 从 GitHub 部署网页，通过公网访问，使用 Secrets 配置服务端凭据 |

`unittest` 覆盖原有路径与新增工作台。测试数量会随开发变化，以本地运行结果为准。当前尚未配置 GitHub Actions 自动测试流水线，也没有容器化或企业内网部署验证。

## 对应的学习与工程实践

这个项目用于把正在学习的知识落实成能运行、能检查的功能：

- **前端基础**：HTML 结构、CSS 布局、响应式设计、JavaScript 事件和浏览器状态。
- **服务端基础**：Python 模块划分、数据契约、文件处理、异常处理、会话状态与缓存。
- **接口联调**：HTTP 请求与响应、身份认证、JSON 数据、超时、错误处理和服务端配置。
- **CAD 数据基础**：DXF 模型空间、图层、圆与多段线、坐标、尺寸、标题栏及图元回读。
- **验证与部署**：错误样例、自动化测试、浏览器检查、Git 版本管理和云端部署。

开发过程中借助 AI 工具辅助编码和排错，再结合源码核对、测试与浏览器操作验证结果。仓库记录的是当前实现和学习实践，不代表已具备全部前后端或工业现场经验。Eplan、PLC、RAG、三维模型处理等内容需要另外学习、接入和验证。

## 建议演示顺序

1. 打开“出图 → 手动填写”，使用默认法兰参数确认生成图纸，展开要求值和检测值。
2. 在“演示：把图改坏，看能不能抓到”中选择“删掉一个孔”，重新生成，观察孔数异常。
3. 选择“整组孔偏移 3 mm”，观察孔数、孔径未变时，分布圆检查是否发现异常。
4. 在“验图”中上传准备好的受支持文件，填写独立依据后检查。
5. 在“出图 → 模型出图 → 描述生成”中分轮补充需求，核对缺项、冲突和未支持要求；确认生成后下载版本归档。

可用于需求入口的示例：

```text
安装底板，长200毫米、宽120毫米、板厚6毫米，四角各一个直径8毫米的通孔，孔心距边15毫米，材料Q235B，数量2。
```

AI 模式需先配置服务；没有配置时可使用规则识别。演示中应说明文件来源，不能将工具自己生成的文件表述为真实客户样本。

## 本地运行

使用 Python 3.12。生产依赖版本见 [`requirements.txt`](requirements.txt)。

```powershell
git clone https://github.com/sober209/drawing-forge.git
cd drawing-forge
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

本项目开发机固定使用以下解释器：

```powershell
& 'C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe' -m streamlit run app.py
```

浏览器访问终端打印的本地网址。`ui/` 中的 HTML 是组件文件，需由应用加载，不能通过双击 HTML 代替运行整个网站。

AI 服务的配置步骤与示例见 [`docs/AI_SETUP.md`](docs/AI_SETUP.md) 和 [Secrets 模板](.streamlit/secrets.toml.example)。

## 命令行使用

```powershell
# 生成、预览并独立检查
python cli.py examples/flange_160.json
python cli.py examples/plate_200x120.json
python cli.py examples/bracket_120x80.json

# 在各自输出目录中验证人为注入的错误
python cli.py examples/flange_160.json --tamper --out out/missing-hole
python cli.py examples/flange_160.json --shift-holes 3 --out out/shifted-holes

# 根据明确的参数 JSON 检查已有 DXF
python cli.py examples/flange_160.json --audit-only --dxf out/flange_160.dxf
```

正常生成的命令行流程在指定目录输出 `.dxf`、`.png` 和 `.report.json`。`--no-png` 可跳过预览；`--audit-only` 读取已有文件并输出 JSON 检查记录。网页另外提供 Markdown 报告下载。

退出码：`0` 表示没有硬性错误，`1` 表示存在硬性错误，`2` 表示参数或用法错误。没有硬性错误时仍可能存在提示，需要查看逐项结果。

## 验证方法

先执行完整测试，再检查网页：

```powershell
python -m unittest discover -s tests

# 可选的开发依赖与浏览器检查
python -m pip install -r requirements-dev.txt
python -m playwright install chromium

# 保持 Streamlit 在另一个终端运行
python scripts/ui_review.py
```

浏览器检查记录和截图保存在 `out/ui-review/`，该目录不提交到仓库。模拟模型测试不会调用付费 API；完整浏览器脚本使用规则识别验证需求生成流程，真实 AI 账户联调需要另行操作。

## 当前范围与需要改进的地方

- 支持法兰、矩形安装底板及 L 形支架的展开图；文字/CSV/AI 入口目前仅支持四角等径通孔的底板。外部装配图可先做 Level 0/1 读取与 BOM 提取，尺寸验收仍需满足 Level 2/3 条件。
- 尺寸检查依赖支持的 DXF 图元、`OUTLINE` / `HOLE` 图层和可识别标题栏。读取模型空间，嵌套块最多递归 4 层；不支持外部参照及图纸空间布局。
- 不检查凸台、倒角、制造公差、粗糙度、热处理、焊接符号、三维装配与干涉，也不代表压力、强度或行业标准符合性验证。
- 不同零件的规则覆盖不同。法兰侧重内外径、同心、孔数、孔径、分布圆、均布和重复孔；底板侧重长宽、孔数、孔径、孔位与板厚标注；支架当前主要检查外形包围尺寸、孔数和孔心位置是否在材料范围内，仍需补充更完整的轮廓与孔几何检查。
- 当前程序比较阈值有固定值：尺寸 `0.5 mm`、底板孔位 `1.0 mm`、法兰均布角度 `0.5°`。这些是代码比较阈值，不能替代图纸的制造公差和客户验收要求。
- 生成图采用 A3 模型空间图框，超出当前 1:1 绘图区的零件会拒绝生成。
- 图号、版本、设计人及技术要求仍含模板默认内容，需要改为用户确认的真实信息。用于正式业务前应逐项核实，尤其不能将默认公差或工艺文字当作已获客户批准的要求。
- 当前没有用户权限、持久化任务历史或批量审核能力，尚未用企业真实业务样本完成准确率、误报、漏检与节省工时评估。

网页和 Markdown 报告使用“检查未通过 / 存在提示 / 本次检查全部通过”，并列出未覆盖范围。底层摘要和 CLI 的历史结论字段仍需统一措辞；评估时应查看具体检查项与硬性错误，不能仅凭摘要字段判断整张图的完整状态。

## 后续方向

优先完善当前流程的依据、准确性和复核体验，再根据真实需求扩展：

- 将模板元数据、技术要求和比较阈值改为显式、可追溯的配置，统一各入口的检查结论。
- 在图纸预览中定位异常，完善上传结果保留、参数版本绑定和复查记录。
- 使用允许使用的脱敏图纸建立验证集，记录误报、漏检和人工复核耗时。
- 探索 BOM 数据清洗与对账、Eplan 数据接口和可调用工具封装。
- 按需要学习并拆分独立 API、补充持久化、权限、容器化和自动化部署。
- 三维模型、PLC 数据、RAG 与知识库作为后续研究方向，当前未实现。

公司定制需要先明确文件格式、字段、检查规则、部署环境和人工复核方式，再针对脱敏样本开发验证。当前没有经过验证的通用企业定制方案或工时收益承诺。

## 代码导航

```text
app.py                  网页业务入口：表单、上传、需求确认、结果与下载
cli.py                  命令行入口与错误注入演示
forge/
  schema.py             参数数据结构与几何边界校验
  intake.py             规则/CSV 提取、单位、缺项、冲突与来源
  ai_intake.py          DeepSeek 请求与模型候选参数检查
  render.py             DXF 生成与 matplotlib 预览
  frame.py              图框、标题栏、技术要求与孔表
  extract.py            独立读取 DXF 图元、图层、文字与物料字段
  general.py            上传文件的通用检查
  oqa.py                回读事实与要求参数的逐项比较
  report.py             Markdown 报告、文件哈希与规则版本
ui/
  presentation.py       自定义组件装配、外观设置及模板回调
  ai_settings.py        读取服务端 AI 配置
  showcase.html/css/js   首页组件结构、样式与浏览器交互
  app.css               Streamlit 工作台与设置的样式
  gallery.html          显式设计预览中的交互组件展示
  legacy.css            旧版对比样式
  build_font.py         中文网页字体子集生成工具
tests/                  参数、图纸、AI 接口与页面回归测试
scripts/ui_review.py    浏览器交互检查与截图
examples/               三类零件的参数示例
assets/                 随项目分发的字体及字体许可证
docs/                   AI 配置与界面审查说明
```

源码公开于本仓库。字体的来源、派生说明与许可证见 [`assets/README.md`](assets/README.md) 和 [`assets/OFL.txt`](assets/OFL.txt)；源码授权以仓库实际许可证文件为准。
