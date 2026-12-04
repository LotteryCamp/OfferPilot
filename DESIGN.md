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

<!-- impeccable:design-map -->

Name: OfferPilot
Colors: brand #33276f, brand-hover #241b55, lavender #eeebf8, iris #8a78c4, ink #232031, muted #5d5763, page-bg #f5f2ea, surface #fffdf8, surface-muted #ece7dc, line #ded7c8, sidebar #41365f, sidebar-ink #f7f4ff, sidebar-muted #c9c0dc (+7 more in the frontmatter)
Fonts: Songti SC (display, section); -apple-system (body, label); Cascadia Mono (mono)
Spacing: xs 4px, sm 8px, md 12px, lg 16px, xl 20px, xxl 24px, section 32px, page-top 40px
Radius: control 8px, panel 14px, pill 999px
Full: .impeccable/design-full.md (read a section when you need its detail)

## 暗色主题

界面在 `html.dark` 作用域启用暗色 token。默认跟随系统深浅色，用户可在设置页选择跟随系统、浅色或深色，偏好保存在本机浏览器。

暗色保留案头档案的结构与暖紫气质：桌面与纸面转为深紫黑，细线结构不变，品牌色提亮到 `#b9a7ff`，主按钮改为浅紫底深墨字。语义色成对提供深底版本，Element Plus 变量同步覆盖。

| 角色     | Token              | 暗色值    |
| :------- | :----------------- | :-------- |
| 桌面     | `--page2-bg`       | `#15121d` |
| 纸面     | `--surface`        | `#1f1a2b` |
| 纸面暗   | `--surface-muted`  | `#2a2437` |
| 正文     | `--page2-ink`      | `#ece7f6` |
| 次要     | `--page2-muted`    | `#b0a8c0` |
| 细线     | `--page2-line`     | `#3d3550` |
| 品牌     | `--page2-brand`    | `#b9a7ff` |
| 品牌深   | `--brand-hover`    | `#c9baff` |
| 品牌对比 | `--brand-contrast` | `#17121f` |
| 薰衣草   | `--page2-lavender` | `#2b2440` |
| 侧栏     | `--sidebar-bg`     | `#221a31` |
| 标记     | `--marker`         | `#3b3220` |
