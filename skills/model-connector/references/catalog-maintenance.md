# 维护者如何复查接入资料

面向维护者。日常选型和连接不运行周检。更新应用使用的可信地址、协议或认证方法，必须有对应型号、渠道及地区的官方依据。

1. 使用 [GitHub 工作流](https://github.com/sichenai/sichen-skills/blob/main/.github/workflows/model-source-review.yml) 或本地工具生成报告。主分支更新资料时建档，之后每周一北京时间 10:23 检查，也可手动触发。只读公开资料，未使用用户账号、私有表、API Key 或付费模型。网络受限、跳转到其他站点、依赖脚本的动态页均可能需要人工查原文。
2. 先看新增提醒，再核对人工清单。首次建立基线，把读不到或缺证项目留在清单。之后发现网页正文变化、新出现的失败或临期项，工作流在保存报告后提醒维护者。快照保留 35 天。若基线已过期，重新建档。默认每 90 天复核，提前 14 天提示。页面改变和暂时打不开都不能证明型号退役。
3. 核对厂商明确列出的调用名、地区、协议、地址、密钥来源、付费渠道和下线批次。主记录与每种备用协议分别写 `source` 与 `checkedOn`，保留实测日期。没有足够证据时保留缺口，旧地址可用性待核实时用 `reviewRequired` 暂停自动接入。只标明停止新购的渠道不能直接作退役处理。
4. 审核过的修改才进入模型表。不要因网页变化自动把已有凭证指向新服务。对照旧表和新表，逐一说明增减、过期与暂停项。更新 Gemini 轻量包和[默认配置对照表](compatibility.md)，再跑测试。需要 PyYAML 才能完整验证 Hermes。默认矩阵用方舟模拟编号、MiMo 按量、空 WorkBuddy 列表，未覆盖实际账户、订阅或每种自定义协议。

在仓库根目录运行以下命令。前两条分别为离线核对和主动访问官方文档，后几条仅在维护者完成资料复核后使用。

```sh
cd skills/model-connector
review_dir="$(mktemp -d)"
python3 -B scripts/audit_sources.py
python3 -B scripts/audit_sources.py --online --previous "$review_dir/mc-review.json" --output "$review_dir/mc-review.json" --summary "$review_dir/mc-review.md"
python3 -B scripts/validate_registry.py models_registry.json
python3 -B scripts/check_matrix.py > references/compatibility.md
python3 -B scripts/build_gemini_pack.py ../../downloads/model-connector-gemini.zip
python3 -B scripts/check_matrix.py --check
python3 -B -m unittest discover -s tests
```
