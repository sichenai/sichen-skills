# Xiaomi MiMo 桌面版与 MiMo Code

先看用户要给谁加模型。桌面版选 `mimo-desktop`，终端的 MiMo Code 选 `mimocode`。两者可把整个 `model-connector` 目录放在 `~/.agents/skills/`。未发现时检查[桌面兼容目录偏好](https://github.com/XiaomiMiMo/MiMo-Code/blob/main/docs/compose/spec/skill-external-root-defaults.md#L150-L177)或 [MiMo Code 技能路径与权限](https://mimo.xiaomi.com/zh/mimocode/skills)。能找到技能只说明说明文件已加载。

## 桌面版

- 使用小米[按量服务或 Token Plan](https://mimo.mi.com/docs/zh-CN/integration/mimo-desktop)时，如果「模型」里有「一键关联」，由用户自己选对应渠道并确认授权。不想关联账号也可在客户端手填。两种密钥不能混用，订阅还需核对控制台所在地区。
- 第三方模型从「模型」的「添加供应商」进入，确认当前版本支持相应提供方和协议。按预览填写基址、模型 ID，密钥只在本机输入。脚本不修改桌面配置、不读取登录凭证、不调用关联接口。
- 新建对话，手动选定提供方和模型，避开会自行选模型的 Smart。经用户同意后发一句简短测试，核对实际使用的模型和回复。终端验证不能证明桌面已接通。

## MiMo Code

脚本为[自定义提供方](https://github.com/XiaomiMiMo/MiMo-Code/blob/main/README.zh.md#L458-L494)添加 Chat Completions 模型，使用 `{env:变量名}` 引用密钥，保留默认模型、已有提供方和权限限制。预览先看目标文件。通常是 `~/.config/mimocode/mimocode.jsonc` 或同目录的 `mimocode.json`。若设置 `MIMOCODE_HOME`，则在其 `config/` 下。项目配置还可能覆盖[用户设置](https://mimo.xiaomi.com/zh/mimocode/config-files)。

遇到多份配置、同名冲突或格式不明，保留原件。只给本次的新增片段和核对方法，不让用户贴出配置。手动合并时，把片段里新提供方放到现有 `provider` 内，已有同名项先核对渠道。也可在 [`/connect`](https://mimo.xiaomi.com/zh/mimocode/models-provider) 中选择自定义提供方。

让启动 MiMo Code 的终端能读取专用密钥变量。用 [`mimo models <提供方编号>`](https://mimo.xiaomi.com/zh/mimocode/cli-options) 核对准确型号。再开新会话，输入 `/models` 选择返回的 `select`，获准后测试一句。模型出现在列表、接口验证通过和客户端实际对话分别报告。
