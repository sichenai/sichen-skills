# OpenCode 与 OpenClaw

先确认本地目标、完整模型名、Key 发放渠道和配置文件。给不同渠道或套餐分配独立的 `mc-` 提供方编号和密钥环境变量。两款客户端都填基址，保留厂商要求的路径，去掉末尾的 `/chat/completions` 或 `/responses`。只填写环境变量名，确认运行客户端的进程能读取该变量。保持原有默认模型和权限设置。

## OpenCode

[全局配置](https://opencode.ai/docs/config/)一般在 `~/.config/opencode/opencode.json` 或 `opencode.jsonc`。项目和托管配置可能另有覆盖。遇到带注释、尾逗号或多个生效文件时，先核对实际来源，避免新增一份相互覆盖的配置。

- [V1](https://opencode.ai/v1/docs/providers/) 用 `provider`、`npm` 和 `options`，密钥引用写成 `{env:EXAMPLE_API_KEY}`。
- [V2](https://opencode.ai/docs/providers/) 原生格式用 `providers`、`package`、`settings` 和 `env` 数组。[V2 可读 V1 格式](https://opencode.ai/docs/migrate-v1/)，首次生成时采用两版都可读的格式。已使用 V2 的提供方表沿用 V2。

在目标项目打开 [`/models`](https://opencode.ai/docs/models/)，按提供方和型号核对。只为当前会话选择目标。若缺少模型，先查环境变量、项目设置和提供方策略。

## OpenClaw

用 [`openclaw config file`](https://docs.openclaw.ai/cli/config) 确认路径，常见位置为 `~/.openclaw/openclaw.json`。网关可能在另一台机器上，且[默认监听配置变更](https://docs.openclaw.ai/gateway/configuration)。写入前说明重载影响。遇到只读模式、JSON5 注释、外部引用时保留原文件，交付可手动合并的字段。不要直接改生成的模型缓存。

[自定义提供方](https://docs.openclaw.ai/gateway/config-tools/custom-providers) 位于 `models.providers`，密钥引用写成 `${EXAMPLE_API_KEY}`。确认网关服务能读取它。在网关所在环境执行 `openclaw config validate`。通过后用 [`openclaw models list --provider <提供方编号>`](https://docs.openclaw.ai/cli/models) 核对目录。加 `--refresh` 会触发提供方发现，事先说明并取得网络授权。若模型可见却不可选，核对[模型选择限制](https://docs.openclaw.ai/concepts/models/)，不要擅自扩大允许名单。

## 实际验证

两者都可生成 Chat Completions 或 Responses 配置。参数里的能力信息来自所选登记项。没有合计上下文证据时按已知输入上限保守配置。配置通过、目录可见、接口有效分别报告。获准后在无敏感上下文的新会话中选定 `提供方编号/完整型号`，发送简短测试并确认实际回复来自目标型号。工具与看图单独验证。
