# Gemini 应用、Antigravity CLI 和 Gemini 模型

先问清用户想在哪个助手里操作。“在 Gemini 里查模型”“给 Antigravity CLI 加模型”和“把 Gemini 接到别的助手”走三条路径。

## Gemini 应用

Gemini 应用在 Mac、网页等端支持 Skill。[Google 的上传要求](https://support.google.com/gemini/answer/17094296?co=GENIE.Platform%3DDesktop&hl=zh-Hans)规定脚本不能向外发请求。下载[轻量 ZIP](https://github.com/sichenai/sichen-skills/raw/main/downloads/model-connector-gemini.zip)，在支持上传的账号里打开「Skill → 创建 → 上传」，直接选 ZIP，检查内容后创建。若当前设备缺少上传入口，改用网页版。更新时替换整个轻量包。

包里只有根目录的 `SKILL.md` 和 `models.json`，用于选型、整理设置字段和根据脱敏报错排查。不要上传本机安装目录，不填真实密钥。示例：“用 model-connector 帮我整理给 ZCode 接 DeepSeek Flash 的参数。我在 DeepSeek 官网申请的密钥，告诉我在哪填就好。” 这不会更改 Gemini 应用的模型或其他客户端的设置。

在其他助手中用 `python3 -B scripts/connect.py --client gemini` 取得轻量包地址。带型号时，给出的参数只供目标客户端参考。Gemini CLI 和 [Antigravity CLI](https://antigravity.google/docs/skills/) 可从 `~/.agents/skills/model-connector/` 读取完整版，能否运行取决于当前权限。

## Antigravity CLI

只有使用 [Gemini API Key 的本地模式](https://antigravity.google/docs/install/?tab=cli)才走这条路径。先用 `agy --help` 核对支持 [--settings 和 --model](https://antigravity.google/docs/cli/reference/)。示例在 Skill 文件夹中运行，依次是预览、授权后另存会话设置、用户从终端单独启动。

```sh
python3 -B scripts/connect.py gemini-3.8-flash --client antigravity
python3 -B scripts/connect.py gemini-3.8-flash --client antigravity --write
python3 -B scripts/connect.py gemini-3.8-flash --client antigravity --launch
```

原 `settings.json` 和账号登录方式不改。文件放在 `~/.gemini/antigravity-cli/model-connector/`。启动时只把选定密钥交给新进程，用本次设置的 `modelProvider` 和 `customModelsConfig` 选型号。官方直连从本机专用变量 `GEMINI_API_KEY` 读取。进入会话后检查 `/model`，再获准发送测试。原来的 `agy` 命令仍用原配置。

独立 `--verify` 向 [generateContent](https://ai.google.dev/api/generate-content) 发一次文本请求，只说明接口是否回复。此模式不支持 `--image` 或 `--host-chat`。本版按官方 [settings 结构](https://antigravity.google/schemas/v1/settings.json)验证，未完成真实 agy 联调。若本地版本不认会话配置，停止并核对客户端。

只有经确认支持 Gemini 原生请求的服务才可指定为兼容端点。私有表用独立登记项，`channel` 为 `private-relay`，`protocol` 为 `gemini-native`，`auth` 为 `x-goog-api-key`，`url` 必须是 HTTPS 主机根地址。核对 `modelId` 和密钥发放方，再用 `--confirm-relay-url` 确认预览中的完整请求地址，指定独立密钥变量。禁止向其复用 Google 官方密钥。只有 Chat、Responses 或 Messages 的服务不能直接这样接。

## 给其他助手加 Gemini 模型

例如 `python3 -B scripts/connect.py gemini-3.8-flash --client zcode` 走 Google 的 [OpenAI 兼容接口](https://ai.google.dev/gemini-api/docs/openai)。预览里的 `base_url` 和 `url` 分别是填写基址和发送请求的完整地址。能力参考[官方型号说明](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash)，具体兼容性需另验。这不会替换 Gemini 应用的默认模型。
