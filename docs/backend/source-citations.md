# 公开来源读取接口

本模块使用无头 Chromium 读取公开 HTML 通知或 PDF 附件，执行页面脚本与 iframe，清洗页面模板，返回可供当前事项引用的正文片段。

## 调用

从仓库的 `backend` 目录运行：

首次运行前安装 Chromium：

```powershell
uv run playwright install chromium
```

```powershell
uv run --locked python -m backend.sources https://math.fzu.edu.cn/info/1171/10393.htm --publisher "福州大学数学与统计学院" --scope-year 2027 --scope "2027 届、本院、校内推免推荐"
```

在后端代码中可以直接调用同一接口。

```python
from backend.sources import SourceReadError, read_public_source

try:
    source = read_public_source({
        "url": "https://math.fzu.edu.cn/info/1171/10393.htm",
        "publisher": "福州大学数学与统计学院",
        "scope_year": 2027,
        "scope": "2027 届、本院、校内推免推荐",
    })
except SourceReadError as error:
    failure = error.as_dict()
```

`read_public_html` 保留为不经浏览器的静态 HTML 读取入口；`parse_public_html` 用于解析已取得的 HTML。

| 返回字段 | 含义 |
| :--- | :--- |
| `url`、`title`、`publisher`、`published_date` | 最终 URL、网页标题、调用方给定的发布主体、网页明确标出的发布日期 |
| `scope_year`、`scope` | 调用方按约定样例提供的适用年度与范围 |
| `fetched_at` | 本次成功获取网页的时间 |
| `source_id`、`snapshot_id`、`content_hash` | 由最终 URL 生成来源标识；快照标识由最终 URL 与规范化正文摘要生成。`content_hash` 为 `normalized_text` 的 SHA-256，正文不变时同一 URL 生成同一快照 |
| `matter_id` | 调用方传入的事项标识 |
| `normalized_text`、`fragments` | 规范化正文和按原文顺序整理的片段。每个片段含原文、结构化位置和可读位置 |

## 渲染与清洗

| 阶段 | 行为 |
| :--- | :--- |
| 浏览器 | 无头 Chromium，桌面 Chrome 标识，`zh-CN`，`Asia/Shanghai`，1440×900。阻止图片、音视频、字体、清单与 WebSocket，降低带宽与副作用 |
| 等待 | 等待 `domcontentloaded`，再等待网络空闲最多 5 秒；滚动页面触发懒加载，正文长度稳定后结束。总时限由 `timeout_seconds` 控制 |
| 框架 | 从主页面与子 iframe 中选择正文最多的框架。页面出现验证码或安全验证标记且正文过短时返回 `blocked_by_site` |
| PDF | 直接访问 PDF、站点以附件返回的下载文件，以及 `viewer.html?file=...pdf` 形式的 PDF.js 内嵌附件都按页提取文字。内嵌附件以通知页 URL 与页面标题作为来源标识 |
| 清洗 | 移除脚本、样式、导航、页脚、侧栏、搜索与登录表单、隐藏元素与常见导航、分享、推荐、面包屑类名；包裹正文的表单容器保留其内容。用 Trafilatura 提取标题、段落、列表、引用、代码与表格，提取文字过少时回退到内置块解析器 |
| 限制 | HTML 响应受 `max_bytes` 限制；PDF 下载上限 4 MiB，最多 50 页、25 万字符；片段数量受 `max_fragments` 限制 |

清洗按确定性规则执行，不调用模型选择段落。`normalized_text` 与 `fragments` 是清洗后的正文，完整原文保留在官网链接。

HTML 支持章节、文本段和表格行定位。PDF 用 `page` 保存从 1 开始的实际页码，显示为「第 N 页」。跳过没有文字的页面时，后续引用保留原页码。PDF 仅提取文字层。

在「来源与条件」中，点击要求依据里的「查看第 N 页引文」，可打开对应快照并定位到该页提取的原文。原始附件由官网提供；通知页使用 PDF.js 查看器内嵌附件时，读取器直接提取附件文字，来源仍指向通知页。Agent 引用 PDF 页码时，摘录按空白归一化与该页原文核对；摘录无法逐字匹配时，引文使用该页提取的整页原文。

读取只访问公开 HTTP/HTTPS 地址，浏览器请求与每次跳转都校验目的地址。文件超限返回 `response_too_large`，超页数返回 `pdf_page_limit`，提取文字超限返回 `pdf_text_limit`，页码引文数超限返回 `pdf_fragment_limit`。解析器限制流的解压大小和解析工作量，触及限制时返回 `pdf_resource_limit`。无法解析返回 `pdf_parse_error`，加密返回 `pdf_encrypted`，无可提取文字返回 `pdf_no_text`。页面渲染失败返回 `render_failed`，站点要求浏览器验证返回 `blocked_by_site`。这些错误都在登记快照前返回。命令行以非零状态退出，并输出错误码和是否可重试。

## 读取服务

API 与浏览器渲染可以分进程部署。读取服务是一个内部 FastAPI 应用：

| 项目 | 内容 |
| :--- | :--- |
| 启动 | `python -m backend.sources.service` |
| 接口 | `GET /healthz`、`POST /read` |
| 鉴权 | 设置 `OFFERPILOT_SOURCE_READER_TOKEN` 后，`POST /read` 要求 `X-OfferPilot-Reader-Token` 相同 |
| 监听 | `OFFERPILOT_SOURCE_READER_HOST` 默认 `0.0.0.0`，`OFFERPILOT_SOURCE_READER_PORT` 默认 `8100` |
| 并发 | 每个进程最多同时渲染 2 个来源；等待超过一次请求的 `timeout_seconds` 后返回可重试的 `reader_busy` |

后端设置 `OFFERPILOT_SOURCE_READER_URL` 后通过 `POST /read` 调用读取服务，并携带 `OFFERPILOT_SOURCE_READER_TOKEN`；未设置 URL 时在 API 进程内直接读取。读取服务连接失败返回 `reader_unavailable`，鉴权失败返回 `reader_unauthorized`，无效响应返回 `reader_error`。Compose 部署把读取服务放在独立容器与独立网络，应用容器通过 `reader:8100` 访问。

## 事项接入和引用

1. 前端在已确认归属的事项下调用 `POST /api/v1/matters/{matter_id}/sources/read`，请求体包含 `url`、`publisher`、`scope_year` 和可选的 `scope`、`title`。业务接口读取公开 HTML 或 PDF，保存共享来源、快照和原文片段，立即关联当前事项，并返回 `source`、`snapshot`、`created` 与 `document`。[业务接口](api.md)
2. `document` 按 Agent 的来源文档结构返回登记后的来源与快照标识、版本号、获取时间、来源状态和原文片段。事项的分析请求按 `source_urls` 重新读取公开 HTML 或 PDF 来源；PDF 按页返回文字层和页码。
3. Agent 将生成的要求和出处交给同一事项的 `POST /api/v1/matters/{matter_id}/requirements`。要求保存后与来源快照一并出现在 `GET /api/v1/matters/{matter_id}/sources`；尚未生成要求时，已读取来源同样可以回看，其要求列表为空。

需要分别控制读取与登记两个阶段时，可以直接调用本模块：用 `source_registration_payload(result)` 生成 `POST /api/v1/matters/{matter_id}/sources` 的请求体，登记成功后用 `source_document_from_registration(response)` 生成 Agent 输入。登记返回的来源标识、快照标识和版本号优先于读取阶段的临时结果。

## 固定样例与复现

样例 `FX-S4-2027-FZU-MATH` 使用福州大学数学与统计学院发布的 2027 年推免工作方案。发布日为 2026 年 9 月 8 日，原文第（5）项包含提交截止时间和材料要求。本通知的提交期限为 2026 年 9 月 10 日，用于历史回放。测试使用真实网页快照及其抓取时间，核对来源字段、快照标识、第（5）项定位和失败反馈。

接口联调由 `tests/test_api_flow.py` 中的 `test_read_public_source_registers_snapshot_for_citation` 覆盖：使用同一网页快照回放读取，经业务接口登记来源与快照，再用返回的片段写入要求并读取来源链。该测试需要 PostgreSQL 测试库。

### 公开 PDF 附件样例

| 场景 | 官方来源 | 体积与页数 | 定位与提取结果 |
| :--- | :--- | :--- | :--- |
| 材料科学与工程学院 2027 年推免复试 | [官网通知](https://cl.fzu.edu.cn/info/1072/19700.htm) · [附件 4 学生体格检查表](https://cl.fzu.edu.cn/system/_content/download.jsp?owner=1747125295&urltype=news.DownloadAttachUrl&wbfileid=18297473) | 66,723 字节，2 页 | 通知的第 130 段列出附件。PDF 读取成功并保存附件 URL、获取时间、内容摘要以及第 1、2 页引文。刷新后从要求的依据打开第 2 页引文，可以定位到保存的原文。 |
| 2026 年福建省大学生信息素养大赛校内选拔 | [校赛通知](https://lib.fzu.edu.cn/info/1066/5014.htm) · [附件 1 闽教高〔2026〕7 号](https://lib.fzu.edu.cn/system/_content/download.jsp?owner=1745232196&urltype=news.DownloadAttachUrl&wbfileid=18285437) | 2,329,058 字节，8 页 | 通知正文可读取，已保存的第 30 段可回看附件名称。PDF 无可提取文字，读取返回 HTTP 422 和 `pdf_no_text`，页面提示需人工核对，附件无快照和页码引文。 |
| 计算机与大数据学院 2027 年推免复试 | [官网通知](https://ccds.fzu.edu.cn/info/1138/11961.htm) | 397,092 字节，9 页 | 通知页通过 PDF.js 内嵌附件。读取返回页面标题、9 个页码引用和 4,851 字符正文。 |

2026 年 11 月 30 日复核的附件 SHA-256 如下，可用于确认复测时的官网文件版本。

- 推免附件 4：`8795223a993168cd9e19c75be615ab8a3d3a0a292834c254df0b6179456ad22c`
- 校赛附件 1：`7d9131f8075c99304a57514ab977d4bdfac594d9ca60d524c45c384fe2445dcc`
- 计算机与大数据学院内嵌附件：`730cc46d2931c7769ca89f153ff3888167f0f08a2aad1e318617a742983bb4b1`

在测试事项的「来源与条件」输入官网通知或附件链接，即可复测读取及回看。推免使用适用年度 2027，校赛使用 2026。

2026 年 12 月 4 日使用浏览器读取器复测：数统学院通知返回 76 个片段（1 个章节、46 个文本段、29 个表格行）；计算机与大数据学院通知页的内嵌 PDF 返回 9 个页码引用与 4,851 字符正文。

解析回归覆盖实际页码保留、损坏、文件体积超限、无文字层，以及页数、引文数量、提取文字超限和加密文件的错误码。渲染回归覆盖脚本注入、iframe、导航与页脚清洗、PDF.js 内嵌地址识别，以及私有地址在启动浏览器前的拒绝。浏览器测试需要本地 Chromium：

```powershell
uv run playwright install chromium
uv run --locked pytest tests/test_public_source_reader.py tests/test_public_pdf_source.py tests/test_rendered_source.py -q
```
