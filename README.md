# sichen-skills

一组经过真实项目验证的 Claude Code / Agent Skills（SKILL.md 开放标准，兼容 Claude Code、Codex CLI、Cursor、OpenClaw 等 20+ Agent）。

这些 skill 都来自实际项目的长期使用打磨——不是玩具示例，是"跑通过的东西"。

每个 skill 的诞生与踩坑全过程，记录在 [斯晨的AI笔记](https://note.sichenai.cc/)（AI 实操手记系列）。

## 安装

### 方式一：npx（按提示选择目标 Agent 和安装范围）

```bash
npx skills add sichenai/sichen-skills
```

### 方式二：手动复制

```bash
git clone https://github.com/sichenai/sichen-skills.git
cp -r sichen-skills/skills/* ~/.claude/skills/
```

或逐个复制需要的 skill：

```bash
cp -r sichen-skills/skills/new-convo-handoff ~/.claude/skills/
```

### 方式三：单个文件

直接打开对应 skill 目录，复制 `SKILL.md` 到 `~/.claude/skills/<skill-name>/SKILL.md`，重启 Agent 即可。

## 更新

Skill 是静态文件，**无自动更新机制**——按你的安装方式手动更新：

- **npx 方式**：重跑 `npx skills add sichenai/sichen-skills`（每次拉取远端最新版，覆盖旧版）
- **手动复制**：`git pull` 后重新复制对应 skill 目录覆盖
- **单文件**：直接替换 `SKILL.md`

版本号在各 Skill 的文件头，model-connector 使用 `metadata.version`。model-connector 的自动接入需要安装完整目录，单独复制说明文件只提供手动操作指引。

例如把完整的 `model-connector` 文件夹放到 Codex 的 `~/.agents/skills/` 或 Claude Code 的 `~/.claude/skills/`。已有同名目录时先保留私人配置。重启会话后可以说“用 model-connector 给 Claude Code 加一个小米 MiMo Pro，我用中国区 Token Plan。先预览，保留原来的默认模型。” 不用把密钥发给助手。

## Skill 清单

| Skill | 一句话 | 适用场景 |
|---|---|---|
| [new-convo-handoff](./skills/new-convo-handoff/SKILL.md) | 上下文太长时，生成一份"指针式启动指令"，让新会话无需复述历史即可接手长项目；v2.0 支持跨智能体交接（环境差异/能力边界/回交接协议，经 WorkBuddy↔Zcode 实测验证） | 长项目接力、新开对话交接、跨智能体协作 |
| [first-principles](./skills/first-principles/SKILL.md) | 第一性原理分析模式：剥离假设→回到基本事实→从底层重建推理链 | 决策分析、方案评估、被类比带偏时 |
| [clarify-until-clear](./skills/clarify-until-clear/SKILL.md) | 反复澄清确认模式：只在"不问就很可能做错"时提问，最小充分提问，收敛后动手 | 需求模糊、意图不明、大任务启动前 |
| [browser-login-reuse](./skills/browser-login-reuse/SKILL.md) | 浏览器自动化登录态复用：Chrome 登录一次导出 storageState，之后跨会话注入复用，AI 替你操作需要登录的网站 | 控制台查额度、面板配置、表单提交、上传文件等事务性操作 |
| [adversarial-review](./skills/adversarial-review/SKILL.md) | 对抗性审查（AI 审 AI）：攻击者视角验收 AI 交付的方案/设计/代码——先核验交付真实性（需求缩水/虚假声明/幻觉依赖），再做四维破坏测试，输出带攻击路径和风险定级的报告 | agent 交付后验收、跨工具方案把关、交接文档核验 |
| [model-connector](./skills/model-connector/SKILL.md) | 按用途选模型、核对 Key 渠道，在 WorkBuddy、Codex CLI、Claude Code、OpenCode、OpenClaw 添加模型。前 3 种可按条件验证客户端对话。[范围与条件](./skills/model-connector/references/clients.md) | 找免费 API、接入第三方模型、排查原有连接、验证识图与工具能力。覆盖范围见[公开模型表](./skills/model-connector/models_registry.json)。 |

## 设计原则

- **指针优先，禁止复制**：交接类 skill 只给"读哪些文件 + 隐性规则 + 时效自检"，不复制真源内容——复制即产生第二真相源。
- **澄清是投资不是美德**：每个问题先过"不问是否会做错"的判断，不为澄清而澄清。
- **跑通过才发**：每个 skill 都经过真实项目验证，非概念拼凑。

## 兼容性

SKILL.md 开放标准（Anthropic 2025-12 发布），兼容 Claude Code、Codex CLI、Gemini CLI、Cursor、OpenClaw、Copilot、OpenCode 等。

## 许可证

MIT License。详见 [LICENSE](./LICENSE)。

## ❤️ 觉得好用？支持一下

如果哪个 skill 帮你省了时间，点个 **Star** 就是最好的支持——能让更多 Agent 用户搜到这里。

## 💬 交流与反馈

有哪一步没跑通，或想交流实测经验，可以用 QQ 扫码加我。

<div align="center">
  <img src="assets/qq-contact.png" width="220" alt="斯晨的 QQ 二维码" />
  <p><sub>手机上可保存二维码，再用 QQ「扫一扫」从相册识别。</sub></p>
</div>

- **GitHub Issues**：skill 报错、兼容性这类具体技术问题，最适合在这里提；附上 Agent 类型、报错原文和复现步骤，定位最快。
- **笔记网站**：[note.sichenai.cc](https://note.sichenai.cc/)——每个 skill 踩坑与打磨的完整过程都在「AI 实操手记」系列，动手前值得先读对应一篇。

> 以上渠道都由本人维护；开源用爱发电，提问给足上下文、交流当朋友处，效率最高。
