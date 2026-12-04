# 工具仓架构契约

这份文件管的是 **tools/ 自己怎么长**，不是某个项目的内容。它定义分层、依赖方向、每个文件的完成标准，
以及重构期间必须持续绿的验收门。任何结构性改动先改这里，再改代码。

## 目标结构

```text
tools/
  mcmodel/        CLI、命令表、脚本路径解析（薄）
  engine/         纯库：不认识某个项目，不 import deploy
    kernel.py       Workspace / Command / Report / errors
    project.py     唯一允许读工程数据的模块（mod_id、assets、artwork、java_source、插件装载）
    mesh/          模型→四边形：constants/files/atlas/geometry/states/shapes/quirks/api
    icons/         图标：fit（投影拟合）、render、water、selector、proxy
    collision/     碰撞：solve、compress、audit、diff
    studio/        工作室：server、routes、payload、cells、views、store
    gates/         引擎门（原 deploy/test_*.py）
  studio/          页面资产：*.html + *.js + *.css（服务器只做路由与 JSON）
  deploy/          薄命令入口：解析参数 → 调 engine → 打印，单文件 ≤ 80 行
  mcpfabric/       预览客户端（Node，独立包，不在此契约内）
  mcpmod/          模组侧 MCP（独立包）
```

## 依赖规则（机器可查）

1. `engine/` 只能 import：标准库、`engine.*`、`engine.project`。**不得** import `deploy`、`collision`、`mcmodel`。
2. `engine/project.py` 是唯一的工程数据入口：mod_id、资源根、artwork 根、Java 源定位、插件与命令表装载。
   其他引擎模块不得出现工程路径字符串（`src/main/resources`、`artwork/`），一律经它取。
3. `deploy/` 只能 import：标准库、`engine.*`。脚本之间不得互相 import（共享 CLI 工具放 `engine/kernel.py`）。
4. `mcmodel/` 只 import 标准库 + `engine.kernel`/`engine.project`；命令表是数据，不承载逻辑。
5. 依赖图无环；`engine/` 内不得出现 `sys.path.insert`。

## 每个文件的完成标准（Definition of Done）

- 可执行入口只暴露 `run(argv) -> int`；**import 时零副作用**（不读工程文件、不启动服务、不建缓存）。
- 纯计算与 I/O 分离：几何、uv、图集、拟合、碰撞判定是“输入数据 → 输出数据”的纯函数，读盘/开图/HTTP 在适配层。
- 状态显式：`Workspace`/`StudioContext` 传参；模块级只允许常量，不得有可变全局缓存。
- 规模：普通模块 ≤ 400 行、函数 ≤ 60 行；页面与资产文件不受此限，但 JS 必须独立成 `.js`。
- 错误：领域错误抛 `engine.kernel.errors` 的类型，由 CLI 统一映射成消息与退出码；不得用裸 `assert` 表达用户输入错误。

## 重构纪律

- 一次一层，每层一个 PR；不建兼容层、不留双路径、不做转发壳。
- 不改行为：参数、输出、默认值、退出码在重构 PR 里保持不变（行为问题单独立项）。
- 外部消费者（项目侧 `scripts/pipeline`）若 import 名变化，同一批次开对应项目 PR，先合工具再合项目。

## 验收门（重构期间持续绿）

| 门 | 守什么 |
|---|---|
| `gate-registry` | 命令表与磁盘一致（脚本存在、命名、归属） |
| `gate-imports` | 所有 import 可解析（读 AST，不靠 grep） |
| `gate-portable` | 引擎命令 import 闭包内无工程词 |
| `gate-engine-purity` | 全仓文本无工程标识；工具仓根目录无杂物 |
| `gate-architecture` | 本文件的三条依赖规则、无环、engine 无 sys.path、无模块级可变全局（分阶段转硬门） |

## 当前欠账（P0 基线的残留，逐步归零）

- 自举：126 个模块里还有 39 个用 `sys.path.insert`（P0 41、P1 后 56、P3b 60、P4 39）；门脚本已全部脱离自举，剩下的是 deploy 里还没搬的库。
- `deploy/` 已经没有测试脚本：26 个 `test_*.py` 在 `engine/gates/`，门在 `deploy` 之前被查。
- 8 个文件 > 400 行（`engine/icons/item_icon_preview.py` 826、`deploy/normalize_item_icons.py` 634、`engine/collision/generate.py` 613、`deploy/collision_tuner.py` 574、`engine/icons/item_icon_proxy.py` 551、`deploy/icon_tuner.py` 526、`engine/studio/pieces.py` 516、`engine/collision/run.py` 429、`deploy/recolor.py` 412）；`block_mesh.py`（1390）已拆进 `engine/mesh/`，`collision_tuner.py` 从 1862 降到 574。
- 模块级可变缓存 3 处，都在测试夹具里；生产模块的 `_MESHES`/`_THUMBS`/`_PAYLOAD_CACHE` 已随视图层进入 `engine/studio`。
- 跨层 import 0、环 0：`block_index` 的 collect 在 `engine/studio/index.py`，缩略图在 `engine/icons/thumb.py`，`java_payload` 在 `engine/studio/java_payload.py`。

## 拆分器教训（P1–P4 反复踩到同一类）

- 照抄函数体不会照抄函数内的 import；拆完必须有真实入口调用（`engine/gates/test_engine_entry_smoke.py`）。
- 装饰器不在 `FunctionDef` 的代码范围内，会变成孤儿行叠到下一个函数上（曾让 payload 永久缓存）。
- `x: type = value` 是 `AnnAssign` 不是 `Assign`：按 `ast.Assign` 搬常量会静默丢缓存字典，只有运行时才报 NameError。
- 函数体里引用的模块级名字（`index_blocks`、`shipped_shapes`）与函数体一起搬走后不会自动带上 import 行；入口烟测要把每个包的新入口都点一次。
