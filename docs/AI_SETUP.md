# 给 DrawingForge 配置 AI

第一版支持 DeepSeek 与 OpenAI 切换，模型只整理“需求与参数表”中的底板参数。数值必须带原文证据，缺单位时要求补充。用户确认参数后，仍由现有程序生成 DXF，再独立回读验收。尚未接入知识库、Eplan 或 PLC。

## 你需要准备什么

1. 分别开通两家的 API 服务及相应账单/额度。聊天账号或聊天订阅不等于网站 API 调用额度。
2. 分别创建 API Key，保存在你自己的账户中。
3. 从 OpenAI API 项目复制一个你有权限调用、支持 Responses API 和 JSON 输出的模型 ID。当前官方模型文档在开发环境中返回 403，因此没有硬编码未经验证的默认 OpenAI 模型名。

可以先配置一家；另一家没有配置时会显示“待配置”。两家都配置后，新会话默认选择 DeepSeek，使用者可手动切换到 OpenAI。单条需求只调用选中的一家，不自动切换重试另一家。

- [DeepSeek API Keys](https://platform.deepseek.com/api_keys)
- [OpenAI API Keys](https://platform.openai.com/api-keys)
- [OpenAI API 平台](https://platform.openai.com/)

## 在公网网站配置

登录你部署网站的 Streamlit Cloud 账户，进入应用设置的 Secrets。可从网站右下角 Manage app 进入管理界面。把下列内容填写进去，将空字符串替换为真实配置并保存：

```toml
[ai.deepseek]
api_key = ""
model = "deepseek-flash"

[ai.openai]
api_key = ""
model = ""
base_url = "https://api.openai.com/v1"
```

密钥填入 Streamlit Cloud 控制台，不填在网站的公开设置栏、不发到聊天、不提交到 GitHub。
模板也在 `.streamlit/secrets.toml.example`。本地开发可复制为 `.streamlit/secrets.toml`，该真实配置文件已被 Git 忽略。

`ai.openai.base_url` 可省略或留空，默认使用 `https://api.openai.com/v1`。接入自己的兼容网关时填写 API 基础地址，例如 `https://gateway.example.com/v1`，程序自动追加 `/responses`，支持末尾有或没有 `/`。地址需要保留服务商要求的路径前缀，不要填写完整的 `/responses` 接口地址；不接受 URL 内嵌账号、查询参数或片段。支持 HTTP(S)，本地服务可填 `http://localhost:8000/v1`。

自定义地址仍须支持 **Responses API 与 JSON 输出**；只支持 Chat Completions 的服务无法通过修改地址直接兼容。所选 OpenAI 段的 API Key 和本条需求会发送到这个地址；兼容网关的单价应在 `ai.openai.pricing` 中按其实际价格配置。

服务端也支持显式环境变量：`DRAWINGFORGE_DEEPSEEK_API_KEY`、`DRAWINGFORGE_DEEPSEEK_MODEL`、`DRAWINGFORGE_OPENAI_API_KEY`、`DRAWINGFORGE_OPENAI_MODEL`、`DRAWINGFORGE_OPENAI_BASE_URL`。非空环境变量优先于 Secrets。只读取这些项目专用环境变量，避免误用其他开发工具的凭据。

## 配置后怎么验证

1. 刷新网站，在“设置”侧边栏确认对应服务显示“已配置”。这只表示配置字段完整，不代表密钥已经通过服务商验证。
2. 打开“需求与参数表”，在“需求识别方式”选择服务。
3. 输入一条不含公司敏感信息的完整底板需求，例如：安装底板，长度200毫米，宽度120毫米，板厚6毫米，四角通孔直径8毫米，孔心距边15毫米，Q235B，数量2。
4. 点“发送”，核对待确认参数表中自动换行的原文依据。展开“完整依据与提取来源”查看每项参数对应的模型；页面另显示最近一次成功提取的估算费用，展开“本次用量与计价依据”查看 token 明细和计算方法。
5. 人工确认后点“确认参数并生成验收”，查看实际 DXF 的独立检查结果。
6. 分别验证缺单位、缺板厚、不支持的零件、明显不合理的尺寸。未知信息应提示补充或拒绝，不应自行填值。

只有“发送”会触发 AI 调用；切换外观、浏览页面或下载结果不重新调用模型。一次输入最多 4000 字，输出有长度限制，请求超时为 30 秒。请求失败保留此前参数，不把失败结果当作新的验收依据。

只发送本条需求文字，不发送已上传的 DXF、CSV 文件或整段聊天记录。仅在准备使用外部服务处理该文字时选择 AI 模式并发送。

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

美元单价（例如 OpenAI）先按原币种计算，再折算为人民币。参考汇率来自 [ECB 每日参考汇率](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml) **2026-12-02** 快照：1 EUR = 1.0856 USD、1 EUR = 7.2306 CNY，交叉计算约 **1 USD = 6.66046426 CNY**。这是明确日期的参考值，不是实时汇率或银行卡结算价；需要随汇率变化维护。展开计价依据可查看原始单价币种、汇率日期与来源。

OpenAI 模型不固定，需配置所选模型对应的单价。可以在同一份 Secrets 中添加以下段落，将占位文字替换为真实数据（DeepSeek 也可用 `ai.deepseek.pricing` 覆盖内置价格）：

```toml
[ai.openai.pricing]
model = "与 ai.openai.model 完全一致的模型 ID"
currency = "USD"
input_per_million = "填写官方未缓存输入单价"
cached_input_per_million = "填写官方缓存输入单价"
output_per_million = "填写官方输出单价"
source = "https://openai.com/api/pricing/"
verified_at = "填写核对日期，例如 YYYY-MM-DD"
```

价格配置支持 USD 或 CNY，页面费用统一显示人民币；三个单价都要提供，可以为 0，但不能留空、填负数或无穷值。模型 ID 不一致时不套用其他模型价格。未配置单价不影响 AI 提取，只显示“本次费用暂不可估算”。价格与参考汇率在发起调用时记录，后续改配置不会重算已有调用的估算金额。

## 当前验证范围

已通过模拟 HTTP 响应与 Streamlit 页面测试验证两家接口的请求结构、参数证据、单位校验、超时/权限错误、人工确认及页面重跑不重复调用。未使用真实账户完成 API 联调；需要管理员配置密钥和模型后按上述步骤验证。

## 官方依据

- [DeepSeek API 首次调用](https://api-docs.deepseek.com/)：OpenAI 兼容地址及当前模型名。
- [DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode)：JSON 模式、空内容和长度限制的处理。
- [DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode)：显式关闭思考模式的请求参数。
- [OpenAI 开发者快速开始](https://developers.openai.com/api/docs/quickstart)：OpenAI API 配置入口。开发环境读取此页面时返回 403，具体模型权限与参数支持需要真实账户验证。
- [ChatGPT 与 API 分开计费](https://help.openai.com/en/articles/9039756-billing-settings-in-chatgpt-vs-platform)。
- [Streamlit Cloud Secrets 配置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)。
