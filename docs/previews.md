# Livefile 文档首页预览

> 状态：已实现（`previews.py` + `/thumb/<document_id>`）
> 目标：文档中心每张卡片显示源文档的第一页预览，便于按内容定位，而不是只靠标题。

## 1. 行为

文档中心（`/`）的卡片顶部会显示一张 `640 × 400` 的第一页预览图。预览是**缓存**，不是文档副本：

- 原始文件仍是唯一 source of truth；
- 预览按 `document_id` 缓存在 `~/.local/state/lan-document-delivery/previews/<id>.png`；
- 缓存记录源文件的 `mtime_ns` 和 `size`，源文件变化后旧预览不再展示，直到重新生成；
- 预览图不参与评论锚点，也不改变 `/render` 或 `/view` 的内容。

没有预览的文档显示文件类型占位块（如 `MD`、`HTML`、`MP4`），不会出现破图。

## 2. 各格式的生成方式

| 格式 | 方式 |
|---|---|
| HTML / Markdown / 文本 / CSV | Chrome headless 截取 `/render/<id>/<name>` 的第一屏 |
| PDF | `pdftoppm` 第一页，缩放到 640 宽 |
| MP4 / WebM | `ffmpeg` 取第 1 秒的一帧，缩放到 640 宽 |
| PPTX / PPT | LibreOffice 转 PDF，再取第一页 |
| 图片 | 用 `/render` 页面截图，保持与阅读器一致的背景和版式 |
| ZIP / 未知二进制 | 不支持，显示占位块 |

截图使用阅读器自己的渲染链路，因此预览和点开后的版式一致（字体、标题、引用块、代码块、深色主题等）。

## 3. 生成与更新

```bash
# 只生成缺失或源文件已变化的预览
lf previews rebuild

# 强制全部重新生成（例如调整了阅读器 CSS）
lf previews rebuild --force

# 只重建一个文档
lf previews rebuild --only <document_id>
```

`document_id` 可以在文档 URL 的 `/render/<document_id>/<name>` 或数据库里找到。

建议时机：

- 首次启用预览；
- 批量导入或批量修改文档之后；
- 调整 `static/reader.css` / `static/view.css` 之后（`--force`）；
- 新增文档后（也可以只跑 `--only`）。

发布命令不会同步生成预览：`lf publish` 保持快速，预览由 `lf previews rebuild` 补齐。未生成时卡片显示占位块。

## 4. 服务端接口

```text
GET /thumb/<document_id>
```

- 只读取 `previews` 表中 `status=ready` 且与源文件 `mtime/size` 一致的记录；
- 源文件变化或预览缺失时返回 `404`，目录页自动回退到占位块；
- 响应 `Cache-Control: public, max-age=3600`，目录页图片使用 `loading="lazy"`；
- 不暴露任意文件路径，路径只来自数据库登记。

## 5. 排查

```bash
# 看生成结果
lf previews rebuild

# 直接访问某张预览
curl -I http://127.0.0.1:5191/thumb/<document_id>
```

常见失败：

| 现象 | 原因 | 处理 |
|---|---|---|
| `chrome produced no screenshot` | 文档 URL 不可达或页面超时 | 确认 livefile 在 `127.0.0.1:5191` 运行；重跑 `--only` |
| `pdftoppm produced no image` | PDF 损坏或加密 | 打开源 PDF 确认 |
| `soffice produced no pdf` | PPTX 转换失败 | 用 `soffice --headless --convert-to pdf` 手动验证 |
| 预览是旧版式 | 阅读器 CSS 改了但未重建 | `lf previews rebuild --force` |
| 卡片一直是占位块 | 预览生成失败或源文件已变 | 查 `previews.error`，重跑 rebuild |

## 6. 依赖

```text
google-chrome / google-chrome-stable
pdftoppm（poppler-utils）
ffmpeg
soffice（libreoffice，仅 PPTX/PPT）
```

缺少某一项时，对应格式会记录错误并回退占位块，不影响其他文档。
