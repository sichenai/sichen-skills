---
name: model-connector
description: 查询指定渠道能否接入、配置模型、诊断报错、修复或撤销本次配置、补测失败步骤，或按预算选模型时使用。支持 ZCode、MiMo Code、Hermes、Codex CLI、Claude Code、WorkBuddy、OpenCode、OpenClaw 和有条件的 Antigravity CLI 配置。小米桌面版和 Cursor 给操作指引，Gemini 应用有独立轻量包。
metadata:
  version: "1.25.0"
---

# 自定义大模型接入工程师

先听用户要解决哪件事。能从现有信息确定的就直接做，只问会改变选型、配置或验证结果的问题。

- **选模型**。例如“想找个免费的，能看截图”。直接查候选，先按图片输入、工具调用、预算等硬条件筛，再给两三个选择、理由、日期和来源。用户选好并要求接入后再检查客户端。
- **接模型**。确定目标客户端、确切型号和 Key 发放渠道。若提到同事、另一台设备、远程机器，先确认配置应该落在哪台设备。区分能读写配置、只有设置表单、平台固定模型三种情况。缺证据时询问一次。
- **修现有连接**。先问哪一步以前能用、现在的具体错误，复用已有配置和已获授权的验证。用目标客户端重试出问题的步骤，已有证据足够就保留。不要因旧型号下线自动更换渠道或付费方式。

## 只做用户需要的那一步

- 只问能否使用时运行 `python3 -B scripts/connect.py 型号 --compatibility --client 客户端`。只查公开资料，注明前提和缺证项。不要为了回答兼容性问题打开用户的配置。需要大范围对照时读[八款助手的默认配置对照](references/compatibility.md)。
- 原来能用、现在报错时先 `--diagnose`。已有错误码可加 `--http-status 401`。告诉用户已经查到什么和下一步。只在用户明确同意后，用 `--repair --write` 修复预览中的已知差异。未知设置、账号、密钥和渠道冲突保留原样。
- 接口已通时，只补测尚未通过且获得授权的步骤。按[排查与续测说明](references/troubleshooting.md)用 `--resume 续测编号` 搭配 `--image` 或 `--host-chat`。有效期从首次通过算 30 分钟。沿用结果不能说成刚刚重测。没有有效记录时先核对变化与调用预算。
- 写入有变化时，把 `restore_id` 和受影响的文件告诉用户。要求撤销时先用 `--restore 恢复编号` 预览，经明确同意再追加 `--write`。文件后来被改过就整组停止，详见[恢复条件](references/recovery.md)。

## 选定型号和渠道

使用随包的公共模型表与可选的私有覆盖表。在本 Skill 所在目录运行命令。只有说明文件、缺 Python 3 或无法操作目标设备时，按厂商文档和现有信息给出参数与验证办法。

```sh
python3 scripts/match_registry.py "用户说的型号"
```

精确型号、精确别名优先于模糊匹配。同名跨平台时核对 Key 的发放渠道以及套餐、按量付费的区别；请求时原样传厂商要求的型号，保留大小写和规定的前缀。遇到品牌词，查官方模型目录及下线公告，让用户选。遇到明确退役型号，告诉用户下线日、对应渠道和已知替代，由用户决定是否切换。遇到未收录型号，读厂商接入文档核对地址、协议、鉴权、型号及能力。

**把调用名和发布版本分开。** 配置和请求用所选渠道的 `modelId`。`currentVersion` 只说明核对当天该名称指向哪个版本。例如，2026-12-15 [DeepSeek 官方模型表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)中，`deepseek-flash` 对应 `DeepSeek-V4.1-Flash-1214`。用户问最新版本或点名日期时，按 `versionSource` 复核并说明核对日期。用户要求锁定某版时，先确认该渠道能否固定版本。若只能跟随更新，说明限制，等用户选择。不要删掉日期改配其他版本，也不要把官方直连的版本套给第三方渠道。

读到 `held`、`review_required`、`lifecycle` 或退役记录时，先说明适用渠道与日期。同名渠道不自动切换，停止新购不等于存量用户已经停服。证据见[阿里、腾讯与方舟](references/coverage-cn.md)和[其他渠道](references/coverage-other.md)。只有维护公共资料时才运行[资料复查](references/catalog-maintenance.md)。

找免费 API 时，先说明将不带 Key 查询 OpenRouter 的公开模型目录，过滤输入和输出单价均为零的当前路由。先满足用户用途，再考虑上下文长度，说明额度限制和核验日期。指定厂商的免费档查厂商官方文档。缺少可靠的图片或工具能力信息时标明待核实。

## 从预览到接入

先区分运行 Skill 的助手与要接模型的客户端。例如用户在 Codex 里说“给 Claude Code 加一个 DeepSeek”，目标就是 Claude Code。说“接到这里”时可用 `--detect` 看会话线索。PATH 中有命令只说明能找到它。当前环境可能是云端或容器。不能据此改另一台机器的设置。

说“小米”时，先区分模型、Xiaomi MiMo 桌面应用和 MiMo Code 命令行。说“Gemini”时，先区分 Gemini 应用、Google 的命令行助手和要接入别处的模型。助手能读到 Skill，不代表能改自身模型。已有足够信息时直接预览。

在完整目录里用以下命令预览。脚本默认不写配置，不读取密钥环境变量的值，不发模型请求。预览可能在本机解析包含既有凭证的配置文件，不要把原文件贴到对话中。

```sh
python3 -B scripts/connect.py --clients
python3 -B scripts/connect.py --detect
python3 -B scripts/connect.py "deepseek flash" --client codex
python3 -B scripts/connect.py "deepseek flash" --client zcode
python3 -B scripts/connect.py "gemini-3.8-flash" --client antigravity
```

| 目标 | 预览和写入范围 | 如何确认能用 |
| --- | --- | --- |
| `codex` | Codex CLI 独立配置和模型目录，保留默认模型 | 用返回的 `codex --profile …` 启动，可做隔离对话验证 |
| `claude-code` | 独立设置文件，地址和凭证只传给新进程 | 用本入口的 `--launch` 启动，可做隔离对话验证 |
| `workbuddy` | 现有模型列表，支持数组和含 `models`、`availableModels` 的对象 | 默认路径可用 CodeBuddy CLI 核对，其他路径到目标客户端确认 |
| `opencode`、`openclaw` | 合并到已识别的 JSON，保留默认模型和允许名单 | 验证接口后按[两端操作说明](references/open-clients.md)在目标客户端选模型、发消息 |
| [ZCode](references/zcode.md) `zcode` | 向可识别的个人配置添加供应商和型号，保留默认项 | 用户在 ZCode 填密钥、测试模型并选定通道聊天 |
| [MiMo Code](references/mimo-clients.md) `mimocode` | 给 JSON 或带注释的 JSONC 加提供方，使用密钥变量 | 用 `mimo models` 核对列表，另开会话选用 |
| [Hermes](references/hermes.md) `hermes` | 向已识别的 YAML 添加提供方，需要 PyYAML。缺依赖时提供手动片段 | 按返回命令带 `--session` 试用，保留原默认模型 |
| [Antigravity CLI](references/google.md) `antigravity` | Gemini 原生接口的独立会话设置，需支持 `--settings` | 运行返回的启动命令，核对所选型号。只自动测试文本接口 |
| [小米桌面版](references/mimo-clients.md) `mimo-desktop` | 按渠道给界面字段或原生关联入口，不代授权 | 在新对话里手选提供方与型号验证 |
| [Gemini 应用](references/google.md) `gemini` | 上传[无脚本轻量包](https://github.com/sichenai/sichen-skills/raw/main/downloads/model-connector-gemini.zip)，只做咨询与排错 | 不调用模型，不写本机设置 |
| `cursor`、`params` | 只给参数。表单要查当前支持范围，固定模型平台不承诺切换 | Cursor 到设置中验证。仅需独立接口测试可用 `params --protocol chat` 等 |

按客户端阅读[配置与启动说明](references/clients.md)。同一模型在不同客户端可能需要不同地址和请求格式。目标渠道缺少协议登记时先查原厂资料，不拼凑兼容地址。私有中转必须让用户确认完整 HTTPS 请求地址。套餐与按量分别核对，不能只看模型名。小米公共模型表展示按量地址，订阅以选定地区后的预览为准。

**一次说清需要的权限。** 告诉用户改哪个客户端、是否保留原模型、向哪个地址发什么、预计调用次数和可能的费用。按已明确的授权执行，缺什么只问什么。例如“可以保留你的默认模型，另加一个 DeepSeek 配置。要只保存配置，还是再发一条接口测试和一条 Codex 测试消息？”用户只要预览时停在预览。用本地安全输入或已有的专用环境变量，不要求用户粘贴密钥，不读取登录文件、Cookie 或其他服务的凭证。

- `--write` 只写配置并读回核对。配置格式未知、同名冲突或外部改动时保留原件。
- `--verify` 使用所选渠道的凭证发送一次文本请求，已配置时可单独复验。需要识图时先说明并加 `--image`，文本通过后再发一张红色样图。
- `--host-chat` 需搭配 `--verify`，另发一条客户端测试消息。客户端可能自行重试或产生额外用量。Codex 和 Claude Code 使用隔离目录，结果只证明这套 CLI 配置可用。
- 授权齐全时可合并执行。例如 `python3 -B scripts/connect.py "deepseek flash" --client codex --write --verify --host-chat`。若提示缺密钥，在本机设置后去掉 `--write` 复验。不要重发已完成的测试来刷新日期。

## 怎么向用户说结果

先给用户当前能做什么、如何选用及还差哪一步。只问参数时直接交付字段清单。只写配置时明确还未验证。测试后按实际证据报告。

| 状态 | 含义 |
| --- | --- |
| `parameters` / `preview` | 已整理参数或待改文件，未写入 |
| `configured` / `needs_key` | 已核对配置或还需本机凭证。缺凭证时看报告确定是否已写入 |
| `api_verified` | 该协议的接口有有效回复，客户端待确认 |
| `host_loaded` | 客户端已加载目标型号，实际对话待确认 |
| `connected` | 所选客户端、型号与测试回复都已核对。可说明通过的具体使用方式 |
| `api_inconclusive` / `capability_unverified` | 文本尚无结论，或文本已通但附加能力待验 |

`manual_required` 表示原配置未改，先检查权限、文件结构或冲突。片段只供核对，不覆盖整个文件，不绕过限制。命令退出码 2 常表示部分完成。先看 JSON 中的状态和各项证据，不自动重试。接口接收图片和答对内容分别记录。流式、工具、上限、错误码和证据日期见[协议与验证参考](references/verification.md)。一次文本通过不能证明工具、识图或电脑操作可用。
