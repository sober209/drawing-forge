# DrawingForge 苹果风格界面审查

日期：2026-12-03。范围：本地 Streamlit 1.68 网页的首页、三个业务 tab、UI Showcase、浅色与深色、优化前后对比。

## 正式页面调整

根据实际使用反馈，正式首页移除了组件展示和优化前后对比入口，内容集中于零件选择、参数确认、图纸生成和独立验收。Hero 的第二个入口改为“上传 DXF 验收”，点击会直接选择对应业务 tab。

外观设置集中在右上角“设置”打开的原生侧边栏：跟随系统/浅色/深色、蓝色/靛蓝/青绿、标准/工程字体、三档字号、减少透明效果及恢复默认。设置在本次会话中保留，改变整站外观。工程字体为英文和数字等宽，中文继续使用仓库内置字体。

原有完整 UI Showcase 与优化前后对比保留于显式 `?showcase=1` 设计预览，供维护时复查，正式页面没有对应导航入口。以下原始组件审查记录适用于该设计预览；正式页面以本节为准。

三个主功能入口改为占满内容宽度的独立按钮式 tab：桌面 18 px、手机 16 px、700 字重，普通状态使用正文色，当前功能使用主题色实底和高对比文字。最小高度分别为 72/76 px，手机允许完整文字换行，不裁切功能名称；保留原生 tab 的键盘和选中语义。

## 结论

本次已覆盖的浏览器检查全部通过，设计评价为良好。已完成无障碍、平台适配、视觉、交互和文案五个方向的审查，并修正审查中发现的问题。该评价适用于网页设计原则，不代表 Apple 认证或原生 iOS/macOS 规范认证。

未覆盖：真实 iPhone/iPad/Mac 硬件、Safari/WebKit、VoiceOver/NVDA 实机朗读、系统强制颜色、生产云部署。图纸检查仍限于项目原有能力，不包含凸台、倒角、制造公差、粗糙度、热处理、焊接符号、三维装配、外部参照与图纸空间布局。

## 设计依据与方案

使用并读取了 [dickwu/apple-design-skill](https://github.com/dickwu/apple-design-skill)。参考文件来自安装的 `references/hig/`，另读取 `cross-platform.md` 和 `code-audit.md`。

设计目标：让工程人员从明确参数进入出图和独立回读验收；以一张参数驱动的矢量图纸作为识别特征。大面积中性色、少量交互蓝和柔和纸张阴影都围绕图纸本身展开。主视觉不是验收结果，也不含虚构通过率。

规则引用与应用：

| 依据 | 原文节选 | 在网页中的应用 |
| --- | --- | --- |
| `accessibility.md › Vision` | “Strive to meet color contrast minimum standards.” | 计算真实 CSS 颜色对比度，修正框架对说明文字施加的 0.6 透明度 |
| `accessibility.md › Mobility` | “Offer sufficiently sized controls.” | 组件展示区按钮、图标按钮、开关点击区域至少 44 px；原生数字步进按钮沿用 32 × 42 px，输入框可直接编辑 |
| `layout.md › Visual hierarchy` | “Use progressive disclosure to make layouts cleaner and easier to interact with.” | 异常、完整检查、物料、验收依据分层展开；主流程与组件展示分区 |
| `layout.md › Adaptability` | “Be prepared for text-size changes.” | 字号使用 rem；窄屏改单列；200% 文字放大仍可换行 |
| `typography.md › Conveying hierarchy` | “Adjust font weight, size, and color as needed to emphasize important information…” | 大标题、章节标题、正文、辅助说明建立连续层级 |
| `color.md › Inclusive color` | “Avoid relying solely on color…” | 通过、提示、异常同时有文字和不同符号 |
| `buttons.md › Best practices` | “Help people understand what a button does by using content that conveys its purpose.” | “生成并验收”“应用到演示卡片”“保存名称”等明确动词 |
| `modality.md › Best practices` | “Always give people an obvious way to dismiss a modal view.” | 关闭按钮、取消、Esc、点遮罩均可退出；Tab 与 Shift+Tab 限定在弹窗内 |
| `dark-mode.md › Best practices` | “Avoid offering an app-specific appearance setting.” | 按用户明确要求提供演示切换，同时默认跟随系统、支持恢复跟随系统；这是有意保留的取舍 |
| `motion.md › Best practices` | “Make motion optional.” | 动效仅用于状态反馈和轻微悬浮；响应 `prefers-reduced-motion` |
| `liquid-glass.md › The two layers` | “Content layer… never Liquid Glass.” | 卡片和图纸使用不透明表面；模糊仅用于导航、弹窗遮罩，减少透明效果时有回退 |

另阅读了 `designing-for-ios.md`、`designing-for-macos.md`。本项目采用网页导航、原生 HTML 表单与 Streamlit 控件，不模仿 macOS 窗口按钮或强加原生移动底栏。

桌面结构：

```text
品牌 / 工作台 / 零件模板 / 设计系统 / 前后切换 / 外观
文案 + 开始操作                  参数驱动矢量图纸
确认参数 → 生成图纸 → 独立验收
法兰卡片          底板卡片          支架卡片
三 tab：参数表单                 图纸与验收结果
UI Showcase：字体 / 颜色 / 按钮 / 输入 / 开关 / 卡片
```

窄屏结构：同样的内容依次排列，导航收进菜单，表单与结果上下排列，组件区改单列。320 px 下模板卡片也改单列。

## 颜色与字体

以下对比度均基于不透明的卡片表面计算，记录在 `out/ui-review/review-results.json`。

| 角色 | 浅色 / 对比度 | 深色 / 对比度 |
| --- | --- | --- |
| 页面背景 | `#F5F5F7` | `#111113` |
| 内容表面 | `#FFFFFF` | `#1D1D20` |
| 主文字 | `#1D1D1F` / 16.83:1 | `#F5F5F7` / 15.44:1 |
| 辅助文字 | `#626269` / 6.05:1 | `#AAAAB3` / 7.29:1 |
| 交互蓝 | `#0066CC` / 5.57:1 | `#73B7FF` / 7.96:1 |
| 通过 | `#248047` / 4.94:1 | `#70D497` / 9.25:1 |
| 提示 | `#9C5700` / 5.56:1 | `#FFC164` / 10.46:1 |
| 异常 | `#C4352D` / 5.39:1 | `#FF938B` / 7.85:1 |

主要按钮文字与按钮背景的对比度为浅色 5.57:1、深色 7.72:1。不同状态颜色属于额外语义角色，均有文字/符号补充。

使用系统拉丁文字体栈，中文使用仓库内思源黑体生成并更名的 `ForgeUI-CN.woff` 子集。网页没有下载字体依赖，出图继续使用原 OTF。Hero 36–60 px，章节 24–28 px，正文 16–17 px，操作/表单 13–14 px，辅助标注最低 11 px；全部按 rem 响应文字大小设置。

圆角：输入框 11 px、卡片 20–22 px、按钮胶囊。间距以 4 px 为基础，组件区域 24–29 px，主要区域约 40–76 px。动效约 180–200 ms，用户减少动态效果时取消。

## 审查中修复的问题

| 优先级 | 发现 | 修复与验证 |
| --- | --- | --- |
| 严重 | Streamlit 固定页头拦截顶部按钮点击 | 隐藏框架页头并取消其指针事件；浏览器真实点击外观、对比和导航通过 |
| 严重 | 深色下框架原生按钮保持白底，文字继承浅色 | 对 1.68 的 React Aria 控件使用真实 `data-testid` 选择器，复核深色输入、范围弹层 |
| 严重 | 原生弹窗在 Shadow DOM 中 Tab 到末尾时焦点短暂离开 | 增加前后焦点循环；验证连续 10 次 Tab、Esc 退出及焦点归还 |
| 高 | Streamlit 说明文字默认 0.6 透明度，使实际对比度低于色值计算结果 | 将说明容器透明度设为 1，并在浏览器中断言实际 opacity |
| 中 | 旧版 BaseWeb 选择器对当前 tab、输入控件未生效 | 改为 React Aria 角色和稳定测试标识；复看三个 tab 截图 |
| 中 | 上传区域显示 200 MB，与业务说明的 8 MB 不一致 | 控件设置 `max_upload_size=8`，保留后端大小校验 |
| 中 | 固定 px 字体不响应浏览器默认字号变化 | 文本改 rem，测试 390 px 宽度 + 200% 字号，未检测到横向溢出 |
| 低 | 顶部 NEW 装饰没有帮助用户执行任务 | 删除装饰，保留“设计系统”文字链接 |

## 交互与业务验证

- 17 项现有 unittest 全部通过。`AGENTS.md` 的 18 项是历史记录，本次实际发现 17 项。
- 首页卡片切换即时改变 SVG 几何与真实示例文件名；“使用此模板”切换工作台零件类型。工作台尺寸始终以用户当前表单值为准。
- 真实生成法兰，独立回读后展示“本次检查全部通过，共 12 项”；下载生成 DXF 后重新上传、明确选择法兰依据并验收，检查通过。
- 需求 tab 输入完整底板需求，确认参数后生成并独立验收。
- 前后切换恢复原始 CSS 和布局，共用参数与结果；修改参数后切回新版，原值保留并提示结果来自上次参数。
- 演示表单保存、弹窗保存、菜单方向键/Esc、卡片 tab 方向键、收藏、颜色复制、滑杆、开关、重置均真实工作。
- 默认跟随系统；浅色/深色选择保存在浏览器；关闭系统跟随后手动选择不会被系统变化覆盖。
- 320、390、780、1440 px 布局检查通过。390 px + 200% 字号检查通过。浏览器 JavaScript 错误 0。
- 桌面与窄屏的三个 tab、两种外观、真实结果和弹窗截图已生成并逐张检查。原始截图位于 `out/ui-review/`，该目录按项目约定不提交。

## 后续边界

- 视觉和交互在 Windows Chromium 中验证，尚不能据此声称 Safari 或辅助阅读器完全一致。
- 原始样式模式为了对比保留历史视觉，不包含新版的深色、字号与可访问性改进。
- 主视觉 SVG 只是示意。最终尺寸结论只能来自现有生成、独立回读和验收链路。
- 本记录描述本地审查；线上发布状态以对应 Git 提交和部署后的访问检查为准。

## 运行与复查

```powershell
& 'C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe' -m streamlit run app.py
& 'C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe' -m unittest discover -s tests

# 开发依赖；生产 requirements.txt 无新增依赖
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/ui_review.py
```

界面文件位于 `ui/`。`ui/legacy.css` 为原样式存档，`ui/showcase.*` 与 `ui/gallery.html` 为真实交互组件，`ui/app.css` 为工作台主题。更改文字后可运行 `python ui/build_font.py` 更新中文网页字体子集。
