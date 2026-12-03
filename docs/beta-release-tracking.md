# OfferPilot Beta 验收追踪与发布记录

| 项目 | 内容 |
| --- | --- |
| 团队与负责人 | 鹦伟达 · 魏之皓（PM） |
| 冲刺周期 | 2026 年 11 月 25 日至 12 月 3 日，北京时间（UTC+8） |
| 跟踪入口 | [Beta 里程碑](https://github.com/LotteryCamp/OfferPilot/milestone/2) · [范围与发布 #71](https://github.com/LotteryCamp/OfferPilot/issues/71) · [测试与验收 #78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| 验收基线 | [#78 实际验收候选 `61fe70c`](https://github.com/LotteryCamp/OfferPilot/commit/61fe70cb681ce57bd62472a9213dd443815a65a6) |
| 当前主分支 | [`c1af6b9`](https://github.com/LotteryCamp/OfferPilot/commit/c1af6b9e1d99bf07a20248fc69930f4682db2540)，包含 #102 与 #107；尚无该提交上的完整回归记录 |
| 最近核对 | 2026 年 12 月 2 日 |
| 当前发布判断 | **No-Go / 有条件继续验收**。依据当前验收证据暂缓发布。真实模型、浏览器主流程及备份恢复仍待验证。 |

## 1. 本轮交付范围

**P0 推免个人工作区**覆盖注册或登录、创建个人事项、读取公开通知、查看适用范围与原文依据、补录本人确认的排名、重新自查、审阅候选计划，以及确认后生成并读回个人任务。账户隔离、会话恢复、错误反馈、迁移和演示环境也纳入验收。

推免自查用于辅助核对规则和个人材料，不构成学校资格认定。官方通知与用户确认的事实用于逐条核验，信息不足时保留待核对状态。个人截图、沟通记录等仅作为当前事项线索。个人工作区、导入件与生成草稿由本人审阅和处置。

**P1 扩展**包括一个竞赛事项样例，以及个人材料草拟、编辑和 DOCX 导出。本轮优先验收推免 P0。竞赛保留样例和接口冒烟记录，材料助手与 DOCX 导出暂缓纳入发布。

## 2. 已合并交付

| PR | 合并提交 | 交付 |
| --- | --- | --- |
| [#91](https://github.com/LotteryCamp/OfferPilot/pull/91) | `1cf64c9` | 前端账户与会话集成 |
| [#96](https://github.com/LotteryCamp/OfferPilot/pull/96) | `7448e8e` | 分析运行恢复与按批次查看自查结果 |
| [#98](https://github.com/LotteryCamp/OfferPilot/pull/98) | `2fb2922` | 状态变更请求来源校验 |
| [#89](https://github.com/LotteryCamp/OfferPilot/pull/89) | `ff926e6` | 公开 PDF 导入、快照及页码引用回看 |
| [#99](https://github.com/LotteryCamp/OfferPilot/pull/99) | `61fe70c` | 用户级个人事实档案、模型事实访问授权及排名事实对齐 |

PDF 支持事项内导入和页码引用回看。Agent 分析入口按当前契约使用公开 HTML。PDF Agent 分析不计入本轮 P0 验收。

## 3. 候选版本测试结果

以下结果由 QA 在验收候选 `61fe70c`、Windows 11、PostgreSQL 16.16、Python 3.13、Edge 环境记录。实际执行结果见 [QA 验收汇总](https://github.com/LotteryCamp/OfferPilot/issues/78#issuecomment-7336336654)。后续合入主分支的 #102、#107 尚未包含在这组测试结果中，发布判断前需在最终候选上完成受影响场景回归。

| 检查 | 实际结果 |
| --- | --- |
| `uv run pytest tests -q` | **361 passed，6 skipped** |
| `uv run pytest db/tests -q` | **16 passed，3 个 subtests passed** |
| `npm run test:matters:live` | **5 passed，3 skipped** |

live 跳过项包括短会话到期和真实 Agent 排名重新自查。跳过项不记为通过。

## 4. P0 验收矩阵

| 编号 | 场景 | 当前状态 | 仍需的证据 | 负责人/入口 |
| --- | --- | --- | --- | --- |
| P0-01 | 认证与会话 | 部分通过 | live 已验证注册、登录、退出、刷新恢复、双标签同步及注销后的 401 未授权反馈。短会话自动到期仍待测。 | 陈常群、何慧渊 · [#75](https://github.com/LotteryCamp/OfferPilot/issues/75) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-02 | 私有数据隔离 | 部分通过 | 后端自动化覆盖行级安全（RLS）和跨账号拒绝。live 已验证同一浏览器双标签切换账号后，旧账号事项从两个标签消失。来源、个人事实、授权、候选、材料和任务等其他数据类型的浏览器级切换核验仍待补。 | 李义东、陈常群、何慧渊 · [#57](https://github.com/LotteryCamp/OfferPilot/issues/57) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-03 | 建项与通知出处 | 部分通过 | 当前版本已验证真实建项和列表读回。在线通知读取、快照与原文定位仍缺同版本浏览器证据。 | 张锦昊、蔡信坡 · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-04 | 规则、引文与候选依赖 | API/DB 自动化通过 | 需要在当前版本用真实模型核对抽取条件、原文定位、缺口和候选依赖。 | 王智钦、杜玉鹤 · [#60](https://github.com/LotteryCamp/OfferPilot/issues/60) · [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) |
| P0-05 | 模型事实访问授权与真实联调 | 待验证 | 自动化覆盖授权契约。真实模型请求字段、授权状态和候选保存闭环尚未在当前候选执行。 | 庄凯堃、王智钦 · [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) |
| P0-06 | 排名补录与自查 | 未通过 / 待验证 | 历史版本 `9f68d93` 在排名前 40% 场景中误报「未提供学业排名」，见 [#78 验收记录](https://github.com/LotteryCamp/OfferPilot/issues/78#issuecomment-7336336654)。验收基线 `61fe70c` 尚待真实模型与浏览器联合复测，需记录前 10% 与前 40% 两次运行、事实版本、缺口、候选读回和旧候选过期状态。 | 庄凯堃、王智钦、张锦昊、杜玉鹤 · [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) · [#74](https://github.com/LotteryCamp/OfferPilot/issues/74) · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) |
| P0-07 | 拒绝候选 | API/DB 自动化通过，UI 待验证 | 浏览器拒绝后刷新，并核对正式任务数量未增加。 | 张锦昊、何慧渊 · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-08 | 确认、幂等与任务读回 | API/DB 自动化通过，UI 待验证 | 浏览器确认候选后检查任务生成、刷新与重登读回。 | 张锦昊、李义东、何慧渊 · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-09 | 依据变更与过期恢复 | API/DB 自动化通过，UI 待验证 | 页面验证依据变化后的过期提示、旧候选拦截与重新生成。另用有效候选验证确认后生成任务。 | 张锦昊、李义东、何慧渊 · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-10 | 公开 HTML 来源与失败反馈 | 部分通过 | 后端来源、快照与失败回归通过。当前候选的在线通知读取及浏览器原文定位尚无验证证据。 | 蔡信坡、张锦昊 · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-11 | 模型错误与恢复 | 部分通过 | 自动化覆盖适配器和错误处理。真实模型超时、失败恢复及页面结果仍待验证。 | 庄凯堃、何慧渊 · [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |
| P0-12 | 页面层级与交互 | 部分通过 | live 覆盖认证、建项和候选恢复。来源→排名→自查→候选→任务完整浏览器链路尚未跑通。 | 刘谦益、张锦昊、陈常群 · [#72](https://github.com/LotteryCamp/OfferPilot/issues/72) · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) |
| P0-13 | 启动、迁移与恢复 | 部分通过 | 迁移 `0001–0025`、种子、角色和 schema 测试通过。实际备份与恢复演练未执行。 | 佘博海、何慧渊 · [#77](https://github.com/LotteryCamp/OfferPilot/issues/77) · [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) |

## 5. P1 与发布范围

| 场景 | 当前证据 | 发布判断 |
| --- | --- | --- |
| 单一竞赛事项 | 有固定时钟 API 冒烟记录，覆盖建项、确认和任务依赖；当前版本完整页面流程尚未验收。 | 不作为 P0 通过依据。是否纳入演示，待页面建项、候选确认和任务读回完成后决定。 |
| 个人材料助手与 DOCX 导出 | 有设计及授权契约，当前无完整草拟、审阅、导出和本人隔离的验收证据。 | 暂列未验收，不纳入当前发布承诺。 |

## 6. 范围决定与 Agent 交接

| 检查点 | 范围或分工决定 | 依据 |
| --- | --- | --- |
| 11 月 26 日 | 推免工作区为必验范围；竞赛限一个公开通知样例；材料助手按 P0 验收进度决定集成范围。 | [Beta 里程碑](https://github.com/LotteryCamp/OfferPilot/milestone/2) · [#71](https://github.com/LotteryCamp/OfferPilot/issues/71) |
| 12 月 1 日 | 先验收推免闭环。竞赛保留 API 冒烟结果，纳入演示前需完成建项、候选确认和任务读回的页面验收。事实与授权口径以 #99 为准。 | [#71 发布检查点](https://github.com/LotteryCamp/OfferPilot/issues/71#issuecomment-7311783430) |
| 12 月 2 日 | 推免候选为 No-Go。公开 HTML 是来源分析的 P0 验收范围；PDF 导入与页码回看单独记录。材料草拟和导出仍待联调验收，暂缓纳入发布。 | [#78](https://github.com/LotteryCamp/OfferPilot/issues/78#issuecomment-7336336654) · [#79](https://github.com/LotteryCamp/OfferPilot/issues/79) · [材料后端 #105](https://github.com/LotteryCamp/OfferPilot/pull/105) |

| 交接事项 | 主责 | 交付与接手 |
| --- | --- | --- |
| 领域业务与上下文 | 王智钦 | 维护公开片段、出站字段与事实授权边界，核对规则、引文、缺口和候选任务依赖；杜玉鹤提供规则预期。 [#60](https://github.com/LotteryCamp/OfferPilot/issues/60) · [#74](https://github.com/LotteryCamp/OfferPilot/issues/74) |
| 模型适配与真实联调 | 庄凯堃 | 提供可用联调环境，负责模型请求、超时、响应校验及错误映射；张锦昊复核浏览器结果，何慧渊把同版本证据归档至 #78。 [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) · [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) |
| P1 材料交互 | 后端接口与 DOCX 由 [#103](https://github.com/LotteryCamp/OfferPilot/issues/103) / [#105](https://github.com/LotteryCamp/OfferPilot/pull/105) 跟踪；前端与 QA 以各自 Issue 的实际交付为准 | 复用事实访问授权，完成草稿审阅、事实变化提示、定稿及本人下载验证后，再登记可交付范围。 |

## 7. 风险清单

| 当前风险 | 负责人 | 解除条件与复查 |
| --- | --- | --- |
| 推免规则判断和任务计划缺少真实模型闭环证据 | 庄凯堃、王智钦、张锦昊，杜玉鹤提供规则预期 | 提供真实模型联调环境，按同一候选完成排名变更、判定、候选确认及任务读回，在 #73、#76 提交结果。 |
| 会话与私有数据浏览器覆盖仍有缺口 | 陈常群、李义东、何慧渊 | 完成短会话到期和事项之外的私有数据切换清理，将验证项登记至 #78。 |
| 在线来源证据尚待与最终候选对齐 | 蔡信坡、张锦昊 | #74 已提供领域层在线回看证据；在最终候选复验页面快照、适用范围与出处定位。 |
| 在线候选可能随依据或期限变化而过期 | 张锦昊、杜玉鹤、何慧渊 | 用各自独立的有效与过期样例验收确认和拦截，记录依据与任务数量。 |
| 部署环境的数据恢复尚缺实测记录 | 佘博海、何慧渊 | 完成 PostgreSQL 备份恢复，恢复后核对应用启动与任务读回，在 #77 登记。 |
| P1 集成与 P0 收尾并行 | 魏之皓、各模块负责人 | 先完成 P0 发布复查；竞赛和材料逐项依据实际验收结果确认范围。 |

## 8. 当前发布判断与收口任务

**截至 2026 年 12 月 2 日，结论为 No-Go / 有条件继续验收。** 后端自动化和部分浏览器流程已通过，但尚不能将 Beta P0 标为全量通过。

| 待完成事项 | 负责人 | 完成条件 |
| --- | --- | --- |
| P0-05/P0-06 真实模型与页面联合复测 | 庄凯堃、王智钦、张锦昊、杜玉鹤 | 在最终候选提交记录前 10% 和前 40% 运行、事实版本、`missing_fields`/`gaps`、候选读回及旧候选 stale 结果；将真实模型与自动化测试分开记录。 |
| 会话失效与双账号浏览器隔离 | 陈常群、李义东、何慧渊 | 复测短会话自动到期，补齐事项以外的私有数据在账号切换后的页面清理验证。 |
| 在线来源与浏览器出处回看 | 蔡信坡、张锦昊 | 在候选环境读取公开 HTML 通知，核对来源快照和原文定位。 |
| 备份与恢复演练 | 佘博海、何慧渊 | 在 PostgreSQL 16 环境完成一次实际备份和恢复，并记录步骤与结果。 |
| 最终验收归档 | 何慧渊 | 在 [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) 关联版本、环境、命令、结果和证据，未执行项保持未验证。 |
| 范围与发布记录 | 魏之皓 | 根据 #78 的最终证据决定 Go/No-Go、P1 范围、演示路线和已知限制。 |

所有验收状态以实际运行证据为准。跳过、未执行或使用旧基线的测试不得标记为当前候选通过。候选版本变更后，补测受影响场景并在 #78 更新结果。

## 9. Go/No-Go 与发布摘要

| 日期 | 基线 | 结论 | 证据 |
| --- | --- | --- | --- |
| 2026-12-02 | `61fe70c` | No-Go / 有条件继续验收 | [QA 汇总 #78](https://github.com/LotteryCamp/OfferPilot/issues/78#issuecomment-7336336654) · [QA 建议同步至 #71](https://github.com/LotteryCamp/OfferPilot/issues/71#issuecomment-7336338175) |

| 发布摘要 | 截至 12 月 2 日 |
| --- | --- |
| 已通过 | 以后端、Schema 与浏览器实际测试结果为准，见第 3 节；可展示登录、建项与已有页面结果。 |
| 未通过 / 待验证 | P0-06 保留历史失败及验收基线待复测记录。真实模型补录后自查、候选确认至任务读回，以及会话、私有数据隔离、在线来源和恢复的剩余场景见第 4 节。 |
| 扩展范围 | 竞赛保留接口级样例。材料助手与 DOCX 导出待完整验收。详见第 5 节。 |
| 最终候选 | 12 月 3 日根据 #78 的证据登记最终版本、可展示范围、剩余风险与后续 Issue。 |

## 10. 成员交付归档

| 成员 | 证据入口 | 当前待归档内容 |
| --- | --- | --- |
| 魏之皓 | [#71](https://github.com/LotteryCamp/OfferPilot/issues/71) | 本验收追踪 PR、范围与发布结论 |
| 刘谦益 | [#72](https://github.com/LotteryCamp/OfferPilot/issues/72) | 当前界面截图、设计走查和演示顺序 |
| 王智钦 | [#60](https://github.com/LotteryCamp/OfferPilot/issues/60) | P0 规则核验及 P0-06 业务结果 |
| 庄凯堃 | [#73](https://github.com/LotteryCamp/OfferPilot/issues/73) | 当前版本真实模型运行记录 |
| 杜玉鹤 | [#74](https://github.com/LotteryCamp/OfferPilot/issues/74) | 当前版本领域规则回归与竞赛样例边界 |
| 陈常群 | [#75](https://github.com/LotteryCamp/OfferPilot/issues/75) | 认证、会话与私有材料交互验证 |
| 张锦昊 | [#76](https://github.com/LotteryCamp/OfferPilot/issues/76) | 推免浏览器完整流程与页面验证 |
| 李义东 | [#57](https://github.com/LotteryCamp/OfferPilot/issues/57) | 后端账户及用户级事实已合入，联合验收由 #78 归档 |
| 佘博海 | [#77](https://github.com/LotteryCamp/OfferPilot/issues/77) | 迁移、启动及备份恢复记录 |
| 何慧渊 | [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) | P0 验收汇总及证据归档 |
| 蔡信坡 | [#79](https://github.com/LotteryCamp/OfferPilot/issues/79) | PDF 来源与页码引用已随 #89 合并 |

## 11. PM 检查点与收口流程

| 日期 | PM 核对项 | 记录位置 |
| --- | --- | --- |
| 11 月 25–27 日 | 核对 P0/P1 范围、负责人、Alpha 遗留项和验收条目。 | [Beta 里程碑](https://github.com/LotteryCamp/OfferPilot/milestone/2) · [#71](https://github.com/LotteryCamp/OfferPilot/issues/71) |
| 11 月 28–30 日 | 核对走查、集成风险、阻塞与恢复路径，按 P0 进度确认 P1 是否继续。 | 范围决定与风险清单 |
| 12 月 1 日 | 核对推免发布准入和竞赛演示范围。 | [#71 发布检查点](https://github.com/LotteryCamp/OfferPilot/issues/71#issuecomment-7311783430) |
| 12 月 2 日 | 确认候选证据、待复测项和演示顺序。 | [#78](https://github.com/LotteryCamp/OfferPilot/issues/78) · [#72](https://github.com/LotteryCamp/OfferPilot/issues/72) |
| 12 月 3 日 | 确认最终候选、Go/No-Go、验收证据、遗留项和 11 人贡献链接。 | 发布摘要与成员交付归档 |

以 `61fe70c` 作为 #78 本轮验收基线。负责人将复测结果与证据链接更新至对应 Issue，何慧渊维护 #78 汇总，PM 根据汇总更新本文件与 #71。若在 12 月 3 日截止时仍有 P0 项未通过或未验证，记录 No-Go、现场可演示范围、阻塞项与后续复测安排。
