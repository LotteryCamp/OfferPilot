# Beta 推免工作区 12 月 2 日实机复核

2026 年 12 月 2 日 · 验收基线 `61fe70c` · Microsoft Edge

**部分通过。** 工作区、来源读取、排名保存与读回及页面恢复状态已通过复核。390 px 的来源页首屏仍需调整。真实模型自查及候选决定到正式任务的连续链路待联合验收。 [#72 验收要求](https://github.com/LotteryCamp/OfferPilot/issues/72#issuecomment-7335529494)

对照 [设计交接](beta-handoff.md)、[关键状态](beta-page-states.md)及 [11 月 28 日走查](beta-1128-implementation-review.md)。

## 基线复核

| 页面或状态 | 验收结论 | 页面截图 |
| --- | --- | --- |
| 工作台与事项概览 | 桌面和窄屏均可建项并进入工作区。 | [空工作台](images/beta-20261202/workspace-empty-1440.png) · [桌面概览](images/beta-20261202/overview-1440.png) · [窄屏概览](images/beta-20261202/overview-390.png) |
| 来源、候选和任务空态 | 各页显示对应空态。概览和三种空态在 1440、1100、700、390 px 下均无页面级横向溢出。 | [无来源](images/beta-20261202/sources-empty-390.png) · [无候选](images/beta-20261202/plans-empty-390.png) · [无任务](images/beta-20261202/tasks-empty-390.png) |
| 已读来源 | 桌面首屏可见当前快照和排名补录入口。390 × 844 px 下，补录按钮位于首屏以下。 | [桌面](images/beta-20261202/sources-read-1440.png) · [1100 px](images/beta-20261202/sources-read-1100.png) · [700 px](images/beta-20261202/sources-read-700.png) · [390 px](images/beta-20261202/sources-read-390.png) |
| 排名补录 | 可保存本人确认的排名，刷新后可读回已保存版本。 | [排名表单](images/beta-20261202/ranking-form-390.png) · [已保存排名][ranking-saved] |
| 加载与恢复 | 来源加载、读取失败及重试入口清楚。会话失效后引导重新登录。 | [加载](images/beta-20261202/sources-loading-390.png) · [读取恢复](images/beta-20261202/sources-offline-390.png) · [重新登录](images/beta-20261202/session-expired-390.png) |

## 已保存的业务示例

以下截图来自已合入的 #102，可用于演示带数据的工作区。 [#102 验证记录](https://github.com/LotteryCamp/OfferPilot/pull/102)

| 已有画面 | 观察 |
| --- | --- |
| [历史自查][history-batches] | 显示历史结果的保存时间，并在当前排名较新时提示重新自查。 |
| [依据变化的候选][stale-candidate] | 显示受影响的事实、确认阻断原因和重新分析入口。 |
| [已拒绝候选][rejected-plan] | 显示拒绝时间和本次未创建任务的结果。 |
| [已确认后的正式任务][task-readback] | 显示任务数量、期限、准备日、前置关系和计划来源。 |

## 12 月 3 日演示顺序

1. **事项概览**。说明当前事项和下一步，从页签进入来源与条件。
2. **来源与自查**。展示已读通知、发布主体、当前快照和原文入口。用已有历史自查页面展示保存时间、排名变动提示及待核对项。
3. **排名补录**。展示名次、总人数、比例预览、本人确认和保存版本。
4. **候选审阅**。打开演示库中已有的有效待确认候选，展示版本、任务影响和一条依据。勾选核对后，点击「确认采用并创建任务」。该步骤可直接使用已保存候选。
5. **阶段与任务**。查看确认结果与正式任务，刷新核对同一批任务的期限和依赖。
6. **状态与窄屏**。展示独立案例的依据变化和已拒绝状态，再补充 390 px 来源首屏及加载、空态和重试入口。

**备用演示**。模型未就绪时直接使用演示库中已保存的候选；若库中也没有可确认候选，先用[候选审阅与条目依据画面][candidate-review]讲解核对项和确认入口，再展示[已确认后的正式任务画面][task-readback]。确认与任务读回的既有实测可查阅 #85。 [#85 确认与读回记录](https://github.com/LotteryCamp/OfferPilot/pull/85#issuecomment-7215814334)

## 收口事项

- **#76 前端**优先处理 390 px 来源页首屏。候选阻断状态应优先提供重新分析，任务页应汇总确认结果与本次新增任务，并集中计划入口。
- **#73／#76 联合验收**。用真实模型验证补录后自查结果使用当前排名，证据不足的条目保留「待核对」。确认、拒绝使用独立候选，核对确认后任务可读回、拒绝后任务数量不变。 [模型联调](https://github.com/LotteryCamp/OfferPilot/issues/73) · [前端收口](https://github.com/LotteryCamp/OfferPilot/issues/76)

[ranking-saved]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/beta-20261202/ranking-saved.png
[history-batches]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/beta-20261202/history-batches.png
[stale-candidate]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/beta-20261202/stale-candidate.png
[rejected-plan]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/beta-20261202/rejected-plan.png
[task-readback]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/beta-20261202/task-readback.png
[candidate-review]: https://github.com/LotteryCamp/OfferPilot/blob/3955e1c23b28a0a518d5d83a889b201517c53e91/docs/frontend/images/candidate-review.png
