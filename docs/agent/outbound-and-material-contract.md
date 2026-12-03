# OfferPilot Agent 出站字段、来源筛选与材料草拟授权契约

本文档定义 Beta 阶段 Agent 业务层（#60）与模型适配层（#73）之间的接口契约，涵盖 P0 推免分析的出站字段白名单、公开来源片段筛选与去重、响应与引文校验、错误码映射，以及 P0/P1 个人事实与材料草拟授权边界。

---

## 一、P0 出站字段白名单与公开来源片段结构

### 1.1 出站边界与事实访问授权

所有外部模型调用都会发送当前运行的事项目标、白名单公开范围字段及经筛选去重后的公开来源信息。个人事实、个人材料与用户导入件只在有效模型事实访问授权下进入模型请求；未授权时不发送。

授权归属于当前用户，覆盖全部事项与要求抽取、候选规划、材料草拟三个用途。常驻授权开启时直接使用；关闭时为一次操作申请临时同意，绑定事项与运行或材料草拟。授权与出站规则见[模型事实访问授权接口契约](../backend/model-fact-access-consent.md)。

| 工具名 | 发送的个人事实内容 | 授权要求 |
| --- | --- | --- |
| `extract_requirements` | 事实键目录：类别、事实键、标题、值类型 | 授权类别覆盖目录类别 |
| `generate_candidate_plan` | 事实键目录、要求引用的事实值、后端自查 `status` / `reason` / `missing_fields` | 授权类别覆盖目录与事实值类别 |
| `persist_candidate_artifacts` | 不发起外部请求；写入候选前复核同一授权 | 同上 |

`ToolGateway` 对携带事实目录、事实值或本地自查结果的调用，在同步出站期间锁定当前授权与事实快照。授权无效时返回 `FACT_ACCESS_REQUIRED_OR_REVOKED`，事实快照已变化时返回 `VERSION_CONFLICT`，均不发起外部请求。纯公开资料请求不受这两项校验限制。

### 1.2 要求抽取入参 (`build_extraction_input`)

| 字段 | 类型与约束 | 说明 |
| --- | --- | --- |
| `goal` | `str`，去首尾空白且截断至 `200` 字符（`sanitize_matter_goal`） | 当前事项分析目标 |
| `strategy_version` | `str` | 提示与抽取策略版本 |
| `fact_catalog` | `list[dict]`，仅授权时提供 | 每项包含 `category`、`fact_key`、`title`、`value_type`；不包含事实值 |
| `sources` | `list[dict]`，经 `deduplicate_sources` 去重 | 按 `source_version_id` 保序去重 |
| `sources[*].source_version_id` | `str` | 来源版本或快照唯一标识 |
| `sources[*].source_id` | `str \| null` | 来源主体标识 |
| `sources[*].snapshot_id` | `str \| null` | 来源快照标识 |
| `sources[*].title` | `str` | 官方通知标题 |
| `sources[*].publisher` | `str` | 官方发布机构 |
| `sources[*].year` | `int \| null` | 适用年度 |
| `sources[*].scope` | `str \| null` | 适用范围描述 |
| `sources[*].content` | `str` | 仅当筛选后 `fragments` 为空时保留正文；否则置为 `""` |
| `sources[*].missing_attachments` | `list[str]` | 缺失附件列表 |
| `sources[*].fragments` | `list[dict]`，经 `filter_and_deduplicate_fragments` 处理 | 每项包含 `locator_kind`、`locator`、`quote` 原文字段 |

### 1.3 候选规划入参 (`build_planning_input`)

| 字段 | 类型与约束 | 说明 |
| --- | --- | --- |
| `goal` | `str`，去首尾空白且截断至 `200` 字符 | 当前事项分析目标 |
| `scope_year` | `int \| null` | 顶层适用年度 |
| `scope_attrs` | `dict`，经 `sanitize_public_scope_attrs` 过滤 | 仅允许 `PUBLIC_SCOPE_ALLOWLIST` 内的 10 个键，字符串截断至 `100` 字符，保留 `int` / `bool` 值 |
| `strategy_version` | `str` | 规划策略版本 |
| `sources` | `list[dict]`，经 `deduplicate_sources` 与片段筛选去重 | 仅包含 `source_version_id`、`title`、`publisher`、`year`、`scope` 及 `fragments[*].{locator_kind, locator}`，省略 `content` 与 `quote` |
| `evaluations` | `list[dict]` | 公开要求摘要，包含 `requirement_id`、`title`、`basis` 与 `scope`；授权时额外包含后端自查 `status`、`reason` 与 `missing_fields`，截止日期不出站 |
| `fact_catalog` | `list[dict]`，仅授权时提供 | 个人事实键目录 |
| `fact_values` | `dict`，仅授权时提供 | 要求引用到的事实键及其候选值；运行级 `confirmed_facts` 按同一授权进入该结构 |

`PUBLIC_SCOPE_ALLOWLIST` 允许键固定为：
`school`、`college`、`department`、`program`、`major`、`track`、`category`、`degree`、`intake_year`、`region`。

### 1.4 公开来源筛选与去重不变量 (`source_filter.py`)

`deduplicate_sources` 与 `filter_and_deduplicate_fragments` 遵循以下确定性不变量：

1. **原文定位不改写**：保留片段的 `locator_kind`、`locator` 与 `quote` 保持原始解析文本完全不变，摘录须为引文中的原样连续子串，保证模型输出的引用可通过 `_validate_and_enrich_citations` 的严格回溯校验。
2. **门户噪音剔除**：移除空白与零宽字符片段、站点导航栏串联项、面包屑（`当前位置：` 及短路径末项）、`正文` 标识、`上一篇 / 下一篇` 及页脚版权/地址邮编行；保留标题（`section`）、表格行（`table_row`）及正文政策条款与附件条目。
3. **跨文档与文档内去重**：跨来源仅按 `source_version_id` 去重，保留内容相同但适用范围不同的来源版本；文档内仅在 `(locator_kind, 归一化 locator)` 与归一化 `quote` 均相同时去重，保持原始片段顺序。
4. **必需定位符保护与兜底**：规划阶段在 `evaluations[*].basis` 中已引用到的 `(locator_kind, locator)` 始终保留；若输入来源本身非空且过滤后为空，自动回退为去重后的非空片段列表，避免空输入送入模型。

---

## 二、结构化响应、引文回溯与领域校验约定

1. **模型响应结构**：
   - 抽取阶段输出 `RequirementExtractionPayload`（`requirements`、`gaps`、`scope_summary`）。
   - 规划阶段输出 `CandidatePlanDraftPayload`（`tasks`、`gaps`、`scope_summary`）。
2. **引文回溯校验 (`_validate_and_enrich_citations`)**：
   - 每条要求与候选任务必须至少携带一条 `basis` 引用；
   - `source_version_id` 必须属于实际出站的来源版本，`source_id` / `snapshot_id` 须与对应来源记录一致；
   - 当出站来源包含 `fragments` 时，`basis[*].locator`（空白归一化后）与 `locator_kind` 必须匹配其中的片段。摘录须为相应 `quote` 中非空、未经改写的连续子串；省略摘录时回填对应 `quote`。无片段时，摘录须为来源正文中非空、未经改写的连续子串。
3. **四态自查与缺口表达 (`validators.py`)**：
   - 规则结论固定为四态：`按现有信息符合`、`按现有信息不符合`、`待补充信息`、`待用户核对`。
   - 缺少上位文件、附件、来源冲突或规则参数不足时，在 `gaps` 中显式记录。逐条判断以适用的规则和已确认事实为依据，整体资格仍须核对未解决的官方依据。
   - 布尔资格规则以 `rule_parameters` 表达，`value_type=boolean` 且 `rule_kind=any_of` 时，`value_text` 保持 `null`，标题与原文保存条件说明，个人是否满足仅通过四态自查表达。独立布尔标量仅接受 `true`、`false` 或 `null`，非法文本返回 `VALIDATION_FAILED`。
   - **已注册事实键与复合规则 (`any_of`)**：
     - 已注册事实键覆盖基本信息（`name`、`gender`、`birth_date`、`school`、`major`、`enrollment_year`、`graduation_year`、`political_status`）、学业表现（`gpa.rank`、`gpa.score`、`makeup_or_repeat_courses`、`non_graduation_year_credits_completed`）、语言测试（`cet4`、`cet6`、`toefl`、`ielts`）、证书（`cert`）、竞赛（`comp`）、个人经历（`experience` 与 `experience.<kind>`）以及 `other` 类别的自定义键，通过 `POST /api/v1/facts` 与 `PUT /api/v1/facts/{fact_id}` 按用户持久保存。`gpa.rank` 使用 0–100 百分位数值，如 `10/100` 对应 `10`，前 N% 使用 `<= N`；`gpa.score` 使用 0–4.0。要求抽取涉及单一已注册事实时，`normalize_requirement_field_key` 将 `field_key` 对齐至对应标准键，多事实要求同时通过 `CandidatePlanCreate.referenced_fact_keys` 将规则引用的全部已注册事实绑定至候选 `basis_input`。
     - 补考／重修合计 `makeup_or_repeat_courses` 与学分 `non_graduation_year_credits_completed` 均直接保存。学分键仅匹配官方通知中“已修完除毕业年级外的应修学分”这一口径；单独限制补考或重修且无法用合计判定的条款留待核对。`experience.<kind>` 由 `experience` 实例按类型派生。尚未纳入注册表的运行级字段（如用于全部应修学分的 `all_required_credits`）通过 `POST /api/v1/matters/{matter_id}/agent-runs` 请求级 `confirmed_facts` 传入（契约见 `docs/backend/api.md` 第 7.1 节），未提供时保持明确 `missing_info` 缺口。
     - 多路径复合规则（如排名阈值叠加补考重修次数与应修学分）使用 `rule_kind="any_of"`，`rule_parameters` 支持 `all_required`（公共前置条件列表）与 `paths[*].{label, checks}`（任一路径满足即达标），单条条件为 `{"fact", "operator" ("<=" | "<" | ">=" | ">" | "=="), "value"}`。
     - 部分事实缺失评估：前置失败或全部路径均因已确认事实失败时直接判定 `按现有信息不符合`；部分事实已通过且仍有可行路径时保持 `待补充信息`，`missing_fields` 仅保留尚未提供的字段并说明已核验结果。
   - **保守评估兜底与抽取缺口收敛**：
     - `_eval_any_of` 检测多路径条件包含或冗余（例如仅比较同一字段不同阈值的退化路径），发现冗余路径即降级为 `待用户核对`；同时合并核查 `required_fact_keys` 中未进入可执行规则的必需个人字段，缺项保持 `待补充信息`，已填但无可执行谓词时保持 `待用户核对`。
     - 独立的布尔资格或学分条件使用 `rule_kind="any_of"`（确认 `false` 直接判为 `按现有信息不符合`），材料准备清单使用 `rule_kind="materials"`（拒绝空列表及非字符串/空白键名并保持 `待用户核对`）。无可执行规则且无 `official_deadline` 的仅键要求，缺项返回 `待补充信息`、确认 `false` 返回 `按现有信息不符合`、已填其余值保持 `待用户核对`。仅携带带时区 `official_deadline` 且未声明 `required_fact_keys` 的历史期限要求确认官方截止时间依据（缺时区时保持 `待用户核对`），显式声明单一时间字段时按 `official_deadline` 核验并在解析失败或缺少时区时保持 `待用户核对`。
     - `evaluate_requirements(..., adapter_gaps=...)` 与 `_build_self_check_payload` 共用 `gap_matches_requirement`，按 `related_requirement_ids`、精确 `(source_version_id, locator)`、描述中独立要求编号以及来源级归属匹配缺口。未解决的来源缺口使相关 `matched` 条件进入待核对。对所有路径均被已确认的排名门槛排除的复合排名规则，`missing_basis` 与 `ambiguous_clause` 保留在缺口列表中，逐条结论保持 `not_matched`。影响该条款年度、对象或排名口径适用性的缺口应标为 `scope_unclear`，相关条件继续待核对；来源可用性和候选确认约束保持生效。
     - 抽取声明规则所需的 `required_fact_keys`。个人事实缺口由后端依据本次自查结果生成；全局缺口、逐条结果和候选计划统一使用这些缺项，并保留模型报告的独立来源缺口。
   - **缺口影响范围**：抽取与规划阶段的 `SourceGap` 可携带 `affected_fact_keys`（影响的事实键）和 `affects_applicability`（是否影响本条年度、对象或判定口径）。未提供时保留既有处理；字段会随运行结果、检查点及持久化的 `self_check.gaps` 保存。缺口描述与原文位置保持可回看，整体资格核对不由单条结果代替。
     - 仅缺少通用上位文件、且原文已明确本条年度、对象和条件时，使用 `missing_basis` 或 `missing_attachment`、`affected_fact_keys=[]`、`affects_applicability=false`。这种参考依据缺口保留在结果中；只有后端根据已确认排名独立排除全部路径时，才保留本条 `not_matched`。模型的范围标记不能单独把缺少依据的条款判为 `matched`。
     - 对已确认排名排除全部路径的复合规则，明确只影响学分或补考重修的缺口不覆盖 `not_matched`。受影响事实键必须属于该要求已声明的事实；未知键继续进入待核对。前 10% 的课程缺项仍返回 `missing_info`，课程范围不明仍能阻止“符合”。
     - 明确影响 `gpa.rank`、年度、对象或判定口径的缺口保留待核对；`repost_only`、`expired_source`、`read_failed` 始终保留拦截。引文无效继续作为响应校验失败处理。
     - 用户可通过现有个人事实接口更正信息并重新自查，依赖旧事实的候选继续按版本标记失效。反馈原文提取问题时需核对来源后重算，不能直接把资格结论改为通过。
   - 规划阶段完成后，将抽取与规划的来源缺口合并并重新执行确定性评估，再生成缺项并持久化要求、候选及运行检查点；新发现的适用性问题必须在上述读回入口保持一致。
4. **候选任务依赖与编号冲突校验**：
   - `validate_candidate_plan` 校验工作区版本一致、`task_id` 唯一、经 `build_client_item_id_map` 规范化并截断至 `80` 字符后的 `client_item_id` 非空且无冲突、`depends_on` 仅引用同计划内已存在任务且依赖图无环、`suggested_date` 不晚于官方截止日期。
   - Agent 运行仅保存 `WAITING_CONFIRMATION` 状态的待确认候选计划，必须在用户显式确认后才创建正式任务。

---

## 三、错误码映射约定

模型适配器（`backend/model_adapter.py`）负责 HTTP 调用、超时控制与响应 JSON 校验；Agent 层（`StructuredModelAdapter._invoke_model`）统一映射如下，失败时显式返回错误状态，不写入或伪造成功候选：

| 适配器异常代码 / 类型 | Agent 错误码 (`AgentErrorCode`) | 语义与处理 |
| --- | --- | --- |
| `CONFIG_ERROR` | `MODEL_ERROR` | 模型地址、模型名、API Key 或超时配置非法 |
| `SERVICE_ERROR` | `MODEL_ERROR` | 上游模型服务返回非 2xx 或通信异常 |
| `TIMEOUT` / `TimeoutError` | `TIMEOUT` | 单次请求超过配置超时（默认 180 秒，适配器不自动重试） |
| `INVALID_RESPONSE` / `ValidationError` | `VALIDATION_FAILED` | 返回非完整 JSON、字段结构不匹配或引文回溯校验失败 |

---

## 四、P0 与 P1 个人事实及材料草拟外发边界

| 能力阶段 | 外发内容范围 | 授权与校验要求 |
| --- | --- | --- |
| **P0 推免分析** | 事项目标（<= 200 字）、白名单 `public_scope` + `scope_year`、筛选去重后的公开来源片段与定位；授权时增加事实键目录、要求引用的事实值与后端自查结果 | 公开资料无需授权。个人事实按常驻授权或本次运行的临时同意发送；未授权时只在本地完成规则自查，个人事实与私有附件不出站 |
| **P1 材料草拟（待集成）** | 仅限用户为本次草拟选取的已确认事实值、目标要求摘要与草拟指令 | 1. 常驻授权开启时直接使用；关闭时由用户为本次草拟申请临时同意，指定事实并绑定事项；<br>2. 服务端核对所选事实为本人当前有效确认版本，按所选事实推导授权类别；<br>3. 临时同意在创建后 15 分钟内未使用即失效，使用后立即失效，不改变常驻开关；<br>4. 普通对话与后台运行不得据此自动发送个人事实；<br>5. 常驻授权关闭或临时同意失效后停止后续发送并重新取得授权；<br>6. 未知事实编号、缺项编造或格式无效草稿直接拒绝，用户保留编辑、接受与拒绝决定权 |
