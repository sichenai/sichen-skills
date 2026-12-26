# 从排查到恢复

在完整 Skill 目录里运行下列命令。交给用户的报告只说已经查到的事实、尚未确认的地方和眼下该做的一步。不要要求上传配置原件或密钥。

## 先问能不能用

```sh
python3 -B scripts/connect.py qwen3.8-max --compatibility --client codex
python3 -B scripts/connect.py "MiniMax M3" --compatibility
```

只查公开表，不读取本机配置、私人登记或密钥，不发任何请求。可以省略客户端比较八种默认设置，也可以只传客户端看各渠道。MiMo 未选套餐时仅按公开按量条目举例，实际接入仍需选对渠道。型号重名时核对密钥发行方，不要自动选择候选。对私人中转请走正常的本机预览。

- `documented` 表示所需接口有登记，仍要核对 `conditions`、资料日期、地区、账号和费用。某个接口存在，不代表免费、工具可用或目标客户端已经加载。
- `unconfirmed`、`protocol_mismatch` 或 `parameters` 先核对厂商接口和客户端限制，只提供已知的参数，不强改地址。
- `review_required`、`held` 和退役提示都禁止自动换渠道。只确认旧地址有疑问时不能把它说成已经下线。即使新旧型号相同也要重新确认域名和密钥归属。以新编号另建配置时不沿用未经核实的旧密钥。
- `lifecycle` 中的停止新购和计划停服分开处理。先确认老用户的实际权限。到计划停服日先停自动接入，复核最新公告后决定是否恢复。不要影响其他渠道或同系列型号。

## 先查清楚发生在哪一步

```sh
python3 -B scripts/connect.py "deepseek flash" --client codex --diagnose
python3 -B scripts/connect.py --diagnose --http-status 429
```

第一条在本机核对文件、可见命令和专用环境变量是否存在。变量名存在不证明密钥正确，找不到命令也可能是环境不同。第二条只根据用户给的错误码给排查方向。它们都不发模型请求。比如 401 先核对发卡方、套餐、地址与认证方式，不要直接断言密钥作废。跟随 `diagnosis.next`，需要时参照[错误码与验证](verification.md)。

针对文件缺项或 WorkBuddy 已知字段差异，先看修复预览。独立文件看 `repair_fields` 里的待补字段，WorkBuddy 看 `planned_fix` 和 `created`。Codex 独立配置可补回缺失的一段设置，Claude Code 独立设置可补回已知的缺失字段。其他客户端只做原有适配器支持的增量合并。确认范围后执行第二条，不代改凭证或调用模型。

```sh
python3 -B scripts/connect.py "deepseek flash" --client codex --repair
python3 -B scripts/connect.py "deepseek flash" --client codex --repair --write
```

如果整个条目都不存在，修复可能需要新建。只在用户同意后保存。无法识别、发现手动修改或同名冲突时保留原件。只要配置变更，交付 `restore_id` 及[撤销预览方法](recovery.md)。未能核对文件时不要尝试强制覆盖。

## 只补测未完成的步骤

假如已经同意一次文字请求及一次客户端测试，但接口已通、客户端没返回预期内容，先修复启动条件。用户同意再次发客户端消息后，使用返回的 `resume_id`，保持型号、客户端、渠道、地点、凭证变量和文件不变。

```sh
python3 -B scripts/connect.py "deepseek flash" --client codex --resume 续测编号 --host-chat
```

仅补识图用 `--resume 续测编号 --image`。两项都缺、都获准时可以一起指定。不能和 `--write` 或 `--verify` 混用。Google 原生文本验证没有自动补图或实聊。原有授权不含重试时，须先确认新增请求和潜在费用。客户端自己可能产生多次请求。

`reused` 列明沿用的证据。编号按最初文本验证算 30 分钟，使用后看本次返回的新编号，补测不延长有效期。只在有后续步骤可测且能保存本机记录时提供编号。凭证、文件、地址、协议、型号或客户端有变化，或记录过期，均不发请求，需先重新确认。记录只含时间、已通过项和本机校验摘要，位于用户状态目录的 `model-connector/checks/`，下次保存时清理过期记录。不要分享编号或记录目录。查询、预览、失败的首次文本请求均不生成续测记录。
