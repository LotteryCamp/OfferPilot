---
name: OfferPilot
description: 为大学生准备的个人事项工作台，以案头档案的秩序感组织来源、计划、任务与材料。
colors:
  brand: "#33276f"
  brand-hover: "#241b55"
  lavender: "#eeebf8"
  iris: "#8a78c4"
  ink: "#232031"
  muted: "#5d5763"
  page-bg: "#f5f2ea"
  surface: "#fffdf8"
  surface-muted: "#ece7dc"
  line: "#ded7c8"
  sidebar: "#41365f"
  sidebar-ink: "#f7f4ff"
  sidebar-muted: "#c9c0dc"
  marker: "#f5e5b4"
  info-bg: "#e8f0f4"
  context-bg: "#f6ecdc"
  detail-bg: "#e5f0eb"
  success-bg: "#e7f2e9"
  warning-bg: "#faf0d8"
  danger-bg: "#f8ecec"
typography:
  display:
    fontFamily: "Songti SC, Noto Serif SC, Source Han Serif SC, SimSun, Georgia, serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.01em"
  section:
    fontFamily: "Songti SC, Noto Serif SC, Source Han Serif SC, SimSun, Georgia, serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.35
  body:
    fontFamily: "-apple-system, Segoe UI, Microsoft YaHei, PingFang SC, Noto Sans SC, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.65
  label:
    fontFamily: "-apple-system, Segoe UI, Microsoft YaHei, PingFang SC, Noto Sans SC, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.5
  mono:
    fontFamily: "Cascadia Mono, Consolas, SFMono-Regular, Liberation Mono, Courier New, monospace"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  control: "8px"
  panel: "14px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  xxl: "24px"
  section: "32px"
  page-top: "40px"
components:
  button-primary:
    backgroundColor: "{colors.brand}"
    textColor: "#ffffff"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  button-primary-hover:
    backgroundColor: "{colors.brand-hover}"
    textColor: "#ffffff"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "40px"
  card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.panel}"
    padding: "24px"
  sidebar-item:
    backgroundColor: "{colors.sidebar}"
    textColor: "{colors.sidebar-ink}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
---

# Design System: OfferPilot

## Overview

界面采用“案头档案”的工作台气质：暖米色桌面、纸质卡片、深紫侧栏与淡紫批注。视觉层级由字体与留白建立，边界由细线建立，强调由克制的色块建立。整体服务长期、重复的办理工作，信息密度可以高，装饰必须为阅读让路。

两类字体分工明确：标题、事项名称与关键决定使用宋体，带来档案与文稿的编辑感；界面文字、表单与操作使用系统无衬线体；版本号、日期、计数与编号使用等宽字体。

## Colors

| 角色   | Token              | 值        | 用途                                 |
| :----- | :----------------- | :-------- | :----------------------------------- |
| 品牌   | `--page2-brand`    | `#33276f` | 主按钮、当前导航、关键链接、计划决定 |
| 品牌深 | `--brand-hover`    | `#241b55` | 主按钮悬停与按下                     |
| 薰衣草 | `--page2-lavender` | `#eeebf8` | 当前分类、待办提示、决定面板底色     |
| 鸢尾   | `--iris`           | `#8a78c4` | 次级强调与图标                       |
| 正文   | `--page2-ink`      | `#232031` | 标题与正文                           |
| 次要   | `--page2-muted`    | `#5d5763` | 说明、时间、辅助信息                 |
| 桌面   | `--page2-bg`       | `#f5f2ea` | 页面底色                             |
| 纸面   | `--surface`        | `#fffdf8` | 卡片、输入框、浮层                   |
| 纸面暗 | `--surface-muted`  | `#ece7dc` | 提示区与次级面板                     |
| 细线   | `--page2-line`     | `#ded7c8` | 卡片边界、分隔线                     |
| 侧栏   | `--sidebar-bg`     | `#41365f` | 全局导航                             |
| 标记   | `--marker`         | `#f5e5b4` | 自查结果、引用与需要注意的结论       |

语义底色各配一档浅底与深字：信息 `--info-bg`、上下文 `--context-bg`、详情 `--detail-bg`、成功 `--success-bg`、警告 `--warning-bg`、危险 `--danger-bg`。语义色只用于状态与依据，不能成为页面的主色。

暗色主题由 `html.dark` 作用域提供，完整映射同一组 token 并同步覆盖 Element Plus 变量。桌面与纸面转为深紫黑，细线结构保留，品牌色提亮以适配深色背景，主按钮使用浅紫底与深墨字。语义色同样成对提供深底版本。暗色值只通过 token 表达，组件内不单独写颜色。

| 角色     | Token              | 暗色值    | 用途                             |
| :------- | :----------------- | :-------- | :------------------------------- |
| 桌面     | `--page2-bg`       | `#15121d` | 页面底色                         |
| 纸面     | `--surface`        | `#1f1a2b` | 卡片、输入框、浮层               |
| 纸面暗   | `--surface-muted`  | `#2a2437` | 提示区与次级面板                 |
| 正文     | `--page2-ink`      | `#ece7f6` | 标题与正文                       |
| 次要     | `--page2-muted`    | `#b0a8c0` | 说明、时间、辅助信息             |
| 细线     | `--page2-line`     | `#3d3550` | 卡片边界、分隔线                 |
| 品牌     | `--page2-brand`    | `#b9a7ff` | 关键链接、当前导航、主按钮底色   |
| 品牌深   | `--brand-hover`    | `#c9baff` | 主按钮悬停与按下                 |
| 品牌对比 | `--brand-contrast` | `#17121f` | 品牌底色上的文字与图标           |
| 薰衣草   | `--page2-lavender` | `#2b2440` | 当前分类、待办提示、决定面板底色 |
| 侧栏     | `--sidebar-bg`     | `#221a31` | 全局导航                         |
| 标记     | `--marker`         | `#3b3220` | 自查结果、引用与需要注意的结论   |

## Typography

| 层级     | 字体   | 字号             | 字重 | 用途                     |
| :------- | :----- | :--------------- | :--- | :----------------------- |
| 页面标题 | 宋体   | `2rem`           | 600  | 每页唯一 H1              |
| 区块标题 | 宋体   | `1.25rem`        | 600  | 页面内主要分区           |
| 卡片标题 | 无衬线 | `1rem`           | 650  | 事项、任务、事实条目     |
| 标签     | 无衬线 | `0.875rem`       | 500  | 表单标签、导航、按钮     |
| 正文     | 无衬线 | `0.9375rem`      | 400  | 段落与说明               |
| 辅助     | 无衬线 | `0.75–0.8125rem` | 400  | 时间、脚注、字段状态     |
| 数据     | 等宽   | `0.8125rem`      | 400  | 版本号、日期、比例、计数 |

标题使用宋体并保持正常字距；不使用全大写眉标、编号小标题或装饰性字母间距。正文行高 1.6–1.7，长文本最大宽度约 68 字符。

## Layout

- 外壳：左侧固定 `244px` 深紫侧栏，右侧为主列；页面内容直接从主列顶部开始，当前位置由页面标题呈现。
- 侧栏自上而下为品牌、主导航、工作区快捷入口与账户区；工作区快捷入口由应用外壳提供，各页面始终列出全部事项，当前事项以高亮标出；账户区固定在侧栏底部，显示头像、姓名与邮箱，点击后展开账户菜单：身份信息、个人账户与退出登录。
- 侧栏顶部提供收起按钮，收起后为 `68px` 图标栏，保留品牌图标、导航图标与账户头像；名称通过悬停提示补充，收起状态保存在本地，账户菜单在图标栏右侧展开。
- 窄屏：侧栏收为顶部浮动工具栏，显示品牌与菜单按钮；主导航、工作区入口与账户收进下拉菜单，点击外部、按 Esc 或切换路由时关闭，账户菜单同样从账户行展开。
- 页面：最大宽度 `1240px`，水平内边距 `clamp(24px, 3.3vw, 48px)`；窄页面使用 `880px`。
- 事项工作区：标题区、下划线标签栏与页面内容依次排列；标签栏在窄屏横向滚动，不换行。
- 两栏内容：来源与计划页约为 `620 : 472`，任务页约为 `720 : 372`；低于 `1100px` 时堆叠。
- 列表与卡片：事项列表使用整行档案条目，条目之间用细线分隔；证据与要求在同一卡片内以细线分节，不嵌套卡片。
- 个人事实库：桌面端使用 `180px` 分类栏与内容区并排，窄屏改为横向胶囊分类。
- 账户页：个人账户卡片（「编辑资料」打开居中弹窗）、外观卡片与模型读取个人事实卡片单列排列。

## Elevation & Depth

界面默认无阴影。层级由底色差与细线表达：

- 卡片：`1px` 细线 + `--radius-panel`，不使用投影。
- 提示与决定区：浅色语义底，不加边框或多层阴影。
- 浮层与下拉：纸面底色 + `--shadow-raised`，用于脱离文档流的内容。
- 交互反馈：悬停只改变背景或文字色，移动幅度不超过 `1px`。

## Shapes

- 控件圆角 `8px`，面板圆角 `14px`，状态与标签使用胶囊圆角。
- 按钮高度 `40px`，输入框高度 `40px`；移动端保持单列与可点按尺寸。
- 图标使用内联 SVG 线性图标，默认 `18px`、描边 `1.75`；不把字符符号当作图标。
- 进度使用细轨道；没有任务时不显示空轨道。

## Components

### Buttons

主按钮为品牌底色与对比色文字：浅色主题为深紫底白字，暗色主题为浅紫底深墨字。次按钮为纸面底细线边框。按钮文字使用标签字号与 600 字重，最小高度 `40px`。危险操作沿用语义危险色。文字链接与按钮链接共享 `40px` 的可点击高度。

### Navigation

侧栏导航使用图标加文字，收起后只保留图标并以悬停提示补充名称；当前项使用半透明白底与浅紫文字，不使用左侧色条。侧栏底部为账户区，显示头像、姓名与邮箱，并与上方内容以细分隔线分开；账户区是打开账户菜单的触发点，菜单沿用侧栏深紫底色，顶部重复身份信息，下方为个人账户与退出登录两项，退出登录放在菜单内以避免误触。页面内的分类使用胶囊按钮或下划线标签：事实库使用胶囊，事项工作区使用下划线标签。

### Cards / Containers

卡片一律为纸面底、细线、`14px` 圆角、`24px` 内边距。页面内同一层的卡片不嵌套。上下文卡使用暖色 `--context-bg`，决定卡使用薰衣草 `--page2-lavender`，状态卡按语义色取底色。

### Inputs / Fields

输入框为纸面底、细线、`8px` 圆角，聚焦时显示 `2px` 鸢尾焦点环。标签在输入框上方，使用 `0.8125rem`、500 字重；字段状态（未填写、版本号）右对齐并以等宽字体呈现。错误文字使用危险色，位于字段下方。

### Evidence and Self-check

证据块使用标记底色与完整细边框，呈现为批注纸上的高亮段落。自查结果按“符合 / 待核对 / 不符合”使用成功、警告、危险三档语义色，并始终附带文字状态。Agent 运行结果只显示服务端返回的状态、时间、来源与事实访问范围。

### State Panels

加载、空状态、不可用与错误共用同一面板结构：图标、标题、说明与可选的重试按钮。图标使用真实 SVG，说明文字限制在 `460px` 左右以便阅读。

## Do's and Don'ts

- 使用暖米色桌面与纸面卡片建立层次；不要用大面积纯白或冷灰。
- 使用细线与留白分隔信息；不要用阴影堆叠或嵌套卡片。
- 标题使用宋体；数据和版本使用等宽字体；不要把它们用于正文段落。
- 每个页面只有一个宋体大标题；不要在标题上方添加眉标。
- 颜色必须附带文字说明；不要用颜色单独表达状态。
- 图标使用内联 SVG；不要使用 `●`、`→`、`＋` 等字符代替图标。
- 交互状态在 `140–200ms` 内完成；不要使用弹跳、缩放或持续动画。
- 窄屏优先保证可读与可点按；不要为保持桌面布局而压缩字号或隐藏关键操作。
