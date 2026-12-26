# 阿里云、腾讯云与火山方舟接入范围

2026-12-26 核对官方资料。本次没使用真实密钥。表内新增的是文档支持的组合，账户可用性和客户端回复仍需分别验证。

## 阿里云百炼

三项都使用华北 2（北京）按量 API Key。[地址表](https://help.aliyun.com/zh/model-studio/base-url)和[地域说明](https://help.aliyun.com/zh/model-studio/regions)确认共享域名 `dashscope.aliyuncs.com` 仍可用，2026-09-30 起不再增加新特性。生产环境可选择本人业务空间的专属域名，需先核实 Workspace ID 与密钥归属。本表使用共享域名，不能混用 Token Plan 或 Coding Plan 的地址和密钥。

- [qwen3.8-max](https://help.aliyun.com/zh/model-studio/qwen3-8-max) 支持[聊天接口](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)、[Codex](https://help.aliyun.com/zh/model-studio/codex) 的 [Responses](https://help.aliyun.com/zh/model-studio/compatibility-with-openai-responses-api) 和 [Claude Code](https://help.aliyun.com/zh/model-studio/claude-code) 的 [Messages](https://help.aliyun.com/zh/model-studio/anthropic-api-messages)。前两者使用 `/compatible-mode/v1` 和 Bearer，Messages 使用 `/apps/anthropic` 和 Bearer 或 x-api-key。不要用停止维护的旧 Responses 路径。Messages 路径不提供模型列表。
- [qwen-plus](https://help.aliyun.com/zh/model-studio/qwen-plus) 列入 Messages，未列入完整 Responses 兼容名单。[qwen-max](https://help.aliyun.com/zh/model-studio/qwen-max) 未列入这两份名单。基础文本兼容不足以承诺 Codex 支持。这两个旧调用名[计划于 2026-12-30 停止新购，2027-03-01 停服](https://help.aliyun.com/zh/model-studio/model-depreciation)，先核实账户是否已开通。

## 腾讯云

- [原混元平台于 2026-09-30 停服](https://cloud.tencent.com/announce/detail/2287)。[迁移指南](https://cloud.tencent.com/document/product/1823/131382)明列 `hunyuan-turbos-latest` 无法原样迁入 TokenHub，已移到退役表。
- 腾讯云旧域名 `api.lkeap.cloud.tencent.com` 的两条 DeepSeek 登记保留历史实测，暂停自动接入。查不到旧地址当前仍有效的官方保证。不要转移旧密钥。确认用户使用[广州通用 Token Plan 个人版](https://cloud.tencent.com/document/product/1823/130060)，再选择新的独立提供方。套餐[接口文档](https://cloud.tencent.com/document/product/1823/142862)列出三种地址和 Bearer 鉴权，另见 [Codex](https://cloud.tencent.com/document/product/1823/130071)、[Claude Code](https://cloud.tencent.com/document/product/1823/130070)。
- Pro 原厂直供使用 `deepseek/deepseek-v4-pro-0813`。不能去掉斜杠前的厂商名。Flash 原厂直供使用 `deepseek/deepseek-flash`。旧 [0731 调用名已静默升级](https://cloud.tencent.com/announce/detail/2516)。新套餐表标注 1017，API 文档示例为 1214，不能据此锁定上线版本。点名旧版时由用户决定是否改选。

## 火山方舟

[模型列表](https://console.volcengine.com/ark/region:cn-beijing/docs/model-list)列出 Seed 2.1 Pro 的 260628 和 260915，窗口分别为 256K 和 1024K。北京按量的 [Chat](https://console.volcengine.com/ark/region:cn-beijing/docs/chat-api)、[Responses](https://console.volcengine.com/ark/region:cn-beijing/docs/create-model-responses-api) 和 [Messages](https://console.volcengine.com/ark/region:cn-beijing/docs/messages-api) 均允许传入在线推理接入点 ID。前两者基址以 `/api/v3` 结尾，使用 Bearer。Messages 用 `/api/compatible` 和 x-api-key。本登记保留 `--endpoint-id`，先核对用户自己的接入点绑定的具体版本。不要套用 Agent Plan 和 Coding Plan 的密钥。
