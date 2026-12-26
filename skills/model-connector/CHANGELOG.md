# model-connector 更新日志

## 2026-12-26 · v1.25.0

- 新增公开资料兼容性查询与本机只读诊断。补齐百炼北京按量、Kimi、智谱、MiniMax、腾讯 TokenHub、方舟、OpenAI 的已核实接口资料。20 条登记里 17 条可以继续准备配置，3 条旧地址暂停。旧平台已退役的混元型号另记。不自动切换密钥或付费渠道。
- 新增修复预览、写入恢复编号和受保护的撤销操作。相同型号、地址、密钥和文件可在 30 分钟内按授权补测图片或客户端对话，不重复发送已通过的文本探测。
- 新增按周复查工作流和默认协议组合检查。Codex 有 12 条、Claude Code 有 13 条登记能生成预览。数据来自隔离目录和公开文档，未进行真实账户批量调用。
- Gemini 轻量包同步公开证据和生命周期，排除暂停渠道的可执行参数。旧 WorkBuddy 脚本仍可使用，续测和恢复请用 `connect.py`。

## 2026-12-22 · v1.24.0

- 本地配置从 5 款扩到 8 款。ZCode 可以添加不含新密钥的独立供应商。MiMo Code 支持带注释的 JSONC。Hermes Agent 保留默认设置，试用命令只影响本次会话。
- Xiaomi MiMo 桌面版提供表单参数和原生关联指引。Gemini 应用有独立的无脚本咨询包。无需上传私人配置或共享密钥。
- Antigravity CLI 可按 Gemini 原生接口生成会话设置，独立验证仅测文本。新增 Google Gemini 3.8 Flash 的原生及 Chat Completions 兼容地址。
- 新增 `--clients`。配置无法安全合并时保留原件，按条件提供手动片段。拦截常见密钥变量被用于不匹配的渠道。
- 已做隔离配置和协议测试。MiMo Code 验到模型列表，Hermes 验到源码加载和会话选择，ZCode、Antigravity 验到配置结构。未使用真实供应商密钥，未确认新增客户端的真实对话。

## 2026-12-22 · v1.23.0

- 新入口 `scripts/connect.py` 默认预览。分别选择写配置、接口验证和客户端对话。识别运行环境线索，允许给另一款客户端配置模型。缺少目标或协议依据时停在确认步骤。
- Codex CLI 和 Claude Code 采用独立配置，原默认模型不变。OpenCode、OpenClaw 合并可识别的 JSON。WorkBuddy 兼容原有数组和同时含 models、availableModels 的对象。Cursor 提供设置指引。
- 支持 Chat Completions、Responses 和 Anthropic Messages 的文本、流式文本、图片与工具测试。独立验证凭证用 `--key -`，取消明文命令行传值。按量付费和 Token Plan 分开选地址、凭证变量和配置名。
- 用真实 Codex CLI、Claude Code CLI 和本机模拟接口验证加载与对话，其他端做离线回归。未使用真实厂商密钥。单条客户端对话可能包含多次请求。

## 2026-12-15 · v1.22.1

- “接 DeepSeek 1214”和“DeepSeek V4.1 1214”可匹配官方 Flash。配置与请求仍使用 `deepseek-flash`。匹配和配置报告另列当前发布版本、核对日期和出处。
- 版本简称只按当期完整日期精确匹配。旧版、未知版本需查渠道文档。腾讯云等第三方渠道的型号保持原样。
- 补充 Responses、Anthropic Messages 的接入说明，以及并行工具调用和电脑操作的验证条件。新增离线测试覆盖版本更换、配置写入、模拟请求和备用域名检查。未使用真实凭证联机测试。

## 2026-12-04 · v1.22.0

- 拆分选型、接入和排障。WorkBuddy 提供配置和验证脚本，其他客户端按自身协议给出参数。公开目录是收录范围的查询入口。
- “接 mimo pro”现匹配 v2.6-pro。点名旧版时返回小米公告中的退役日期和替代型号。精确型号优先，同时保留跨渠道选择；“接 ox alpha”可识别退役。
- 写入前核对文件结构、发卡渠道与可信域名。私有中转核对用户确认过的完整地址，方舟占位字段需真实接入点。
- 文本、图片、客户端列表、从目标客户端发出的测试消息分别留证。空回复与答错颜色都不会被登记为该项通过。接口已通但客户端仍待验时，`run/verify` 返回部分完成，只有已核实的目标客户端对话能报告 `connected`。
- 登记实测结果使用注册表键，各探针分别记日期。CI 执行标准库离线回归，覆盖名称匹配、配置读写保护、回复判定和客户端状态。真实付费 API 与 WorkBuddy 联机验收独立于这些测试。

## 2026-10-27 — v1.21.0（环境域止损三件套：宿主 CLI 健康预检 + 连续失败止损 + 等待时间盒）

- **Step -1 增第④问「宿主 CLI 健康」**：一条 `codebuddy --help`（外部终端带 env 前缀）同时验证 CLI 可跑+当前加载列表；失败=环境故障，交付降级为「配置+探针通过、加载验证登记 backlog」，禁止接入会话内排障宿主；通过时顺带发现目标条目已在列→直接出「已接入」结论
- **快速接入模式增第 6/7 条**：环境域连续失败 2 次即止损禁第三次重试；外部进程等待一律时间盒（同步阻塞 ≤90s）
- **fast_connect.py host_load_check 修复**：调 codebuddy 自动注入 `CODEBUDDY_FORCE_LITE_WB_BUNDLE=1`（原实现外部终端必失败→静默跳过加载验证，使快速接入的最后一环在 App 外环境形同虚设）；CLI 崩溃且 stderr 含 `Cannot find module` 时细分为「bundle 缺失」形态，指向环境坑而非笼统「CLI 不可用」

## 2026-10-21 — v1.20.1（加强并发写入保护）

- **P2 修复**：写前重读窗口完备化——原实现只防「采样后」的修改，防不了「入口读入→采样」窗口（cmd_run 里的 sig0 死变量是佐证）；现入口 `read_stable` 采 sig0 + 内容快照传入 apply_fix/book_registry，写前 sig+内容双比对，命中即 `conflict:true` 中止不覆盖。行为验证：入口后篡改文件 → conflict 触发 ✓
- **P3 清扫**：url 解析失败 fail-fast（不在无门禁下发 key）、find_host_entry None 保护统一、backlog 追加原子化、原子写加 fsync
- 新增 tests/scenarios.md 场景 21（处理期间宿主被改写 → conflict 中止）

## 2026-10-21 — v1.20.0（fast_connect.py 一键编排器 + 轮数预算 ≤15 回合）

- 新增 `scripts/fast_connect.py`：匹配→宿主体检→修配置（--dry-run 预览）→smoke(+图片)→宿主加载验证→注册表回写（写前重读），一次调用单行 JSON；`--id` 兜 ambiguous 二选一后直指条目。10/21 实测全链 smoke+image 双 200、回写正常
- 快速接入模式：①轮数预算 ≤15 动作回合（交付说明报实际数）②最小链改走 fast_connect 一键 ③宿主半成品条目禁止逐字段慢慢试、fix 一次修 ④例行 CHANGELOG 收尾默认砍进慢车道（新发现才当场写）

## 2026-10-20 — glm-5.3-flash 多模态复测

### 探针（轻验证 + 图片必做，共 2 次请求，域名门禁 open.bigmodel.cn 生效）
- smoke 200；图片输入 200 且正确识别红色图 → **多模态（图片输入）确认支持**，supportsImages: true
- reasoning_content 持续输出 → 思考强制开启的 quirk 复现

- 本次没有复测输出上限，输入上限也还需验证。

## 2026-10-09 — v1.19.0（快速接入模式 + 保鲜期改事件驱动 + 慢车道待办机制）

### 改动
- **新增「快速接入模式」（默认节奏）**：同回合并行工具调用；合并提问（合并轮次不合并同意，双重确认/白名单语义不降级）；最小交付链路 = 合并提问 → 写配置 → smoke → 宿主验证 → 交付
- **探针分级改事件驱动**：废除「lastVerified ≤ 14 天」硬窗；轻验证 = tested 且无生命周期风险信号（退役/下线字样、recheckAfter 到期、>90 天、用户报错）；命中信号先做生命周期轻查（1 次抓取），查不到按全量；报错漂移走针对性补测兜底；「厂商发新版」不可检测，明确不作触发器
- **慢车道待办机制**：推迟的全量探针/回写/CHANGELOG 必须登记 `curation_backlog.md`（无登记不许推迟），交付说明列待办清单
- 写入前重新读取注册表并对比版本，防止覆盖并发修改。
- 交付说明新增「快慢车道取舍声明」「慢车道待办」两项

信号 2 补「`lastVerified` 缺失」覆盖（旧规则有、v1.19 初稿漏）；tests/scenarios.md 场景 15/19 同步事件驱动口径（废「14 天/保鲜期」表述）

## 2026-09-22 — v1.18.0（MiMo-V2.6 双版本全量探针收录 + v2.5 邀测生命周期挂账，注册表版本 2026-09-22.1）

### 小米平台验证结果
- **mimo-v2.6-flash（309B-A15B，¥1/¥2 每百万）**：smoke 200（model 回显核确 id）；图片 200 且 reasoning_content 自述识别红色（原生全模态实证）；tool 200 正确发起 get_weather；maxOutputTokens=131072 claimed_ok 一次通过（131072 是真值非假边界）
- **mimo-v2.6-pro（1.02T-A42B，¥3/¥6，AA 指数 46 分当前开源权重最高）**：四项同上全绿
- **quirk 实证**：思考默认开启（reasoning_content 输出）——smoke 的 max_tokens=16 被推理吃光、content 为空；已写入两新条目 quirks（宿主小 max_tokens 会拿到空 content）
- **v2.5 邀测疑点核销**：IT之家 9/22 报道「邀测 1 周后结束、邀测用户须切换模型名称」→ 两条 v2.5 旧 id 现场复验 smoke 均 200（9/22 仍活），但退役风险挂账：v2.5 条目补生命周期注记（2026-09-29 前后到期）

### 注册表（2026-09-18.1 → 2026-09-22.1）
- 新增 `mimo-v2.6-flash` / `mimo-v2.6-pro`（confidence=tested，probe 结构化回填 outputTested 131072/imageInput ok-200/toolCall ok-200）；OpenRouter 官方系路由（xiaomi/mimo-v2.6-*，ctx 1048576 元数据一致）与 UltraSpeed 独立 id（10 倍价）入 quirks/familyNote 注记
- **跨代能力反转警示入 familyNote**：v2.6 全系全模态 ≠ v2.5-pro 纯文本（v2.5-pro 8 月实测 404 拒图），alias 刻意无重叠；「mimo pro」仍唯一命中 v2.5-pro 旧档（回归实测），familyNote 写明命中后须亮牌代际差
- v2.5 两条件目 lastVerified 刷新 + 邀测退役挂账；1M 输入上限为 OpenRouter 元数据口径（未做输入探针，quirks 已注明）

### 遗留
- 输入上限未做两档探针（1M 为元数据+家族口径）；邀测 9/29 前后到期，届时需复验 v2.5 两条 id，死则转墓碑
- 当时未收录 UltraSpeed 档，需要时请核对厂商文档。
- 官方 /v1/models 需 key（401），元数据白拿姿势对小米平台不适用——探针分级表「Moonshot 系同走此路」不适用小米，已在条目注记用 OpenRouter 替代

## 2026-09-18 — v1.17.0（V4.1-Flash 收编 vision-exp + GLM-5.3-FlashX 收录 + V4-Pro 生命周期更新，注册表版本 2026-09-18.1）

### DeepSeek 侧（官方 pricing 页实证 2026-09-18）
- **新增 `deepseek-v4.1-flash`（documented）**：9/10 发布，model=deepseek-flash，1M/384K 官方口径，原生 vision（官方 features 表 Vision ✓）；552B MoE 新架构（输入激活 8B/输出 16B）。接入时全量探针
- **旧 `deepseek-v4-flash-vision-exp` 条目下线，未做墓碑而是收编 alias**：官方明确旧名 deepseek-v4-flash / deepseek-v4-flash-vision-exp「仍被接受但模型已退役，请求由 V4.1-Flash 服务按 Flash 价计费」——这是「半退役 alias」新形态：短路成墓碑会误判旧 id 已死（请求实际仍成功），收编为 alias + verifiedBy 注记最忠实。vision-exp 的历史探针（两门图片 200）随 CHANGELOG 留档
- **`deepseek-v4-pro` 生命周期更新**：9/10 官方宣布 9/14 下线路由 Flash → 9/11 官方撤回，继续服务计费不变（pricing 页脚注 2）；verifiedBy 补路由风险注记（V4.1-Pro 未发布前请求可能被路由 Flash 按 Flash 价计费）

### 智谱侧（证据边界明确标注）
- **新增 `glm-5.3-flashx`（estimate）**：唯一证据 = bigmodel.cn 官网首页快照（sogou 溯源）「GLM-5.3-FlashX 原生多模态模型，推理速度最高可达 200 tokens/s」；官方 docs（模型概览/定价/发布记录）均未收录，首页轮播卡 9/18 当天已消失（疑似灰度/内测/刚上即调整）；modelId glm-5.3-flashx 为命名惯例推断（docs 模型概览列有 glm-4.7-flashx 前代先例佐证），上限沿用家族估值。quirk 级警示写入 verifiedBy：接入必全量探针 + 实时模型列表核对，404 即转读文档流程
- GLM-5.3-Flash 已上线标准 API，当时官方文档标注 1M 输入和 128K 输出。

### 回归（match_registry.py 实测）
- 新场景 16/17/18 入 tests/scenarios.md：「deepseek flash」/「ds vision」/「deepseek vision exp」/「deepseek 看图」→ unique v4.1-flash；「glm 5.3 flashx」/「flashx」→ unique；「deepseek v4 flash」→ ambiguous（官方新条目 vs 腾讯 TP 0731，key 发卡方分流）；「ox alpha」/「gpt4」墓碑短路不受影响

### 遗留
- glm-5.3-flashx 待官方 docs 收录后升级 confidence（estimate → documented）并核确切开定价；若为灰度仅订阅可见，考虑移 local 或标渠道限制
- deepseek-v4.1-flash 接入时全量探针（documented 判级），输出上限 384K 为官方口径非实测
- vision-exp 历史探针数据（imageInput ok-200 两门）已无对应在册条目，仅本 CHANGELOG 留档

## 2026-09-09 — v1.16.0（probe.py 挂账三清 + deepseek 双门全量探针 + vision-exp 收录，注册表版本 2026-09-09.1）

### 探针结果
- **OpenAI 门 probe.py 全量**：smoke 200（reasoning 默认开）｜tool ok｜**output-limit claimed_ok 384000 一次通过**（384K 是真值非假边界）｜**image 假接受实锤**——200 但 reasoning_content 自述 "We don't have image"，图片根本没进模型
- **anthropic 门手动 curl 等价**（probe.py 只说 OpenAI 方言，anthropic 探针走 SKILL.md 允许的手动流程）：smoke 200 + 标准 Anthropic 格式（thinking 块带 signature）｜tool ok（tool_use + stop_reason=tool_use）｜image 假接受（同 OpenAI 门）
- **vision-exp 条目发现与收录**：anthropic 门 400 错误信息曝光 `deepseek-v4-flash-vision-exp`（文档未单列）；两门图片探针均答 "Red" = 真支持。看图必须用它，v4-pro 两门都假接受
- **文档打脸实证**：官方称「不认识的模型名自动映射 flash」——实测乱名 400 拒绝（错误信息列三个合法名）；claude-sonnet-4-5 → v4-flash 映射属实（响应 model 字段回显）

### 注册表（2026-09-07.4 → 2026-09-09.1）
- `deepseek-v4-pro`：probe 全量回填（outputTested 384000 / toolCall / imageInput 假接受标注），lastVerified → 2026-09-09；altProtocol status → tested-2026-09-09，新增 verified 明细（auth/modelId/thinking/tool/claude 别名映射/文档打脸警示）
- 新增 `deepseek-v4-flash-vision-exp`（confidence=tested，仅图片经实测；tool/上限为家族占位未实测，quirks 高亮「必须全量探针」+「实验版随时可能变动」）

### 遗留
- 当时的 probe.py 尚未支持 Anthropic 接口，该接口需另行验证。
- vision-exp 的 tool/reasoning/上下限未实测，下次接入该条目时全量补

## 2026-09-07 — v1.15.0（新厂商线：MiniMax 官方直连 + 字节豆包，注册表版本 2026-09-07.4）

### 注册表（2026-09-07.3 → 2026-09-07.4）
- **新增 `minimax-m3-official`（MiniMax 开放平台官方直连）**：国内主域 api.minimaxi.com（国际 api.minimax.io 同构），OpenAI 兼容，modelId 大写驼峰 MiniMax-M3（quirk）；原生多模态（官方 curl 示例含 image_url）；thinking adaptive + max_completion_tokens 两条方言 quirk；1M ctx 多源一致；输出上限估值高亮。与 local tokenhub 中转条目、OpenRouter :free 条目构成三方歧义，按 key 发卡方分流（familyNote 已写明）
- **新增 `doubao-seed-2.1-pro`（字节火山方舟直连）**：端点 ark.cn-beijing.volces.com/api/v3（V3 完全兼容 OpenAI 协议，官方下线公告实证）；**最大接入坑写入 quirk：model 字段传推理接入点 ID（ep-xxx）而非模型名，modelId 为占位符 REPLACE-WITH-ENDPOINT-ID，接入时必须向用户索取其 ep- ID**；旗舰 Doubao-Seed-2.1-pro（¥6/30 每百万）+turbo/Seed-Code/Evolving 家族注记
- **trustedDomains 补录**：minimax（api.minimaxi.com / api.minimax.io）、bytedance（ark.cn-beijing.volces.com）；校验器随即正确将 local tokenhub 中转域名标为白名单外（门禁生效实证）

## 2026-09-07 — v1.14.0（条目级墓碑 + 旗舰补位，注册表版本 2026-09-07.3）

### 注册表（2026-09-07.2 → 2026-09-07.3）
- 新增条目级停用标记，保留历史验证记录，便于后续复核。
- 更新 qwen-max 和 qwen-plus 的平台名称及发卡方说明。DashScope 端点保持不变。
- **旗舰补位（2026-09-07 搜索核实，多源一致）**：新增 `glm-5.3`（智谱文本旗舰 8/14 发布，开放平台 API 已开放，1M/128K 官方口径，思考强制 low/high/max 三档 quirk）与 `qwen3.8-max`（千问AI平台新一代基座旗舰）；`gpt-5.6-sol` 扩 familyNote（Sol 旗舰/Terra 均衡/Luna 轻量三档，Ultra 为模式非模型）+ 品牌别名 gpt5.6。新条目均 documented、token 上限为估值高亮，接入时全量探针。OpenAI/腾讯/DeepSeek/Kimi/小米旗舰已在册（Sol/hunyuan-turbos/v4-pro/k3/mimo-v2.5-pro），无缺口

## 2026-09-07 — v1.13.0（按渠道区分模型，扩大公共目录）

### 注册表（版本 2026-09-07.1）
- 条目新增 `channel`（direct / cloud-hosted / private-relay）、`keyIssuer`（发卡方）、`channelNote`（渠道差异与错配症状）三字段；存量 5 条补齐
- 公共表增加腾讯 Token Plan 的两条 DeepSeek 记录。厂商字段按提供接口的一方填写。
- 新增 4 条目：`hunyuan-turbos-latest`（腾讯混元直连，双源核实，altProtocol 记录 anthropic 兼容端点）、`qwen-max` / `qwen-plus`（阿里百炼兼容模式，官方文档）、`gpt-5.6-sol`（OpenAI 直连，官方指定替代模型）；新增条目 confidence=documented，token 上限为估值已高亮，接入时须全量探针
- `trustedDomains` 补录：tencent-cloud（api.hunyuan.cloud.tencent.com / api.lkeap.cloud.tencent.com）、aliyun（dashscope.aliyuncs.com）、openai（api.openai.com）；校验 0 error
- 墓碑 +1：`gpt-4`（2026-10-23 停服 → gpt-5.6-sol；「详情页无 deprecated 字样、弃用信息只在 deprecations 页」实证随条目存档）；match_registry.py "gpt4" 回归验证命中墓碑短路

### SKILL.md（v1.11 至 v1.13）
- v1.11：品牌级请求选型层（品牌词≠模型 id，先出实时菜单亮代际差；禁止默认映射最老同名模型）+「中止与回滚」节（回滚前先取证，零写入=无操作+出证据，禁止为显得执行了回滚而 touch 文件）
- v1.12：品牌选型数据源纪律改「官方目录+官方 deprecations 页优先，OpenRouter 只作价格对照」；Step 1 升硬闸门 + 生命周期检查必查项（两页都要查）；「OpenRouter 唯一推荐」加适用边界（仅免费/试用发现场景）
- v1.13：Step 0 双表定义按渠道三元重写 + 渠道铁律（快路径命中后核对 key 发卡方与 keyIssuer 一致）；自增长收录规则同步；元数据白拿补 Moonshot `/v1/models`（一次请求核上限+能力位）

## 2026-09-04 — v1.10.0（注册表 schema v2 + 脚本化 + 探针分级 + 协议失配树）

### 注册表（schema v2，版本 2026-09-04.1）
- 条目新增结构化字段：`lastVerified`（机器可读核验日期，探针分级判级依据）、`probe`（outputTested/outputRejected/imageInput/toolCall/contextTotal/contextPolicy）、`quirks`（请求/响应方言例外）、`altProtocol`（厂商双协议端点）；废弃 local 表旧字段 `inputProbed`/`outputProbed`
- 公共表新增顶层 `trustedDomains`（厂商官方域名白名单，仅收录实证域名）——带 key 请求的前置门禁
- 墓碑新增 `recheckAfter`（免复核期）
- 合并语义定死：条目级整体替换（local 优先），不做字段级拼接
- 13 条条目全部迁移

### scripts/（新增，stdlib-only）
- `probe.py`：smoke / output-limit（先验后二分，8 轮上限）/ image（内嵌生成 1x1 红 PNG）/ tool / input-limit（错误体披露，大 pad 须 --confirm）/ context-metadata（OpenRouter 元数据白拿）；内建 429 退避熔断（2s→8s→30s）与 `--expect-domain` 域名门禁；key 可经 stdin 传入避免进进程列表
- `match_registry.py`：加载/条目级合并/墓碑短路/规范化子串匹配/口语前后缀剥离重试，四态输出（unique/ambiguous/miss/tombstone）
- `validate_registry.py`：schema 校验、alias 跨条目碰撞、域名白名单核对（public=ERROR / local=WARN）、tested 缺 lastVerified 提醒、local 换端点提醒

### SKILL.md（v1.9.3 → v1.10.0）
- 新增「探针分级」：tested+新鲜 → 轻验证；documented/过期/覆盖改动 → 全量；用户可显式跳过（tested only）；探针预算声明（防烧穿免费档当日额度）
- 新增「错误码决策表」（401/404/400/429/5xx 查表行动）与 429 退避熔断硬规则
- 新增 0.6「协议失配检查」：宿主协议 ≠ 端点协议时三选一（双协议端点 / env shim / 明示不支持转参数卡），失配未解决禁止写配置
- 隐私红线新增第 5 条「域名白名单」；免费发现层加 jq 过滤（禁全量入上下文）与 context_length 白拿
- 新增输入上限两档廉价探针（元数据/错误体披露），废止「输入上限无实时探针」旧表述；新增请求形态对齐验证（stream + 哑工具，暴露方言问题入 quirks）
- description 从 2591 字符瘦身至约 700（触发短语原文全保留），机制细节移正文

### 配套
- `tests/scenarios.md`：15 条金标准回归场景
- CI：`.github/workflows/validate-registries.yml`，push/PR 触发注册表校验
