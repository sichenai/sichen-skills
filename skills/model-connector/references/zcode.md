# 智谱 ZCode 桌面版

在 ZCode 里使用本 Skill，可以从「设置 → 技能」导入 Codex 或 Claude Code 的[完整技能目录](https://zcode.z.ai/cn/docs/skill)。要给 ZCode 本身加模型，指定 `--client zcode`。例如先预览中国区小米套餐。

```sh
python3 -B scripts/connect.py "mimo pro" --client zcode --mimo-plan cn --protocol messages
```

[模型设置](https://zcode.z.ai/cn/docs/configuration)已有 Xiaomi MiMo API、Xiaomi MiMo Token Plan 和 DeepSeek 等模板。只想用预置项，直接在「设置 → 模型设置 → 添加供应商」选对应模板，核对地区后在本机填密钥。小米套餐模板默认中国区，其他地区按本人套餐页面核对。

需要独立条目时，核对预览的文件、供应商和接口。默认用 Chat Completions，可按已登记渠道指定 `--protocol messages` 或 `--protocol responses`。获准后加 `--write`，在[个人配置](https://github.com/zai-org/ZCode/blob/main/apps/zcode-cli/docs/usage/03-config.md)中添加单独的 `mc-…` 自定义供应商，保留原默认模型。只支持 `schemaVersion` 为 1 的已识别结构。同名条目配置不一致时保留原件。ZCode 可能自动刷新文件。

1. 回到「模型设置」找到新增的供应商，按需刷新。确认地址、模型和启用状态，在本机填入对应密钥。脚本不写密钥或变量占位符。已有配置可能含明文凭证，不要贴进聊天或提交到仓库。
2. 点「测试模型」会发送真实请求，可能消耗额度。获准后再测。再在聊天中选该供应商和型号，发一句话核对实际回复。
3. 若用户另要独立接口测试，经授权用 `--verify` 和对应的密钥环境变量。它不会取用 ZCode 保存的密钥，也不能证明桌面端已加载或聊通。
