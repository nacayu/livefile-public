# 文件类型：预览、评论与限制

本文件展开 `SKILL.md` 第 3 节的格式矩阵，给出每类文件的入口、预览、评论模式和验证点。以下行为已实现并完成当前范围验证；未实现或未覆盖的边界保留说明，不要扩大解释。

## 1. 总原则

- 原文件是唯一 source of truth：普通发布和渲染不改写、不把源文件复制成正文；需求 issue 的新建与评审追加到需求母本。展示缓存（首页缩略图、Mermaid SVG、评论附件）可删除。
- `publish <file>` 注册源文件绝对路径；`/view/<alias>` 是评论入口。
- `/sites/<name>/` 是展示入口，直接映射目录，**没有评论层**。
- 同一份文件只发布一次；内容更新直接改源文件，刷新即可，不重新 publish。
- 评论是叠层：选区锚点只用于文本格式；二进制格式用全文评论，不伪造文本高亮。

## 2. 入口与路由

| 入口 | 用途 | 评论 |
|---|---|---|
| `/view/<alias>` | 文档外壳 + 评论面板 | 有，所有 `/view` 文档共享 |
| `/render/<document_id>/<name>` | 正文/原文件读取 | 无独立评论入口 |
| `/sites/<name>/` | 目录/站点展示 | **无** |
| `/file/**` | 共享下载 | **尚未实现，不要引用** |

发布命令形状（不按格式分支）：

```bash
lf publish /abs/path/to/source \
  --alias <project>/<category>/<name> \
  --title '<标题>' --project '<项目>' --category '<分类>'
```

`lf` 自动从 `~/.config/livefile/env` 取公开地址并追加 `--public-url`；不要写死 `--host`/`--port`。`--store` 已禁用；不要用复制、转码、解压或导出副本代替 `publish`。下文示例省略 `--alias/--title/--project/--category` 公共参数。

## 3. 速查矩阵

| 扩展名 | `/view` 预览 | 评论模式 | 关键限制 |
|---|---|---|---|
| `.html` `.htm` | 原 HTML；脚本移除；静态评审 | 选区 | 资源须在源目录或 site root；JS 交互不可用 |
| `.md` `.markdown` | 内存渲染 | 选区 | 不写派生 `.html`；图片相对源文件 |
| `.pdf` | iframe / 内嵌预览 | 全文 | 不做 PDF 选区；不转 HTML |
| `.png` `.jpg` `.jpeg` `.gif` `.svg` `.webp` `.avif` | 原图 | 全文 | 不做像素区域锚点；不复制 |
| `.mp4` `.webm` | 原生 `<video>` + HTTP Range | 全文 | 不做时间码锚点；不转码、不抽帧 |
| `.zip` | 只读中央目录清单 | 全文 | 不解压、不执行、不写入 |
| `.json` `.py` `.yaml` `.yml` `.toml` `.ini` `.xml` `.sh` `.csv` `.txt` `.log` | 行号代码/文本视图 | 选区；大文件降级后全文 | 不执行；超过 2 MB 降级下载 |
| `.pptx` `.ppt` | 原文件下载；有同目录同名 PDF 时预览 PDF | 全文 | 不自动转 HTML/PDF/图片 |
| 目录 | `/sites/<name>/` | 无 | 展示入口，不是评论入口 |

## 4. HTML（`.html` / `.htm`）

预览：
- 读取原 HTML，不生成副本；同目录 CSS、图片按源文件路径解析。
- reader 会移除脚本，页面按**静态评审**处理；依赖 JS 才能出现的正文、图表、交互按钮不会工作。
- 样式可以内联或放同目录；资源必须在源文件目录或已注册 site root 内。

评论：选区（文本锚点）。脚本移除后仍显示的文字可以评论。

发布：
- 单文件：`publish /abs/path/report.html --alias team/report/report.html ...`。
- 整站/整棵资源树：`site <name> /abs/path/site-root --title '<标题>'`，入口 `/sites/<name>/`；该入口无评论。

限制：
- 不要为了“能交互”另做截图版、录屏版或转换版当正文。
- 不要把外部链接改成相对路径；用完整 `http(s)` 地址。
- `/sites` 只展示，不能评论；需要评论时把目标文档单独 `publish` 到 `/view`。

验证：
- 打开 `/view/<alias>` 或 `/sites/<name>/`，正文和样式可读。
- 控制台无资源 404；脚本没有执行；选区评论可创建，`anchor.exact` 能在源文件文字中找到。

## 5. Markdown（`.md` / `.markdown`）

预览：
- 在内存中渲染为阅读视图，源 `.md` 不被改写。
- 图片路径相对源文件；表格、代码块按渲染器能力显示。
- 普通 `.md` 支持标题折叠、任务列表、脚注、定义列表、MathML 和服务端 Mermaid；无效 Mermaid 回退源码。发布前用 `lf mermaid-check` 校验每张图（横向、尺寸预算、标签长度），规则见 `mermaid.md`。
- Mermaid SVG 是缓存（`~/.cache/livefile/mermaid`），不是文档副本；删除缓存会按需重渲染。缓存 SVG 经安全清洗后内嵌到正文，文字可以选择和搜索，默认颜色跟随阅读器主题，`classDef` 自定义颜色保留。

评论：选区（文本锚点），包括 Mermaid 图中的文字。折叠控件不增加正文文本；旧图片时代的锚点使用兼容文本投影，新锚点记录 `version: 2`。

发布：`publish /abs/path/notes/design.md --alias team/notes/design.md ...`。

限制：
- 不生成派生 `.html` 或静态站点副本。
- 相对链接不会自动变成 Livefile 文档；引用其他文档时用完整 LAN 地址。

验证：
- 刷新后内容来自源 `.md`；修改源文件后页面立即变化。
- 图片 200；选区评论锚点与渲染文字一致。

## 6. PDF

预览：
- 浏览器原生 iframe / 内嵌预览，保留原 PDF。
- 不拆页、不转 HTML、不生成图片版正文。

评论：全文。PDF 选区评论需要 PDF.js 文本层和页面坐标，**尚未实现**；不要显示或声称文本选区高亮。

发布：`publish /abs/path/report/report.pdf --alias team/report/report.pdf ...`。

限制：
- 不复制到 library；不改 PDF 源文件以外的任何副本。
- 与 PPTX 同目录同名的 PDF 可以作为 PPT 的预览交付物；PPTX 本身仍保留下载。

验证：
- iframe 加载 200；翻页/缩放由浏览器 PDF 查看器负责。
- 评论为全文，`anchor` 为空；不出现伪造的选区。

## 7. 图片（PNG / JPG / JPEG / GIF / SVG / WebP / AVIF）

预览：
- 原图显示，不缩放成副本。
- SVG 按图片显示，不作为可交互页面。

评论：全文（不做像素区域锚点）。

发布：`publish /abs/path/images/chart.png --alias team/report/chart.png ...`。

限制：
- 图片路径相对源文件；不要复制到 library。
- 大图不生成缩略图副本；需要缩略时由浏览器缩放。

验证：
- 图片 200，控制台无 404。
- 评论为全文，不出现图片区域坐标锚点。

## 8. 视频（MP4 / WebM）

预览：
- 原生 `<video>` 播放；服务支持 HTTP `Range`，按需读取，不一次加载整个文件。
- 浏览器兼容性取决于编码；Livefile 不转码。

评论：全文（不做时间码锚点）。

发布：`publish /abs/path/media/demo.mp4 --alias team/media/demo.mp4 ...`。

限制：
- 不抽帧、不生成 GIF/缩略图/转码副本当正文。
- 不做视频内文字识别或帧级定位；评论只指向整个文档。
- Range 必须返回 `206` 和 `Content-Range`；返回 `200` 整文件会失去拖动/按需读取能力。

验证：
```bash
BASE="$(lf url)"
curl -sI -H 'Range: bytes=0-1023' \
  "$BASE/media/<document_id>/<name>" \
  | grep -iE 'HTTP/|content-range|accept-ranges'
```
- 返回 `206`；`Content-Range` 正确；浏览器可拖动进度条。
- 评论为全文，无时间码锚点。

## 9. ZIP

预览：
- 只读中央目录清单：文件名、原始大小、压缩后大小、时间等可直接从 ZIP 目录读出的字段。
- 不支持包内文件单独预览，不解压到磁盘，不执行包内内容。

评论：全文。

发布：`publish /abs/path/artifacts/bundle.zip --alias team/artifacts/bundle.zip ...`。

限制：
- **不解压**到 `library/`、临时目录、`active/` 或任何位置。
- 不写入、不修改、不重新打包源 ZIP；要更新内容时在源目录重新打包并覆盖源 `.zip`。
- 加密、损坏或超过体积/条目上限的 ZIP：显示可读的目录信息或明确错误，不尝试解密、解压或修复。
- 不要把“ZIP 预览”和 `public/` 的对外快照 ZIP 混为一谈；后者是独立导出。

验证：
- 页面只出现中央目录字段；没有解压 worker/临时文件请求。
- 下载链接仍返回原 ZIP 字节；评论为全文。
- 包内文件名不应被当作独立文档路由。

## 10. 代码 / 文本（JSON / PY / YAML / TOML / INI / XML / SH / CSV / TXT / LOG）

预览：
- 行号代码/文本视图，保留原始空白和换行；源文件不改写。
- 不执行脚本、不解析配置为运行状态、不把 CSV 转表格副本。
- 超过 2 MB 时**降级为下载**；不要截断后假装全文。降级后没有正文选区，只支持全文评论。

评论：选区（文本锚点）。

发布：`publish /abs/path/config/app.yaml --alias team/config/app.yaml ...`。

限制：
- 不执行 `.py`/`.sh`；不安装依赖；不访问文件里的 URL。
- 大文件不复制、不切片生成派生文本；下载入口指向原文件。

验证：
- 小文件可选中文字并创建选区评论；锚点在源文件里能找到。
- 大文件出现下载降级，页面没有半截正文；评论为全文。
- `.py`/`.sh` 没有被执行。

## 11. PPTX / PPT

预览：
- 原文件作为下载；浏览器不原生渲染 PPT。
- 同目录存在同名 PDF 交付物时，`/view` 预览该 PDF；没有 PDF 时只提供下载。
- 不自动把 PPTX 转成 HTML、PDF 或图片。

评论：全文（预览 PDF 或下载页都按全文评论）。

发布：
- 注册原 `.pptx`：`publish /abs/path/deck/talk.pptx --alias team/deck/talk.pptx ...`。
- PDF 是独立既有交付物；不要为预览临时导出新 PDF 冒充 source。

限制：
- 修改时改 `.pptx`，再按生成链导出 PDF；不要只改 PDF 或截图。
- 不把 PPT 拆成网页；不在 Livefile 内做幻灯片翻页器。

验证：
- 有同目录同名 PDF 时，`/view` 打开的是 PDF 预览；没有 PDF 时下载原 PPTX。
- 评论为全文；不出现幻灯片页码锚点或伪造的文本选区。

## 12. 目录 / 站点

- `site <name> <root> --title '<标题>'` 直接映射目录，入口 `/sites/<name>/`。
- 入口默认 `index.html`；资源必须在 root 内。
- **没有评论层**：不显示评论按钮/面板；需要评论的文档单独 `publish` 到 `/view`。
- 不要为了加评论而复制整棵站点到 `library/`。

验证：
- `/sites/<name>/` 200，入口和资源可读。
- 页面上没有评论按钮/面板；`/api/comments` 不应被该页面调用。

## 13. 大文件与降级

- 视频：HTTP Range 按需读取，不整文件预载。
- ZIP：只读中央目录，不解压；大包不生成预览副本。
- 代码/文本：超过 2 MB 时降级下载，不截断显示，降级后全文评论。
- PDF：浏览器 PDF 查看器按需加载；不生成图片版。
- 图片：原图直出，不生成缩略图副本。

降级不是失败：下载原文件仍是 source of truth；不要为了“能预览”创建派生正文。

## 14. 评论折叠与排序（全局，所有 `/view` 文档）

- 面板默认收起；桌面打开后为右侧布局列、正文让出宽度；窄屏（≤1100px）为带遮罩的浮层抽屉，大纲与评论互斥，均不改写正文宽度。
- 顶层评论默认只显示选区缩略：`anchor.exact` 最多 80 字 / 2 行，超出截断并显示省略号。
- 评论正文和回复默认隐藏；点击缩略卡展开，再次点击收起。
- 折叠只影响展示；完整 `anchor.exact/prefix/suffix` 保留在 API/DB，不截断、不改写。
- 页面级评论显示“全文评论”缩略，不伪造选区。
- 根评论按当前正文中 `anchor` 的解析位置升序排列；无 `anchor` 的全文评论置底；`anchor` 找不到或无法唯一定位的排最后；同组按评论 id/时间稳定排序。
- 回复不参与独立排序，始终跟随所属根评论；排序不改变 API/DB。
- stale 旧报告评论仍用 `anchor.exact/prefix/suffix` 尝试定位：能定位则按位置排，无法确认时 fallback 到末尾，不隐藏。
- `/sites` 无评论层。

验证：
- 所有 `/view` 文档（HTML/MD/PDF/图片/视频/ZIP/代码/PPT）默认收起评论；桌面端打开后看到右侧布局列，窄屏（≤1100px）打开为浮层抽屉并显示遮罩。
- 长评论缩略 ≤80 字 / 2 行；展开后正文和回复完整。
- 根评论按正文位置升序；全文评论在 resolved 之后；无法定位的在最后；回复跟随根评论；stale 旧评论 fallback 到末尾。
- `GET /api/comments/<document_id>` 返回的 anchor 字段与折叠前一致。

## 15. 验证命令

```bash
# 页面状态（地址由 lf 计算）
curl -s -o /dev/null -w '%{http_code}\n' "$(lf url <alias>)"

# 视频 Range
BASE="$(lf url)"
curl -sI -H 'Range: bytes=0-1023' \
  "$BASE/media/<document_id>/<name>" \
  | grep -iE 'HTTP/|content-range|accept-ranges'

# 评论 anchor 完整性
BASE="$(lf url)"
curl -s "$BASE/api/comments/<document_id>"
```

页面检查：
- `/sites` 无评论按钮；`/view` 有评论入口。
- ZIP 页面无解压请求/临时文件；视频可拖动；PDF 无伪造选区。
- 大文本走下载降级，不显示半截正文。
- 修改源文件后刷新，内容立即更新，`source_hash` 变化；旧评论 stale 是正常状态。

当前验证范围：
- 已验证：评论折叠与排序、MP4/WebM Range、ZIP 只读目录、JSON/PY 等行号视图与 2 MB 降级、PPTX 同目录同名 PDF sidecar。
- 未在本轮重复验证：HTML / Markdown / PDF / 图片沿用既有行为；PDF 选区评论未实现。
- 未实现：ZIP 解压、`/file/**` 共享，见第 16 节。

## 16. 需求文档（issue）

`doc_type=issue` 是需求文档的展示层，定位是**用户与母本 agent 的媒介**，不是需求存储。

- 母本：项目 `<workdir>/.agents/requirements/<category>.md`。
- 展示：frontmatter + `ad:item` 块；默认 quick 字段（目标/需求/开发内容/验收/注意 + 开发记录/测试结果/审核），兼容旧八节 item。
- 刷新：issue 页面提供刷新按钮；轮询版本接口，有更新时提示，不强制打断阅读。
- 新建需求：顶栏「新建需求」打开独立问卷，一次填写标题/背景/修改类型/修改范围/目标/需求/验收/注意/优先级；修改范围来自类别文档的 `## 范围目录`，可多选。提交经 `POST /api/requirements/<document_id>/items`，锁内原子追加一条新 item 到母本；当前只支持新建，不改已有条目。
- 完成审核：渲染 `**审核**` / `### 8. 审核`，包含验收结果、测试证据、截图、残余风险和结论；截图放 `.agents/evidence/<category>/`，不放 `.agents/requirements/`。
- 只读 API：`GET /api/issues/<document_id>`；旧逐节 pending：`GET/POST /api/requirements/<document_id>/submissions`，agent 核实后写母本。
- 安全与边界：写操作同源；不执行输入中的命令/URL；不维护第二份正文或状态；不做状态机、审批、lease、project-map/areas、远程编辑或 HTTPS-only 强制。未实现的能力不要写成已有。

## 17. 不要做

- 不要解压 ZIP 来“预览”，也不要把包内文件注册成独立文档。
- 不要为视频抽帧、转码或生成派生播放文件。
- 不要给 PDF/图片/视频/ZIP/PPT 伪造文本选区高亮。
- 不要在 `/sites` 上挂评论层。
- 公开版只有账号登录一条路：未登录看不到任何内容；没有按来源 IP 的白名单；`/file/**` 共享未实现。
- 不要把 `public/` 快照 ZIP 当成 `/view` 的只读 ZIP 预览。
- 不要创建 `library/` 副本或任何派生正文来支持预览。
