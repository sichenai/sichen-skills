# Hermes Agent

先在目标终端用 `hermes config path` 核对当前档案。默认是 `~/.hermes/config.yaml`，指定档案时用 `HERMES_HOME` 指向该档案的目录。脚本不读取或写入 `.env`，只在 `key_env` 中登记环境变量名。要让启动 Hermes 的进程能取得对应变量。

在 Skill 目录运行 `python3 -B scripts/connect.py "deepseek flash" --client hermes` 预览。默认用 Chat Completions，可按渠道选 `--protocol responses` 或 `--protocol messages`。Messages 仅自动配置已核实支持 `x-api-key` 的渠道。

获准后加 `--write`，只在 `providers` 下新增独立条目，保留原默认模型。自动合并需要当前 Python 能导入 PyYAML。缺依赖或 YAML 无法安全合并时，保留原件，按预览片段核对。已有 `providers` 时只合并其中的新条目。遇到管控或同名冲突，先核实权限或原条目。

按结果的 `select` 在 Hermes 中试用。保留 `--session`，避免改掉默认选择。获准后在目标会话发一条消息，核对型号和实际回复。`--verify` 只核实接口，不能证明 Hermes 已接通。

参考 [Hermes 自定义提供方](https://hermesagent.com/docs/integrations/providers#named-custom-providers) 和 [会话模型切换](https://github.com/NousResearch/hermes-agent/blob/605727e3b471f22a11ba3698f75d4171f5534674/hermes_cli/model_switch.py#L416-L443)。
