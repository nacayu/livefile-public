# Mermaid 绘图规范（Livefile 阅读器）

适用于所有会发布到 Livefile 的 Markdown。写图、改图、发布前都按本页执行；检查命令是 `lf mermaid-check`，通过检查等于读者看到的结果。

## 1. 阅读器怎么处理图

规则的依据来自阅读器的实际行为：

- 每个 ` ```mermaid ` 围栏由服务端 mermaid-cli（12.2.0）渲染成缓存 SVG，清洗后内嵌到正文。**渲染失败就回退成源码**，读者看到一段文字而不是图。
- 内联显示使用 viewBox 原始尺寸，不再按 1.5 倍放大。桌面超宽图等比缩小，窄屏保持可读尺寸并在图容器内横向滚动。
- 图中文字可以选择、搜索和评论。旧图片时代的评论锚点继续按不含图文字的投影定位，新锚点使用 `version: 2`。
- 默认节点、文字和箭头颜色跟随浅色、深色、护眼绿和纸张色主题；`classDef` 自定义配色保留，按浅底设计。
- 默认配置下的布局常数（实测）：节点最小宽 152px；列间距 40px，4 列链路正好 744；边上一旦有标签，标签自己占一列，每个短标签再加约 68px；节点单行高 45px，每多一行加 21px；一行最多 8 个汉字，第 9 个换行；每个侧边节点各占一行。
- `%%{init}%%` 里的 `rankSpacing`、`nodeSpacing` 实测不改变布局，不要靠它们压缩尺寸。

## 2. 支持的图类型

阅读器对**所有 mermaid-cli 12.2.0 能渲染的类型**一视同仁：围栏里写什么就渲染什么。门禁只对 flowchart 施加额外规则（方向、标签预算、列行网格），其他类型只查"能渲染"和"页面尺寸"。

| 类型 | 声明 | 门禁规则 | 适合表达 |
|---|---|---|---|
| 流程图 | `flowchart LR` | 必须 LR；≤4 列 ×3 行（可放宽）；标签预算 | 主流程、判定分支、阶段链路 |
| 时序图 | `sequenceDiagram` | 仅尺寸预算 | 跨组件调用顺序、请求/响应、失败分支 |
| 状态图 | `stateDiagram-v2` | 仅尺寸预算；用 `direction LR` 保持横向 | 生命周期、状态迁移 |
| 类图 | `classDiagram` | 仅尺寸预算 | 数据结构、接口与实现关系 |
| ER 图 | `erDiagram` | 仅尺寸预算 | 表/字段/关系 |
| 甘特图 | `gantt` | 仅尺寸预算 | 排期、批次依赖时间线 |
| 饼图 | `pie` | 仅尺寸预算 | 构成占比 |
| 象限图 | `quadrantChart` | 仅尺寸预算 | 二维分布（如 confidence × variability） |
| 旅程图 | `journey` | 仅尺寸预算 | 用户旅程与情绪 |
| 需求图 | `requirementDiagram` | 仅尺寸预算 | 需求与满足关系 |
| Git 图 | `gitGraph` | 仅尺寸预算 | 分支/合入策略 |
| C4 | `C4Context` / `C4Container` / `C4Component` / `C4Dynamic` / `C4Deployment` | 仅尺寸预算 | 架构分层视图 |
| 思维导图 | `mindmap` | 仅尺寸预算 | 知识结构、主题分解 |
| 时间线 | `timeline` | 仅尺寸预算 | 里程碑演进 |
| ZenUML | `zenuml` | 仅尺寸预算 | 代码风格时序 |
| Sankey / XY / Block / Packet / Kanban / Architecture | `sankey-beta` / `xychart-beta` / `block-beta` / `packet-beta` / `kanban` / `architecture-beta` | 仅尺寸预算 | 流量、曲线、块布局、看板、架构 |

未识别的类型不会报错，只会给 `UNKNOWN_KIND` 提示；渲染器仍会尝试，失败则回退源码。

每种类型的最小可渲染示例、适用场景、常见坑和实测尺寸见第 3 节。

## 3. 类型速查与最小示例

本章所有示例都在本机 mermaid-cli 12.2.0 与阅读器同款配置下逐个渲染验证过。每节写四件事：最小示例、适用场景、常见坑、规则归属。

共同前提：

- 默认配色跟随阅读器主题（浅色、深色、护眼绿、纸张色），`classDef` 自定义色会保留，按浅底设计。
- 渲染失败会回退源码，所以"能渲染"排第一；语法拿不准时先跑 `lf mermaid-check`。
- 图中文字可以选中、搜索、锚定评论；需要精确数值对比时仍用表格，不要靠读图。
- 门禁按 viewBox × 1.5 估算页面尺寸，默认预算 1218 × 450px，所有类型都受这条约束；只有 flowchart 额外受方向与列行网格约束。阅读器内联显示使用 viewBox 原始尺寸，SVG 的 `max-width` 就是 viewBox 宽，1.5 倍是门禁留出的保守余量。
- 下文标"超"的示例在默认预算下会被门禁判 FAIL。发布时按表格里的建议放宽预算，或把图拆小，不要直接整段复制大图。

### 3.1 flowchart

```mermaid
flowchart LR
  A["提交"] --> B{"门禁通过?"}
  B --> C["发布"]
  B --> D["回退源码"]
```

- 适用场景：主流程、判定分支、阶段链路。这是最常用也最受约束的类型。
- 常见坑：只能用 `flowchart LR`；节点文字含 `/ ( ) : ,` 时必须整体加双引号；一条链路最多 1 个边标签且不超过 4 个汉字；`A -> B`、`A <-- B` 不是箭头，整张图会回退源码。
- 规则归属：唯一同时受方向（R2）和列行网格（W1–W5）约束的类型。

### 3.2 sequenceDiagram

```mermaid
sequenceDiagram
  participant U as 提交者
  participant G as 门禁
  U->>G: 提交
  G-->>U: 放行
```

- 适用场景：跨组件调用顺序、请求/响应、失败分支。
- 常见坑：参与者先写 `participant 别名 as 显示名`，显示名含空格时必须用 `as`；请求用 `->>`，响应用 `-->>`，消息文本写在冒号后；参与者 6 个、消息 12 条时就会超过 450px（第 9 节有实测反例）；`Note over`、`activate` 也会加高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.3 stateDiagram-v2

```mermaid
stateDiagram-v2
  direction LR
  [*] --> Draft
  Draft --> Approved
  Approved --> [*]
```

- 适用场景：生命周期、状态迁移。
- 常见坑：写 `stateDiagram-v2`，不要写旧版 `stateDiagram`；默认是纵向，横向必须加 `direction LR`；`[*]` 表示起点和终点；状态名含空格时用 `state "等待评审" as Draft`；复合状态 `state X { ... }` 会显著加高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.4 classDiagram

```mermaid
classDiagram
  class Registry {
    +build(cfg)
    +get(name)
  }
```

- 适用场景：数据结构、接口与实现关系。
- 常见坑：成员可见性用 `+` `-` `#` `~`；方法要带括号；泛型用 `~T~`；关系箭头 `-->` 关联、`<|--` 继承、`*--` 组合、`o--` 聚合；类名不要用 Mermaid 关键字。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.5 erDiagram

```mermaid
erDiagram
  DOCUMENT ||--o{ COMMENT : has
  DOCUMENT {
    string id
  }
```

- 适用场景：表、字段与关系。
- 常见坑：基数写法固定，如 `||--o{`、`||--||`、`}o--o{`；关系标签写在冒号后，但不要用 `one` 这类保留词，实测 `A ||--|| B : one` 会解析失败，用 `has`、`owns` 这类普通词；属性块写成 `{ type name }`；类型名和属性名不要带空格；中文实体名可以渲染，但表名建议用英文。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.6 gantt

```mermaid
gantt
  dateFormat YYYY-MM-DD
  title 发布节奏
  section 一期
  起草 :a1, 2026-01-01, 3d
  评审 :a2, after a1, 2d
```

- 适用场景：排期、批次依赖时间线。
- 常见坑：显式写 `dateFormat`，避免日期按默认格式解析；缺少它时图仍能渲染，但日期含义可能不符预期。任务格式是 `任务名 :id, 开始, 持续`，依赖用 `after id`；字段本身用冒号分隔，任务名里尽量别带冒号，避免和字段分隔混淆。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.7 pie

```mermaid
pie title 缺口分布
  "P0" : 4
  "P1" : 7
```

- 适用场景：构成占比。
- 常见坑：标题写在 `pie title 标题` 同一行；数据行必须是 `"标签" : 数值`，冒号两侧要有空格。标签不加双引号仍能渲染，但宽度会急剧膨胀，实测 `P0 : 4` 这种写法得到 2412×724 viewBox，必须加引号。扇区多时标签会挤在一起。饼图天然按正方形绘制，高度通常超过 450px。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.8 quadrantChart

```mermaid
quadrantChart
  title 优先级
  x-axis 低影响 --> 高影响
  y-axis 低成本 --> 高成本
  quadrant-1 立即做
  quadrant-2 计划做
  quadrant-3 暂缓
  quadrant-4 避免
  A: [0.8, 0.3]
  B: [0.3, 0.7]
```

- 适用场景：二维分布，例如影响 × 成本、confidence × variability。
- 常见坑：四象限名固定为 `quadrant-1` 到 `quadrant-4`；轴范围写成 `x-axis 低 --> 高`；点写成 `名称: [x, y]`，坐标取 0 到 1；点多时标签重叠，改用表格。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.9 journey

```mermaid
journey
  title 提交一次文档
  section 起草
    写 Markdown: 5: 作者
    自检: 4: 作者
  section 发布
    跑门禁: 3: 作者
    阅读: 5: 读者
```

- 适用场景：用户旅程与情绪变化。
- 常见坑：任务行必须是 `任务名: 分数: 角色`，分数取 0 到 5；每个任务横向加宽，`section` 增加高度。journey 的布局高度偏高，两个 section 就会超过 450px。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.10 requirementDiagram

```mermaid
requirementDiagram
  requirement renderable {
    id: 1
    text: "图必须渲染"
    risk: high
    verifymethod: test
  }
  element reader {
    type: simulation
  }
  reader - satisfies -> renderable
```

- 适用场景：需求与满足关系。
- 常见坑：12.2.0 的词法只接受 ASCII 标识符，requirement 和 element 的名字用英文；中文放进 `text: "..."` 双引号里；关系写成 `元素 - satisfies -> 需求`；`verifymethod` 用 `test`、`analysis`、`inspection`、`demonstration`。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.11 gitGraph

```mermaid
gitGraph
  commit id: "init"
  branch feature
  checkout feature
  commit id: "feat"
  checkout main
  merge feature
```

- 适用场景：分支与合入策略。
- 常见坑：提交写 `commit id: "..."`；分支操作是 `branch`、`checkout`、`merge`；挑选用 `cherry-pick id: "..."`；提交和分支越多，图越高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.12 C4Context

```mermaid
C4Context
  title 阅读器上下文
  Person(user, "读者")
  System(reader, "Livefile 阅读器", "渲染与评论")
  Rel(user, reader, "阅读")
```

- 适用场景：系统上下文，谁在使用系统。
- 常见坑：C4 宏大小写固定，`Person`、`System`、`Rel` 不能写错；元素 id 用英文，中文放进引号；C4 默认画布比普通图大，最小上下文也会超过默认预算。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.13 C4Container

```mermaid
C4Container
  title 容器视图
  Person(user, "读者")
  System_Boundary(sys, "Livefile") {
    Container(web, "Web 服务", "Python", "渲染与评论")
    ContainerDb(db, "SQLite", "SQLite", "文档与评论")
  }
  Rel(user, web, "访问")
  Rel(web, db, "读写")
```

- 适用场景：容器级架构，服务与数据库的边界。
- 常见坑：边界写法是 `System_Boundary(id, "名称") { ... }`，括号必须配对；容器用 `Container` 或 `ContainerDb`；边界会额外占宽高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.14 C4Component

```mermaid
C4Component
  title 组件视图
  Container_Boundary(web, "Web 服务") {
    Component(router, "路由", "Python", "分发请求")
    Component(render, "渲染器", "Python", "渲染 Markdown")
  }
  Rel(router, render, "调用")
```

- 适用场景：容器内部的组件划分。
- 常见坑：边界写法是 `Container_Boundary(id, "名称") { ... }`；组件必须写在边界内；`Rel` 可以跨边界；组件越多，高度增长越快。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.15 C4Dynamic

```mermaid
C4Dynamic
  title 动态视图
  Person(user, "读者")
  System(reader, "Livefile")
  RelIndex(1, user, reader, "打开文档")
```

- 适用场景：一次调用链的动态顺序。
- 常见坑：有序调用用 `RelIndex(序号, 源, 目标, "说明")`；不写序号时用 `Rel` 也能渲染，但先后顺序不明显；元素 id 用英文。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.16 C4Deployment

```mermaid
C4Deployment
  title 部署视图
  Deployment_Node(server, "服务器", "Linux") {
    Container(web, "Web 服务", "Python", "渲染与评论")
  }
  Person(user, "读者")
  Rel(user, web, "访问")
```

- 适用场景：部署节点与运行实例。
- 常见坑：部署节点写法是 `Deployment_Node(id, "名称", "技术") { ... }`；节点可以嵌套，嵌套越深图越高；元素 id 用英文。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.17 mindmap

```mermaid
mindmap
  root((阅读器))
    渲染
      Mermaid
    评论
    发布
```

- 适用场景：知识结构、主题分解。
- 常见坑：层级完全靠空格缩进，逐层增加两个空格；不要混用 tab 和空格，否则层级会错；根节点写成 `root((文字))`；节点文字含括号或冒号时要小心解析。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.18 timeline

```mermaid
timeline
  title 阅读器演进
  2025 : 评论层
  2026 : Mermaid 全类型
```

- 适用场景：里程碑与版本演进。
- 常见坑：每行是 `时间 : 事件`，冒号两侧要有空格；一个时期多个事件继续用冒号分隔；`section` 可以分组；时期越多图越宽，高度本身也偏高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.19 zenuml

```mermaid
zenuml
  title 发布流程
  读者 -> 阅读器: 打开文档
  阅读器 -> 缓存: 读取 SVG
  缓存 --> 读者: 内联图
```

- 适用场景：代码风格的时序表达。
- 常见坑：ZenUML 不预声明 `participant`，直接写 `A -> B: 消息`，返回用 `B --> A: 响应`；它也支持 `activate`、`deactivate` 和 `Note over`，但整体语法与 sequenceDiagram 不完全兼容，复杂控制流要按 ZenUML 的写法来；样式由 ZenUML 插件决定，和 sequenceDiagram 不完全一致。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.20 sankey-beta

```mermaid
sankey-beta
Request,Render,80
Request,Fallback,20
```

- 适用场景：流量、去向与占比分解。
- 常见坑：每行是 `源,目标,数值` 的 CSV，不能有空行；12.2.0 实测中文节点名加不加引号都渲染失败，节点名用拉丁字符；数值用正数，负数虽能渲染但含义反常。多级流向（同一个节点既接收又输出）会生成带科学计数法的 viewBox，当前 `lf mermaid-check` 会把这种写法误判成无 viewBox；本页保持两节点分支的最小写法，复杂 sankey 发布前要人工确认。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.21 xychart-beta

```mermaid
xychart-beta
  title "图数量"
  x-axis ["一月", "二月", "三月"]
  y-axis "数量" 0 --> 30
  bar [12, 20, 25]
  line [12, 20, 25]
```

- 适用场景：柱状与折线趋势。
- 常见坑：beta 语法；`x-axis` 里的中文类别必须加双引号，实测不加引号会词法失败；`y-axis "标题" 0 --> 30`；`bar` 和 `line` 的数据长度要和 x 轴一致，长度不一致仍能渲染，但缺失类别没有数据，图会误导。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.22 block-beta

```mermaid
block-beta
  columns 2
  A["输入"] B["渲染"]
  A --> B
```

- 适用场景：块布局与简单关系。
- 常见坑：beta 语法；`columns N` 定列；块写成 `id["文字"]`；箭头 `-->` 在 12.2.0 可用；块 id 不能重复；超过 `columns` 的块会换到下一行，行数增加会加高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.23 packet-beta

```mermaid
packet-beta
  0-15: "源端口"
  16-31: "目的端口"
```

- 适用场景：协议字段与位布局。
- 常见坑：beta 语法；每行是 `起始-结束: "字段名"`；位区间要连续且不重叠；中文可用；画布宽度固定在约 1026 viewBox，两个字段就会到 1539px 页面宽度，单字段也一样宽，减少字段不能降宽。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.24 kanban

```mermaid
kanban
  todo[待办]
    task1[写图]
  done[完成]
    task2[发布]
```

- 适用场景：看板、任务状态流转。
- 常见坑：beta 语法；列写成 `id[列名]`，任务缩进一层写成 `任务id[任务名]`；列和任务都要 id；任务多会同时加宽加高。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.25 architecture-beta

```mermaid
architecture-beta
  group api(cloud)[API]
  service db(database)[Database] in api
  service server(server)[Server] in api
  db:L -- R:server
```

- 适用场景：服务与基础设施架构。
- 常见坑：beta 语法；分组写成 `group id(图标)[名称]`，服务写成 `service id(图标)[名称] in 分组`；图标名用内置集合里的名字，例如 `cloud`、`database`、`server`，写错不会导致渲染失败，但图标可能不是预期，要用已知图标名核对；连线必须写端口，如 `a:L -- R:b`；id 不能重复。
- 规则归属：仅尺寸预算，不受 flowchart 的方向与网格规则约束。

### 3.26 实测尺寸与预算

下表是上面每个示例的实测结果。表中的页面尺寸是门禁按 viewBox × 1.5 折算的保守估算，默认预算是 1218 × 450px；阅读器实际内联显示使用 viewBox 原始尺寸。

| 类型 | 渲染 | viewBox | 页面尺寸 | 超默认预算 | 建议 |
|---|---|---|---|---|---|
| flowchart | 成功 | 571×187 | 856×280 | 否 | 无 |
| sequenceDiagram | 成功 | 450×305 | 675×458 | 超高 8px | `--max-height 500`，或删掉响应消息（单消息实测 675×392） |
| stateDiagram-v2 | 成功 | 436×53 | 654×80 | 否 | 无 |
| classDiagram | 成功 | 148×157 | 222×236 | 否 | 无 |
| erDiagram | 成功 | 138×278 | 207×417 | 否 | 无 |
| gantt | 成功 | 784×148 | 1176×222 | 否 | 无 |
| pie | 成功 | 533×450 | 800×675 | 超高 | `--max-height 700`；精确占比用表格 |
| quadrantChart | 成功 | 500×500 | 750×750 | 超高 | `--max-height 800`；点多时改表格 |
| journey | 成功 | 1100×540 | 1650×810 | 超宽、超高 | `--max-width 1700 --max-height 850`；拆 section 只能降宽，单 section 实测 750×810，仍超高 |
| requirementDiagram | 成功 | 158×386 | 237×579 | 超高 | `--max-height 600`；只保留一条需求 |
| gitGraph | 成功 | 269×153 | 404×230 | 否 | 无 |
| C4Context | 成功 | 832×506 | 1248×759 | 超宽、超高 | `--max-width 1300 --max-height 800` |
| C4Container | 成功 | 932×891 | 1398×1336 | 超宽、超高 | `--max-width 1400 --max-height 1350` |
| C4Component | 成功 | 932×552 | 1398×828 | 超宽、超高 | `--max-width 1400 --max-height 850` |
| C4Dynamic | 成功 | 832×506 | 1248×759 | 超宽、超高 | `--max-width 1300 --max-height 800` |
| C4Deployment | 成功 | 616×864 | 924×1296 | 超高 | `--max-height 1300` |
| mindmap | 成功 | 340×287 | 510×430 | 否 | 无 |
| timeline | 成功 | 895×473 | 1342×710 | 超宽、超高 | `--max-width 1400 --max-height 750`；减少时期 |
| zenuml | 成功 | 322×243 | 483×364 | 否 | 无 |
| sankey-beta | 成功 | 600×400 | 900×600 | 超高 | `--max-height 600`；多级写法会触发门禁误报，见下方说明 |
| xychart-beta | 成功 | 700×500 | 1050×750 | 超高 | `--max-height 750` |
| block-beta | 成功 | 146×50 | 219×75 | 否 | 无 |
| packet-beta | 成功 | 1026×62 | 1539×93 | 超宽 | `--max-width 1600`；单字段也是 1026 viewBox，简化字段无效 |
| kanban | 成功 | 425×99 | 638×148 | 否 | 无 |
| architecture-beta | 成功 | 446×262 | 669×393 | 否 | 无 |

多级 sankey 的说明：当同一个节点既接收又输出时，12.2.0 生成的 SVG viewBox 里会带 `3.7e-14` 这类科学计数法。当前 `lf mermaid-check` 的 viewBox 正则不能解析这种写法，会输出 `RENDER_FAILED: rendered SVG has no viewBox`。SVG 本身已经生成，阅读器也能内联显示；这是门禁解析的限制，不是图的语法错误。本页示例保持两节点分支写法，能正常通过渲染；发布多级 sankey 前要人工确认渲染结果，或者暂时改用表格或 flowchart 表达流量。

## 4. 硬规则（不满足就不能发布）

| # | 规则 | 检查码 |
|---|---|---|
| R1 | 必须被 Livefile 的渲染器渲染通过 | `RENDER_FAILED` |
| R2 | **flowchart** 一律 `flowchart LR`；纵向 flowchart（`TD`/`TB`）加 `--allow-vertical` 才降为告警 | `ORIENTATION` |
| R3 | 页面尺寸不超过 1218 × 450 px（所有类型通用） | `TOO_WIDE`、`TOO_TALL` |

R3 的预算对时序图、饼图、C4 这类天然偏大的类型常常偏紧。确有需要时用 `--max-height` / `--max-width` 放宽，或用环境变量 `LIVEFILE_MERMAID_MAX_COLUMNS` / `LIVEFILE_MERMAID_MAX_ROWS` 放宽 flowchart 的列行上限；放宽后图会被等比缩小，字号变小，**优先拆图而不是无限放宽**。

## 5. flowchart 写法规则（超出会告警，并直接导致 R3 失败）

| # | 规则 | 原因 |
|---|---|---|
| W1 | 每张图不超过 4 列、3 行 | 第 5 列、第 4 行两行高的节点必然超预算 |
| W2 | 分支条件写进节点标签（`"进入：Overall"`、`"不进入：直接做"`），边标签能不用就不用；一条链路上至多 1 个，不超过 4 个汉字 | 每个边标签自己占一列，约 68–200px |
| W3 | 节点标签不超过 2 行，每行不超过 8 个汉字（拉丁字符算半个）；超过 16 字符的标识符用短显示名 | 节点宽度固定，超长只换行变高；带连字符的长标识会在连字符处断成两行 |
| W4 | 节点标签整体加双引号：`A["文字"]` | 含 `/ ( ) : ,` 的标签不加引号会解析失败 |
| W5 | 只用存在的箭头：`-->`、`---`、`-.->`、`==>`、`-->|标签|` | `A <-- B`、`A <--|x| B`、`A -> B` 都不存在，整张图回退源码 |

## 6. 配色

默认主题是白底黑框。**语义配色用 `classDef`**，不依赖全局主题：

```mermaid
flowchart LR
  A["改代码"]:::entry --> B{"门禁通过?"}:::gate
  B --> C["放行"]:::pass
  B --> D["阻断"]:::block
  classDef entry fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
  classDef gate fill:#FFF3E0,stroke:#EF6C00,color:#E65100
  classDef pass fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
  classDef block fill:#FFEBEE,stroke:#C62828,color:#B71C1C
```

推荐语义色板（浅底，已验证可读）：

| 语义 | fill | stroke | color |
|---|---|---|---|
| 入口 / 触发 | `#E3F2FD` | `#1565C0` | `#0D47A1` |
| 门禁 / 判定 | `#FFF3E0` | `#EF6C00` | `#E65100` |
| 通过 / 产物 | `#E8F5E9` | `#2E7D32` | `#1B5E20` |
| 阻断 / 失败 | `#FFEBEE` | `#C62828` | `#B71C1C` |
| 外部系统 | `#ECEFF1` | `#546E7A` | `#263238` |
| 人工动作 | `#F3E5F5` | `#6A1B9A` | `#4A148C` |

规则：

- **颜色不替代文字**。色盲可读性要求每个语义同时有文字标签；不要只靠红绿区分通过与阻断。
- **颜色不改变尺寸预算**：`classDef` 行不产生节点，不影响列行网格。
- 一张图最多 4–5 个语义色；超过就说明分类太细，改用表格。
- 需要全局换主题时改 `~/.config/livefile/env` 的 `LIVEFILE_MMDC_CONFIG` 指向的 `config.json`（`theme` / `themeVariables`），不要在单张图里塞 `%%{init}%%` 主题块，那会让同一篇文档里的图风格不一致。
- 时序图、状态图、类图也可以用 `classDef`（语法相同），但先确认该类型支持 `classDef`；不支持时改用类型自带的高亮语法。
- 默认节点、文字和箭头颜色跟随阅读器主题（浅色、深色、护眼绿、纸张色）；`classDef` 自定义色会保留，按浅底设计。渲染失败时回退源码。
- 图中文字可以选中、搜索和评论，但需要精确数值对比时仍用表格，不要靠读图。

## 7. 长流程怎么拆

- 主路径画一张（不超过 4 个节点），回路和分支另画一张；不要把"主路径 + 所有回路"塞进一张图。
- 分支条件写进目标节点：`Q --> O["进入：Overall"]`、`Q --> X["不进入：直接做"]`。边标签能不用就不用，一条链路上至多 1 个。
- 判断节点（菱形）的每条出边各占一行；出边多于 2 条时改用表格。
- 命令、路径、完整名称等细节不进图，放在图下方的列表里。
- 状态机超过 4 个状态时拆成"正常路径"和"异常路径"两张，或改用 `stateDiagram-v2` + `direction LR`。
- 交互顺序超过 4 个参与者时改用时序图（参与者 ≤ 6），或拆成两段。
- 完整的 Skill 名超过 16 个字符时，图里用短名（`guidance`、`workflow`），全名写在图下正文。
- C4、journey、timeline、xychart 超预算时，先减元素、减时期或拆成多张，再考虑放宽预算。

## 8. 发布前检查（必做）

```bash
# 单个文件
lf mermaid-check /abs/path/to/doc.md
# 整个目录（递归所有 .md / .markdown）
lf mermaid-check /abs/path/to/docs
```

- 每张图一行：结论（OK / warn / FAIL）、位置、类型与方向、`viewBox -> 页面尺寸`、列数×行数、问题码。
- 退出码 0 表示可以发布；1 表示有 FAIL，先改图再发布。`warn` 不阻断，但同样会把图撑大，尽量清零。
- 首次渲染每张图约 2–4 秒，之后走缓存。渲染器未安装时命令直接报错，此时 Livefile 对所有图都会回退源码。
- 改图之后重跑。检查用的是和阅读器相同的渲染器与缓存。
- 可选参数：`--max-width`、`--max-height` 调整页面预算（px）；`--max-columns`、`--max-rows` 调整 flowchart 网格上限；`--allow-vertical` 把纵向 flowchart 降为告警；`--no-render` 只做静态检查。

## 9. 反例与改法

渲染失败。下面的写法里 `<--|…|` 不是箭头，整张图回退源码：

```text
flowchart LR
  STAGE["现行 Stage 页"] <--|"当前执行入口"| SOP["SOP Base"]
```

改成存在的箭头，并把方向理顺（边标签不超过 4 个汉字）：

```mermaid
flowchart LR
  SOP["SOP Base"] -->|迁移前| STAGE["现行 Stage 页"]
```

过高：一张 `flowchart TD` 的 15 节点生命周期图在页面上高 3836px。改成两张 LR 小图，"进入与前半程"和"交付与回路"各一张，判断结果写进节点标签。

过宽：6 列链路加 3 个长边标签，宽 2248px。去掉边标签（信息进节点），拆到 4 列以内。

时序图过高：参与者 6 个、消息 12 条的时序图超过 450px。拆成两段（正常路径 / 失败路径），或用 `--max-height` 放宽并接受字号变小。

## 10. 什么时候不用 mermaid

- 需要精确数值对比 → 表格，不要图。
- 超过 6 个参与者的交互 → 表格或分章节文字。
- 真实截图、界面、架构全景 → 用图片资产（`lf publish --asset`），不要用 mermaid 硬画。
- 图中文字可以选择、搜索和锚定评论；旧图片时代的评论仍按原正文位置定位。需要精确数值对比时仍优先用表格。
