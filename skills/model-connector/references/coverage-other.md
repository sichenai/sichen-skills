# 七家官方按量 API 的协议范围

2026-12-26 核对。下表只覆盖登记的型号与渠道。能用某种协议，还要看目标客户端能否按厂商要求发送密钥。本次核对了文档，未请求模型。已有实测日期另见公开模型表。

| 型号与渠道 | Responses | Anthropic Messages | 使用边界 |
| --- | --- | --- | --- |
| [GLM-5.2](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2) | 待核 | [x-api-key](https://docs.bigmodel.cn/cn/guide/develop/claude/introduction) | Messages 示例明确用了 5.2。[Responses 说明](https://docs.bigmodel.cn/cn/guide/develop/responses/introduction) 未确认该型号。 |
| [GLM-5.3](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3) | [Bearer](https://docs.bigmodel.cn/cn/guide/develop/responses/introduction) | [x-api-key](https://docs.bigmodel.cn/cn/guide/develop/claude/introduction) | 模型页明确列出三种协议和各自基址。这里使用按量渠道。 |
| [GLM-5.3-FlashX](https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5.3-flash) | 待核 | 待核 | 该页确认了调用名和 Chat 接口。未见另外两种协议的型号依据。Coding Plan 目前未开放 FlashX。 |
| [Kimi K3](https://platform.kimi.com/docs/guide/kimi-k3-quickstart) | [Bearer](https://platform.kimi.com/docs/api/responses) | [Bearer](https://platform.kimi.com/docs/api/messages) | 两份接口文档均明确列出 `kimi-k3`。用开放平台按量密钥，Kimi Code 订阅另行核对。 |
| [MiniMax-M3 国内站](https://platform.minimax.cn/docs/guides/text-models-matrix) | [Bearer](https://platform.minimax.cn/docs/api-reference/responses-create) | [Bearer](https://platform.minimax.cn/docs/api-reference/text-chat-anthropic) | 新域名 `api.minimax.cn` 对应 `minimax-m3-cn`。须明确选择，使用独立核对的按量密钥。M Plan 另有[订阅密钥](https://platform.minimax.cn/docs/m-plan/faq)。 |
| [DeepSeek Flash、V4 Pro](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) | [Bearer](https://api-docs.deepseek.com/zh-cn/guides/responses_api/) | [x-api-key 或 Bearer](https://api-docs.deepseek.com/zh-cn/guides/anthropic_api/) | 官方直连用 `deepseek-flash` 或 `deepseek-v4-pro`。Pro 保留历史实测的 x-api-key 写法。 |
| [MiMo V2.6 Flash、Pro](https://mimo.mi.com/docs/zh-CN/api/chat/openai-api-post) | [Bearer](https://mimo.mi.com/docs/zh-CN/api/chat/responses-post) | [Bearer](https://mimo.mi.com/docs/zh-CN/api/chat/anthropic-api-post) | 另列的 `api-key` 与 `x-api-key` 拼写不同。按量用 `api.xiaomimimo.com`，订阅另核[专属地址和密钥](https://mimo.mi.com/docs/zh-CN/price/tokenplan/quick-access)。 |
| [Gemini 3.8 Flash](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) | 待核 | 待核 | 已确认 [OpenAI 兼容 Chat](https://ai.google.dev/gemini-api/docs/openai) 与 [Gemini 原生接口](https://ai.google.dev/api/generate-content)。未见该型号的 Responses、Messages 官方接入依据。 |
| [GPT-5.6 Sol](https://developers.openai.com/api/docs/models/gpt-5.6-sol.md) | [Bearer](https://developers.openai.com/api/reference/overview/) | 待核 | 型号卡列出 Chat 和 Responses，未列 Anthropic Messages。总上下文 1,050,000，最大输入 922,000，最大输出 128,000。 |

**MiniMax 旧地址需要复核。** [原说明](https://platform.minimaxi.com/docs/api-reference/text-openai-api)已跳转至新站，[当前 Chat 接口](https://platform.minimax.cn/docs/api-reference/text-chat-openai)使用新域名。未找到旧域名 `api.minimaxi.com` 继续服务或停用的官方结论。旧条目只供识别，不能据新站文档断言旧域名支持三种接口，也不应直接把旧密钥发给新地址。
