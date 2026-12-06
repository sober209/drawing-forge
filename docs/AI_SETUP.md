# 给 DrawingForge 配置 AI

文字模型使用 DeepSeek 整理“出图 → 模型出图 → 描述生成”中的底板参数。照片模式另需支持图片输入的 OpenAI 兼容视觉服务。数值必须由用户确认；照片中只有用户标定的线段有真实尺寸依据。尚未接入知识库、Eplan 或 PLC。

## 你需要准备什么

1. 开通 [DeepSeek API 服务](https://platform.deepseek.com/)，确认账户余额与调用额度。聊天账号不等于网站 API 调用额度。
2. 在 [DeepSeek API Keys](https://platform.deepseek.com/api_keys) 创建 API Key，保存在自己的账户中。
3. 当前默认模型为 `deepseek-flash`，支持 JSON 输出，参数提取时关闭思考模式。

新会话在 DeepSeek 配置完整时默认选择 DeepSeek AI，否则默认使用免费本地规则识别。

## 在公网网站配置

登录你部署网站的 Streamlit Cloud 账户，进入应用设置的 Secrets。可从网站右下角 Manage app 进入管理界面。把下列内容填写进去，将空字符串替换为真实配置并保存：

```toml
[ai.deepseek]
api_key = ""
model = "deepseek-flash"

```

密钥填入 Streamlit Cloud 控制台，不填在网站的公开设置栏、不发到聊天、不提交到 GitHub。
模板也在 `.streamlit/secrets.toml.example`。本地开发可复制为 `.streamlit/secrets.toml`，该真实配置文件已被 Git 忽略。

服务端也支持显式环境变量：`DRAWINGFORGE_DEEPSEEK_API_KEY`、`DRAWINGFORGE_DEEPSEEK_MODEL`。非空环境变量优先于 Secrets。只读取这些项目专用环境变量，避免误用其他开发工具的凭据。旧的其他服务配置不会被读取或调用。

## 配置后怎么验证

1. 刷新网站，在“设置”侧边栏确认 DeepSeek 显示“已配置”。这只表示配置字段完整，不代表密钥已经通过服务商验证。
2. 打开“出图 → 模型出图 → 描述生成”，在“商量方式”选择 DeepSeek 多轮商量。

照片模式另需在 Streamlit Secrets 中配置 `[vision]`：`api_key`、`base_url`、`model`。
`base_url` 使用支持 `image_url` 的 HTTPS OpenAI 兼容接口地址（可填 API 根地址或完整
`/chat/completions` 地址）。照片先在服务端摆正、去阴影和黑白化；视觉模型只返回归一化
轮廓与孔，不提供毫米尺寸。用户核对描边并输入一条已知长度后才生成 DXF。缺配置、空返回、
超时或 HTTP 200 内的错误对象均提示改用“手动填写”。实际密钥只填在 Cloud Secrets，
不要写入仓库，也不会发送到浏览器。
3. 输入一条不含公司敏感信息的完整底板需求，例如：安装底板，长度200毫米，宽度120毫米，板厚6毫米，四角通孔直径8毫米，孔心距边15毫米，Q235B，数量2。
4. 点“发送到工作台”，可分轮补充；核对参数表中自动换行的原文依据。展开“完整依据与提取来源”查看每项参数对应的模型；页面另显示最近一次成功提取的估算费用，展开“本次用量与计价依据”查看 token 明细和计算方法。
5. 明确四角等径通孔布局，补齐参数并解决未落实要求；人工勾选核对后点“确认本版需求并生成”，查看实际 DXF 的独立检查结果及版本归档。
6. 分别验证缺单位、缺板厚、不支持的零件、明显不合理的尺寸。未知信息应提示补充或拒绝，不应自行填值。

只有“发送”会触发 AI 调用；切换外观、浏览页面或下载结果不重新调用模型。一次输入最多 4000 字，输出有长度限制，请求超时为 30 秒。请求失败保留此前参数，不把失败结果当作新的验收依据。

原有 AI 入口仅发送本条文字；新工作台发送本会话历史文字、候选参数及待解决/已撤回要求摘要。多轮输入成本会随历史增长，最多 40 轮，历史文字上限 24000 字，超限明确拒绝，不自动截断。图片不发送给当前文本模型，仅作人工参考；也不发送 DXF 或 CSV。仅在准备使用外部服务处理这些文字时选择 AI 模式并发送。

DeepSeek 的参数提取关闭思考模式，减少简单提取任务的额外推理输出；没有启用搜索、文件或其他外部工具。

## 成本与常见问题

- API 按服务商规则计费，页面金额为最近一次成功提取的 token 费用估算，不是服务商账单或账户累计支出。失败请求、折扣和税费等以账单为准。
- 公网访客使用 AI 也会消耗网站管理员的额度。配置前应在服务商平台确认项目额度、余额和告警设置。
- 401：检查密钥是否正确、过期或已撤销。
- 402 / 429：检查余额、额度或请求频率。
- 400 / 404：检查模型 ID，以及模型是否支持当前接口和 JSON 输出。
- 超时或空 JSON：缩短需求后重试；不应自动给参数补默认值。
- 未配置 AI 时，继续选择“规则识别”，现有生成和验收入口仍可使用。

### 单次费用怎样计算

分别计算未缓存输入、缓存输入、输出三部分，单价单位是每百万 tokens：

```text
费用 = [(输入总数 − 缓存输入) × 输入价 + 缓存输入 × 缓存价 + 输出总数 × 输出价] ÷ 1,000,000
```

缓存输入已经包含在输入总数中，不能重复加一次。输出总数中已包含的推理 tokens 也不重复收费。只有总 token 数、缺少输入输出明细时不显示猜测的金额；缓存明细缺失时，估算覆盖全部命中至全部未命中的区间。

默认 `deepseek-flash` 使用 **2026-12-03 核对的官方人民币价格区间**：

| 类别 | 谷时 / 百万 tokens | 峰时 / 百万 tokens |
| --- | --- | --- |
| 未命中缓存的输入 | ¥1 | ¥2 |
| 命中缓存的输入 | ¥0.02 | ¥0.04 |
| 输出 | ¥4 | ¥8 |

来源：[DeepSeek 官方人民币价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)。峰时规则涉及工作日、北京时间和中国公休日，应用没有自行猜测该请求适用的时段，因此显示峰谷估算区间。该快照需要随官方价格变化更新，页面同时列出来源和核对日期。DeepSeek 直接按人民币计价，无需汇率换算。

内置价格只适用于 `deepseek-flash`。更换其他 DeepSeek 模型或更新单价时，可以在同一份 Secrets 中添加以下段落，用真实人民币价格覆盖：

```toml
[ai.deepseek.pricing]
model = "与 ai.deepseek.model 完全一致的模型 ID"
currency = "CNY"
input_per_million = "填写官方未缓存输入单价"
cached_input_per_million = "填写官方缓存输入单价"
output_per_million = "填写官方输出单价"
source = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"
verified_at = "填写核对日期，例如 YYYY-MM-DD"
```

价格配置仅支持 CNY，页面费用直接按人民币计算，无需汇率换算；三个单价都要提供，可以为 0，但不能留空、填负数或无穷值。模型 ID 不一致时不套用其他模型价格。未配置单价不影响 AI 提取，只显示“本次费用暂不可估算”。价格在发起调用时记录，后续改配置不会重算已有调用的估算金额。

## 当前验证范围

已通过模拟 HTTP 响应与 Streamlit 页面测试验证 DeepSeek 接口的请求结构、参数证据、单位校验、超时/权限错误、人工确认及页面重跑不重复调用。网站管理员已反馈使用真实 DeepSeek 账户跑通在线提取、生成验收和文件下载流程；自动化测试仍使用模拟响应，不产生 API 费用。更换密钥或模型后，应按上述步骤重新验证。

## 官方依据

- [DeepSeek API 首次调用](https://api-docs.deepseek.com/)：接口地址及当前模型名。
- [DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode)：JSON 模式、空内容和长度限制的处理。
- [DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode)：显式关闭思考模式的请求参数。
- [Streamlit Cloud Secrets 配置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)。
