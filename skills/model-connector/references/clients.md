# 选择客户端、渠道和启动方式

命令相对本 Skill 的完整目录执行，使用 Python 3。Hermes 自动写入另需 PyYAML，缺少时仍提供配置片段。用 `python3 -B scripts/connect.py --help` 查看选项。环境变量只填写名称，如 `--key-env DEEPSEEK_API_KEY`。密钥由用户在本机安全设置，当前进程不可见时引导从设置好该变量的终端重启。不要把密钥写到命令、项目文件或聊天里。

## 渠道和型号

- `--id` 选已确认的登记项。方舟需要 `--endpoint-id` 传用户真实接入点编号。私有表在本机使用 `models_registry.local.json`，避免在多人共用或只读的分发目录保存。私有中转用 `--confirm-relay-url` 明确确认预览的完整 HTTPS 请求地址，单独登记的官方套餐用 `--confirm-channel-url`。确认前仅预览。
- [小米 MiMo](https://mimo.mi.com/docs/zh-CN/price/tokenplan/quick-access) 的官方 V2.6 Pro / Flash 用 `--mimo-plan payg` 选按量，变量默认 `MIMO_API_KEY`。Token Plan 按用户控制台的地址选 `cn`、`sgp` 或 `ams`，变量默认 `MIMO_TOKEN_PLAN_KEY`。不靠所在地猜地区。已知套餐时不要再问。不要从账号或浏览器提取密钥。
- 如果用户要同时接两种小米渠道，分别预览和配置。Codex、Claude Code、OpenCode、OpenClaw、ZCode、MiMo Code 和 Hermes 使用独立名称。WorkBuddy 按型号区分，已有同名不同渠道时停止，保留原条目。对于本地已有的小米自定义渠道，按独立登记项核实，不再加 `--mimo-plan`。
- 对固定模型平台、非本机或不支持的设置表单，用 `--client params` 加实际 `--protocol chat`、`responses` 或 `messages` 提供字段。交付型号、基址或完整地址、鉴权方式、能力依据、限制与核对日期。只有明确允许带密钥验证时才加 `--verify`。

## Codex CLI

[独立配置](https://developers.openai.com/codex/config-advanced/#profiles)适用于支持 `<名称>.config.toml` 的 CLI（0.134.0 起）。本入口为模型写入独立的提供方、密钥变量名、[Responses 接口](https://developers.openai.com/codex/config-reference/)和本地模型目录，先在 `CODEX_HOME` 查找，否则使用 `~/.codex`。不改原来的 `config.toml`，不自动开启搜索、电脑操作或外部工具。旧版或受管配置需核对客户端限制。

例如预览 `python3 -B scripts/connect.py "deepseek flash" --client codex`，获准后加 `--write`。按结果的 `select` 在终端启动，如 `codex --profile mc-deepseek-v4-1-flash`。原来的 `codex` 启动方式不变。独立配置的测试不能证明桌面端或 IDE 默认会切换。

[小米的 Codex 说明](https://mimo.mi.com/docs/zh-CN/integration/codex-configuration)要求适配其工具格式。小米模型目录启用 Responses Lite。对于[DeepSeek](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/codex/)与小米均在本机生成最小目录，不下载或执行厂商安装脚本。目录只描述所选型号，实际工具能力另验。

## Claude Code CLI

[独立设置](https://code.claude.com/docs/en/cli-reference)位于 `CLAUDE_CONFIG_DIR` 或 `~/.claude` 下的 `model-connector/`。原登录、默认模型及全局 settings.json 不变。Claude Code 的 [env 不展开 shell 变量](https://code.claude.com/docs/en/env-vars)，因此文件只存模型选项。启动器为新进程设置正确的地址与凭证。不要单独把这个文件当成完整的认证配置。

保存后请把返回的 `select` 启动命令交给用户，保留脚本目录。用户可在自己的终端运行，以下为示例。首次写入需事先授权，交互启动和自动发测试消息分开。启动时保留基础终端变量，不传递其他服务的密钥变量，原有自定义环境、用户与项目设置可能不会加载。已在 Claude Code 内时先另开终端。

```sh
python3 -B scripts/connect.py "mimo pro" --client claude-code --mimo-plan cn --write
python3 -B scripts/connect.py "mimo pro" --client claude-code --mimo-plan cn --launch
```

[小米](https://mimo.mi.com/docs/zh-CN/integration/claudecode)和 [DeepSeek](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/claude_code/)各有 Messages 地址。仅用对应厂商发放的密钥。认证、型号别名或网关限制以渠道说明与实际会话为准。

## WorkBuddy / CodeBuddy

预览 `python3 -B scripts/connect.py "deepseek flash" --client workbuddy`。若 `~/.workbuddy/models.json` 和 `~/.codebuddy/models.json` 同时存在，用 `--host-config` 指定确认过的文件。缺文件时先打开客户端确认格式。脚本仅修改所选条目和必要的可用列表，未知格式、重复 ID、同名凭证冲突或并发修改会停止写入。

- 数组保留已有密钥。新增条目在客户端本机填密钥。
- [对象格式](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/workbuddy/)要求 `models` 和 `availableModels` 两个列表。支持引用时给新条目加 `--key-env DEEPSEEK_API_KEY`，只写变量引用，验证时再传同一变量名。若桌面版不展开变量，在本地客户端填写密钥。
- 既有 `fast_connect.py inspect/fix/verify/run` 用法保留。需要恢复编号与续测时使用 `connect.py`，旧脚本直调不提供这两项功能。旧入口的 `run` 默认会登记成功的接口验证，用 `--no-book` 关闭。跨客户端入口不自动回写公共表。非默认路径不凭本机 CodeBuddy 列表宣称实聊成功。

## Cursor

按 [Cursor 的 API Keys 设置](https://cursor.com/docs/settings/api-keys)确认当前版本支持的服务商和模型，再在本机按当前界面保存或验证。使用前说明请求可能经过 Cursor 服务。只有当前界面确实提供对应基址设置时才填基址。用新聊天选定型号并核对回复，不推断所有补全或后台功能都能用自带密钥。不要修改客户端内部数据库。
