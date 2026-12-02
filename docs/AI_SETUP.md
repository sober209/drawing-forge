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
```

密钥填入 Streamlit Cloud 控制台，不填在网站的公开设置栏、不发到聊天、不提交到 GitHub。
模板也在 `.streamlit/secrets.toml.example`。本地开发可复制为 `.streamlit/secrets.toml`，该真实配置文件已被 Git 忽略。

服务端也支持显式环境变量：`DRAWINGFORGE_DEEPSEEK_API_KEY`、`DRAWINGFORGE_DEEPSEEK_MODEL`、`DRAWINGFORGE_OPENAI_API_KEY`、`DRAWINGFORGE_OPENAI_MODEL`。只读取这些项目专用环境变量，避免误用其他开发工具的凭据。

## 配置后怎么验证

1. 刷新网站，在“设置”侧边栏确认对应服务显示“已配置”。这只表示配置字段完整，不代表密钥已经通过服务商验证。
2. 打开“需求与参数表”，在“需求识别方式”选择服务。
3. 输入一条不含公司敏感信息的完整底板需求，例如：安装底板，长度200毫米，宽度120毫米，板厚6毫米，四角通孔直径8毫米，孔心距边15毫米，Q235B，数量2。
4. 点“发送”，核对待确认参数和原文依据。展开“最近一次 AI 调用”查看所用模型和服务商返回的 token 用量。
5. 人工确认后点“确认参数并生成验收”，查看实际 DXF 的独立检查结果。
6. 分别验证缺单位、缺板厚、不支持的零件、明显不合理的尺寸。未知信息应提示补充或拒绝，不应自行填值。

只有“发送”会触发 AI 调用；切换外观、浏览页面或下载结果不重新调用模型。一次输入最多 4000 字，输出有长度限制，请求超时为 30 秒。请求失败保留此前参数，不把失败结果当作新的验收依据。

只发送本条需求文字，不发送已上传的 DXF、CSV 文件或整段聊天记录。仅在准备使用外部服务处理该文字时选择 AI 模式并发送。

DeepSeek 的参数提取关闭思考模式，减少简单提取任务的额外推理输出；没有启用搜索、文件或其他外部工具。

## 成本与常见问题

- API 按服务商规则计费。用量和费用以服务商账单为准；本应用不会依据未经验证的价格显示预计金额。
- 公网访客使用 AI 也会消耗网站管理员的额度。配置前应在服务商平台确认项目额度、余额和告警设置。
- 401：检查密钥是否正确、过期或已撤销。
- 402 / 429：检查余额、额度或请求频率。
- 400 / 404：检查模型 ID，以及模型是否支持当前接口和 JSON 输出。
- 超时或空 JSON：缩短需求后重试；不应自动给参数补默认值。
- 未配置 AI 时，继续选择“规则识别”，现有生成和验收入口仍可使用。

## 当前验证范围

已通过模拟 HTTP 响应与 Streamlit 页面测试验证两家接口的请求结构、参数证据、单位校验、超时/权限错误、人工确认及页面重跑不重复调用。未使用真实账户完成 API 联调；需要管理员配置密钥和模型后按上述步骤验证。

## 官方依据

- [DeepSeek API 首次调用](https://api-docs.deepseek.com/)：OpenAI 兼容地址及当前模型名。
- [DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode)：JSON 模式、空内容和长度限制的处理。
- [DeepSeek 思考模式](https://api-docs.deepseek.com/guides/thinking_mode)：显式关闭思考模式的请求参数。
- [OpenAI 开发者快速开始](https://developers.openai.com/api/docs/quickstart)：OpenAI API 配置入口。开发环境读取此页面时返回 403，具体模型权限与参数支持需要真实账户验证。
- [ChatGPT 与 API 分开计费](https://help.openai.com/en/articles/9039756-billing-settings-in-chatgpt-vs-platform)。
- [Streamlit Cloud Secrets 配置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)。
