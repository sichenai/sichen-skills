# 协议、能力与验证

## 用哪个地址和协议

从厂商官方渠道确认 API 基址还是完整请求地址、端点协议、HTTP 鉴权方式、模型名和生命周期。WorkBuddy 的 Chat Completions 配置使用完整请求地址；其他客户端可能需要基址。厂商直连、云托管、私有中转以及一个厂商的订阅和按量渠道可能各有独立的 Key、端点和模型名。查当前文档后再填。图片输入、图片生成、视频、工具调用和推理是不同能力，逐个按确切型号核对。

遇到协议不匹配时，先查厂商是否提供目标客户端所用协议及对应的型号。Claude Code 需要核对 Anthropic Messages；Codex 配置第三方模型时核对 Responses 支持及官方接入办法。环境变量可指向已有兼容端点；需要协议转换时给出参数卡，说明仍需兼容服务。不同协议的验收须由相应客户端或协议请求完成。

## DeepSeek 官方 Flash 接入示例

2026-12-15 核对[官方模型表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，以下三种方式的 API 模型名均为 `deepseek-flash`。所列地址只适用于 DeepSeek 官方 Key。使用前按目标客户端区分基址和完整请求地址。

| 客户端 | 配置 | 验证要点 |
| --- | --- | --- |
| [WorkBuddy / CodeBuddy](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/workbuddy/) | Chat Completions 完整地址 `https://api.deepseek.com/v1/chat/completions`，Bearer 鉴权 | 先确认配置结构。支持原有数组，或同时有 `models` 与 `availableModels` 的对象。其他结构只提供参数。 |
| [Codex](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/codex/) | `base_url` 填 `https://api.deepseek.com`，`wire_api` 填 `responses`，Bearer 鉴权 | [Responses](https://api-docs.deepseek.com/zh-cn/guides/responses_api/) 请求发往 `/responses`。多轮对话由客户端带上历史，不能依赖 `previous_response_id`。 |
| [Claude Code](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/claude_code/) | `ANTHROPIC_BASE_URL` 填 `https://api.deepseek.com/anthropic`，在本地设置 `ANTHROPIC_AUTH_TOKEN` | [Messages](https://api-docs.deepseek.com/zh-cn/api/create-message/) 客户端会追加 `/v1/messages`，HTTP 支持 `x-api-key` 或 Bearer。官方示例里的 `[1m]` 只用于客户端配置。 |

`probe.py` 的 `--protocol chat|responses|messages` 分别对应以上三种协议，传完整请求地址。按所选渠道用 `--auth bearer` 或 `--auth x-api-key`。Messages 会附带版本头。凭证请求拒绝重定向。接口和客户端分开验收。

[1214 公告](https://api-docs.deepseek.com/zh-cn/news/news261214/)提到并行工具调用和自动电脑操作。核验前者时，检查客户端能否处理同一轮的多次调用。Chat Completions 的每个调用都要按 [tool_call_id](https://api-docs.deepseek.com/zh-cn/guides/tool_calls/) 分别回传结果。一次工具探测无法确认并行执行。[自动电脑操作](https://api-docs.deepseek.com/zh-cn/guides/computer_use/)还需要客户端工具和用户授权。DeepSeek 的 Responses API 会忽略内置的 `computer_use` 工具。单凭模型接通或识图成功，不能报告已能操作电脑。

## 探测范围和成本

- 已实测且没有近期异常的型号做一次最简文本请求。用户明说跳过时，标明已验证日期和本次空缺。用户选择了识图时另外测图片。参考当前项的验证日期，不能用一次文本复验刷新全能力保证。
- 查到退役公告、复核到期或近 90 天缺可靠记录时，先核实官方目录。遇到 400、404、图片或工具故障时针对失败项复查。只有文档或估算、私有覆盖改了地址或型号、或用户要求全面验证时，补测输入、输出、图片和客户端实际请求形态。告诉用户预计调用次数，全量通常数次，二分上限另计。配额紧张时先确定预算。
- `probe.py smoke` 核实所选协议的可见回复，`smoke --stream` 检查流式消息中的文本，`image` 核对红色样图答案，`tool` 检查工具调用字段。流式结果只有心跳或结束帧时，文本输出待验；图片答错时，识图效果待验。独立运行带凭证的探针，使用 `--key -` 从安全本地输入读取，并传从渠道清单或已确认的私有端点取得的 `--expect-domain`。
- `output-limit` 验证指定的最大输出参数是否被接口接受。短回复只能证明参数被接受。参数被明确拒绝时才进行二分，最多八轮；没收敛时记录区间。上限探测只支持 Chat Completions。独立探针默认在 429 后按 2、8、30 秒退避。只授权一次时，对文本、图片、工具加 `--no-retry`。新入口已为每项加此限制，限流时停止。
- `context-metadata` 是无需 Key 的公开目录查询。查上下文时区分总窗口、输入和输出，合计上限要预留输出。需要读错误提示披露的边界时，可额外跑 `input-limit`；先明确预计 token 成本，大于 50,000 的输入需要 `--confirm`。对窗口仍无可靠数据时注明估值来源及适用局限。
- 宿主日志或 CLI 只能提供所在层级的证据。外部 WorkBuddy CLI 可使用 `CODEBUDDY_FORCE_LITE_WB_BUNDLE=1`。命令行环境连续两次失败就交付已有结果，外部进程单次限时。需留待补测时，在用户授权的本机记录中只记脱敏结论。多次接同型号时复用本次会话里仍适用的结果。

## 根据报错定位

| 现象 | 检查 |
| --- | --- |
| 401 / 403 | 发卡方、套餐与按量端点、鉴权头和账户权限。 |
| 404 型号不存在 | 官网下线公告、完整模型名及前缀、用户自己的接入点 ID。优先给原渠道的官方替代。 |
| 400 参数被拒 | 错误体点名的字段、参数单位、实际协议和流式形态。 |
| 429 | 记录限流并退避。额度不足不能推断模型能力。 |
| 5xx | 端点故障，可在原先同意的预算内复查一次。 |
| 接口可通，客户端不能用 | 客户端能否看到条目、加载的是哪份配置、发出的型号以及客户端协议。UI 保存或重启后条目消失时，可改用其设置表单。 |

## 登记实测

厂商用同一调用名持续发布新版本时，保留 `modelId`，把完整发布名记在 `currentVersion`，同时填写文档地址 `versionSource` 和查阅日期 `versionCheckedOn`。如发布名以连字符加四位日期结尾，可在 `versionPrefixes` 填允许的简称前缀。匹配器只用当期日期生成精确别名。换版时更新版本和依据，旧日期不要留在通用别名里。文档核对日期与 `lastVerified`、`probeVerifiedOn` 分开，模型列表的展示名也可能省略日期。

多个备用协议分别记录在 `altProtocols` 数组中，每项写明协议、基址、鉴权方式和验证状态。旧表的单项 `altProtocol` 仍可使用。核对文档只记为 `documented-未实测`。

公开注册表收录有公开注册渠道的端点。自配中转和账户专属信息仅保存在私有配置中；私有覆盖表不进入分发包。记录可复核的型号、证据来源、实测项目和日期，区分 API 名与本地登记名。写前重新读取目标，冲突则保留外部修改。探测失败和仅咨询均不刷新“已验证”日期。免费性质标明核验日期，历史价格与套餐额度须重新查询。
