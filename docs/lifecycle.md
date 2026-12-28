# Livefile 文档倒计时与暂存箱

> 状态：已实现（`lifecycle.py` + `/staging`）
> 目标：文档中心只呈现最近确实在看的文档；超过倒计时未打开自动移入暂存箱，分类和标签保持不变。

## 1. 规则

- 每个文档有独立倒计时：`document` / `file` 默认 **20 天**，`requirement` 不自动过期；可单独调整。
- 起点：
  - 从未打开过 → `registered_at`（首次登记时间）；
  - 打开过 → 最后一次打开时间 `last_opened_at`。
- 超过 `expiry_days` 没有再次打开 → 自动移入暂存箱。
- 暂存箱中的文档仍然保留原来的 `project` / `category`、全部标签和预览图。
- 恢复到文档中心后，倒计时从恢复时重新开始。

## 2. 什么算“打开”

会计时：

```text
GET /view/<alias>
GET /view/<document_id>/<name>
GET /design/<alias>
```

不计时：

```text
GET /render/<document_id>/<name>     # 阅读器 iframe、缩略图生成
GET /thumb/<document_id>             # 目录缩略图
GET /                                    # 浏览目录
GET /staging                             # 浏览暂存箱
```

这样预览生成和目录浏览不会把倒计时“刷掉”。只有真正打开阅读页才算一次访问。

## 3. 自动清理

目录页 `/` 和暂存箱 `/staging` 每次请求都会先执行一次惰性清理：

```text
遍历 archived_at IS NULL 的文档
→ 计算 due = (last_opened_at or registered_at) + expiry_days
→ 到期则写入 archived_at、archive_reason='expired'
```

因此不需要 cron 也会生效；下一次打开目录页时过期文档就消失了。

需要主动清理时：

```bash
lf lifecycle sweep
```

## 3a. 源文件失联自动暂存

另一条独立的清理线：源文件读不到的文档移入暂存箱。由 cron 驱动，不依赖请求流量：

```bash
lf lifecycle sweep-missing              # 正式执行
lf lifecycle sweep-missing --dry-run    # 只出报告，不写库
lf lifecycle sweep-missing --grace-hours 48
```

判定与阅读器一致（`open_checked`）：路径不存在、变成符号链接、realpath 变了、不是普通文件/目录、或没有读权限，都算失联。

流程：

```text
首次发现失联 → 写 documents.source_missing_since，不动文档
持续失联满 24 小时（MISSING_GRACE_HOURS）→ archived_at + archive_reason='source-missing' + lifecycle_state='staged'
宽限期内源文件恢复 → 清空 source_missing_since，文档保持 active
已暂存后源文件恢复 → 不自动恢复，手动 lf lifecycle restore
```

同一次运行还会顺手清理：

- `public_aliases` 里指向「已暂存且源文件已失联」文档的别名（只报告、不删除：指向仍可读但已暂存文档的别名、解析不到别名记录的前缀条目）；
- 源文件失联文档的 `previews` 行和缩略图文件（`lf previews rebuild` 可重建）；
- root 已不存在的站点：写 `sites.missing_since`，门户不再列出，root 回来即清空；站点记录不删除。

评论、别名、标签一律保留。定时任务：`deploy/sweep-missing.sh`，日志在 `~/.local/state/livefile-sweep/cron.log`。

## 3b. 丢失文件目录

源文件失联后，除了进入暂存箱，还会进入独立的丢失文件目录：

```bash
lf lost                     # 表格：state / days / name / path / alias
lf lost --json              # agent 用：完整 JSON，含 search_root / search_name
lf lost --paths             # 只输出原始绝对路径
lf lost --refresh           # 先跑一次 sweep-missing 再列
```

HTTP 入口（管理员）：

```text
GET /lost                    # 丢失文件页面，可搜索、复制原始路径
GET /api/lost                # JSON
GET /api/lost?refresh=1      # 先扫描再返回
```

每条记录至少包含：

```text
document_id, name, path, search_root, search_name,
alias, title, project, category, state, source_status,
can_restore, missing_since, days_missing
```

`state=missing` 表示还没过 24 小时宽限期；`state=staged` 表示已进入暂存箱。
源文件回来后，`can_restore=true`，页面上的“恢复”按钮会把它放回文档中心。
页面加载时会执行一次 `sweep_missing`，所以新失联的文件不需要等下一次 cron。
agent 只需要拿 `search_root` 和 `search_name` 去源路径搜索，不必猜文件名。

## 4. 暂存箱

入口：

- 文档中心右上角「暂存箱 N」按钮；
- 或直接访问：

```text
http://LIVEFILE_HOST/staging
```

页面行为：

- 按原来的 `project → category` 分组；
- 支持搜索、项目筛选、按暂存时间/名称排序；
- 卡片保留预览图、摘要、全部标签；
- 显示“暂存于”“最后打开”；
- 每张卡片下方有「恢复到文档中心」按钮，右键也有恢复项；
- 顶部有「全部恢复（N）」，确认后一次性恢复当前暂存箱。

恢复到文档中心后：

```text
archived_at = NULL
archive_reason = NULL
last_opened_at = 当前时间
```

标签、别名、评论、预览都不变。

## 5. 每个文件单独设置天数

```bash
# 查看状态：active / staged / 7 天内到期数量
lf lifecycle status

# 把某个文档的倒计时改成 30 天
lf lifecycle days <document_id> 30

# 手动移入暂存箱
lf lifecycle archive <document_id>

# 手动恢复
lf lifecycle restore <document_id>
```

`document_id` 可以从以下位置拿到：

```text
/view/<document_id>/<name>
/render/<document_id>/<name>
lf lifecycle status
```

天数范围：`1 .. 3650`。

## 6. 目录上的倒计时

文档中心卡片右上角显示：

```text
剩余 20 天
剩余 3 天     # 3 天及以内变成警示色
今天到期
```

鼠标悬停可看到最后打开时间和该文档的期限。

## 7. 数据与迁移

`documents` 表新增字段：

```text
registered_at     TEXT     首次登记时间
last_opened_at    TEXT     最后一次打开时间
expiry_days       INTEGER  默认 20
archived_at       TEXT     非空表示在暂存箱
archive_reason    TEXT     expired | manual
```

旧数据库在首次连接时自动加列，并把现有文档的 `registered_at` 设为迁移时间。
`expiry_days` 的列默认值是 20；发布（`lf publish --type`）和移动（`lf move`）
会按类型写入默认值（`requirement=0`、`document=20`、`file=20`），已登记文档保留库中已有的天数。
`document` 默认值从 60 天改为 20 天后，旧库中以 60 天登记的记录需要一次性回填为 20 天；
schema 迁移本身不会改写已有行的 `expiry_days`。

## 8. 注意

- 暂存只改 `documents.archived_at`，**不会删除**文件，也不会改 `aliases`、`document_tags`、`comments`、`previews`。
- 暂存不影响 tag / 项目 / 分类排序：tag 分数仍然包含暂存文档，目录只是少显示一张卡片。
- 同一个文档有多个别名时，按最短别名展示；归档状态是文档级的，所有别名一起进出暂存箱。
- 站点（`/sites/...`）是目录映射，不参与倒计时。
- 没有别名的文档也会计时，但本来就不在目录中显示。
- 打开暂存箱里的文档不会自动恢复；需要点「恢复」或执行 `lf lifecycle restore`。
