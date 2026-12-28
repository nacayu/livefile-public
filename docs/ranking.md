# Livefile Tag 排序

> 状态：已实现（`ranking.py` + `/ranking`）
> 目标：目录里的项目、分类和文档按“实际使用热度”排序，而不是固定字母序；排序依据可核对、可手动调整。

## 1. 默认评分

```text
文档分数 =
    评论数 × comments
  + 打开次数 × opens
  + 最近活跃度 × recency
  + 手动 boost
```

默认权重：

```json
{
  "comments": 3.0,
  "opens": 1.0,
  "recency": 10.0,
  "recency_days": 30.0
}
```

- **评论数**：该文档未删除的评论数。
- **打开次数**：`/view` 的次数；`/render`、缩略图、目录浏览不计。
- **最近活跃度**：`max(最后打开, 最后评论, 登记时间)`，在 `recency_days` 内线性衰减到 0。
- **boost**：手动加的分，见第 4 节。

tag 分数 = 该 tag 下所有活跃文档的分数之和。项目分组、顶部 chips、分类、卡片都按这个分数排序。

## 2. 排序方式

目录和暂存箱都支持：

```text
/                    ?sort=score   默认，加权热度
/                    ?sort=time    最近活跃优先
/                    ?sort=name    名称优先（项目/分类/标题）
/staging             ?sort=time    暂存时间优先（默认）
/staging             ?sort=name
```

手动 boost / pin 在所有排序模式下都保持“pin 最前”。

## 3. Review 页面

```text
http://LIVEFILE_HOST/ranking
```

页面列出：

- 当前生效权重；
- 权重文件路径；
- 项目表：文档数、评论、打开、最近活跃、分数、boost、pin、key；
- 主题/类型表：同上，并标记该 tag 是否真的用于目录分类；
- 手动调整命令。

你可以先在这里核对顺序，再决定是否 boost 或 pin。

### 每个 tag 下的文档顺序

点击 review 页里的 tag 名称，进入：

```text
/ranking/tag/<key>?sort=score|time|name
```

例如：

```text
/ranking/tag/rvg
/ranking/tag/architecture
/ranking/tag/harness
```

页面列出该 tag 下所有活跃文档，使用**同一套评分公式**排序，并显示每个文档的评论、打开、最近活跃、分数和倒计时。项目 tag 会包含该项目下所有分类的文档；主题/类型 tag 会包含所有带该标签的文档。

目录卡片在每个分类内也按同一分数排序；`/ranking/tag/<key>` 是把该 tag 下所有文档拉平后的完整顺序，便于核对。

## 4. 手动调整

```bash
# 查看当前排序和各项分数
lf ranking show

# 打印/创建权重文件
lf ranking weights

# 给某个 tag 加 20 分
lf ranking boost lsm 20

# 固定到最前 / 取消固定
lf ranking pin lsm
lf ranking unpin lsm

# 清除某个 tag 的 boost 和 pin
lf ranking reset lsm
```

`key` 就是 review 页面最后一列的值，例如：

```text
rvg, lsm, cosmos3, external-llm, occ-noise, vlm-sft,
rl-qa-tree, research-wiki, docs-hub,
architecture, review, config, summary, weather, rvg-migration
```

生效范围：

| 类型 | 影响 |
|---|---|
| 项目 tag（如 `lsm`） | 项目分组顺序、顶部 project chips |
| 分类 tag（review 页标记为「分类」） | 同一项目内的分类顺序 |
| 其他主题/类型 tag | 只影响 review 页的 tag 排名，不改变目录分组 |

## 5. 权重文件

```text
~/.config/livefile/ranking.json
```

不存在时使用默认值。修改后刷新页面即可，无需重启服务。

示例：更重视最近活跃、降低评论权重：

```json
{
  "comments": 2.0,
  "opens": 1.0,
  "recency": 20.0,
  "recency_days": 14
}
```

## 6. 计算范围

- **Tag / 项目 / 分类分数统计全部文档，包含已暂存文档。**
- 文档中心只渲染活跃文档；暂存只改变“是否显示这张卡片”，不改变 tag 排名。
- 因此把某个文档移入暂存箱时，它所属的项目、分类和 topic 分数保持不变，顺序也不会突然下掉；只是少了一张卡片。
- 同一文档有多个别名时按文档去重，不会重复计分。
- 评论软删除后不计入。
- 排序只影响展示，不修改文档、标签、评论、归档状态或预览。

## 7. 当前顺序（2026-11-09）

```text
RVG           259.9
LSM           239.8
Cosmos3       146.9
外部大模型      109.9
Occ-Noise      89.9
VLM-SFT        54.0
DA/NDA QA-Tree RL 10.0
Research Wiki  10.0
文档中心        10.0
```

示例分数会随着打开、评论、暂存和 boost 自动变化；以 `/ranking` 页面为准。暂存不会让 tag 分数下降。
