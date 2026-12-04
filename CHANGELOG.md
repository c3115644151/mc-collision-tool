# 变更记录

按仓库版本记录；mod 工程侧的改动记在 mod 仓库。

## 未发布 — 工作室页面搬进 engine/studio/static

`collision_tuner.html` / `studio.js` / `icon_tuner.html` / `icon_tuner.js` 从 `deploy/` 移到
`engine/studio/static/`：服务器除路由与 JSON 外不再拥有别的资产，而 `deploy/` 只剩入口脚本。
`server.STATIC` / `icon_server._STATIC` 由 `__file__` 推出，page-integrity 门与入口烟测跟着改路径。
验证：`gate-page-integrity`（页面 200 行/脚本 1200 行下限 + 成对括号 + `node --check`）、
`gate-engine-entry-smoke` 全绿；两个 `_STATIC.read_text()` 实读 11 KB / 65 KB 页面与脚本。

## 未发布 — 自举收敛到 3 处，architecture-audit 转硬门

34 个 `deploy/*.py` 入口各自那 4 行 `sys.path.insert` guard（`import sys as _sys` + `_TOOLS_ROOT` + 条件插入）删掉，
统一成一行 `import _entry`；新增 `deploy/_entry.py` 作为**按路径运行**时唯一的垫片：

- `python tools/deploy/x.py` 只会把 `deploy/` 放进 sys.path，入口自己 import `engine.*` 必然失败——
  这就是那 34 份 guard 存在的原因；`python -m mcmodel run x` 用 PYTHONPATH 解决，不需要它。
- 自举行数 39 → 3：`_entry.py`（入口垫片）+ `engine/geometry_plugin.py`、`engine/icons/icon_layers.py`
  （在项目进程里加载工程插件，那时工具仓根还不在 `sys.path` 上）。`engine/project.py` 插空目录 `common/`、
  `engine/icons/mesh_icon.py` 插两个用不到的目录，都是死代码，删掉。
- `deploy/install_piece.py` 此前**按路径必崩**（import `mcmodel` 却没有 guard），现在也走 `_entry`；
  37 个入口在清空 PYTHONPATH、cwd=项目根的子进程里逐个 `import`，0 失败。
- `architecture_audit` 修正一处误判：任何 `x.insert(...)` 都被当成 sys.path 行（`engine/icons/preview.py`
  的 `entries.insert(0, reference)` 被计入）。现在只认 `sys.path.insert/append`。
- 同一文件新增 `BUDGET`（bootstrap 3 / oversized 0 / mutable-state 3 / cross-layer 0 / cycles 0），
  `--fail` 按预算判：**涨一行就失败**；命令表里 `architecture-audit` 由 observe 转 gate（`ci=True`,
  `default_args=("--fail",)`），名字与总数不变。

验证：`mcmodel gate architecture-audit gate-imports gate-engine-purity gate-portable gate-registry
gate-engine-entry-smoke` 全绿；`python tools\deploy\block_index.py --out build\tmp\index_probe.json`
（清空 PYTHONPATH、cwd=项目根）写出 220 blocks / 544 items。

## 未发布 — 分层 P3-run：run.py 拆出 metrics，求解器按模块调用

`engine/collision/run.py` 429 → 326 行，oversized (>400) 归零：

- 新增 `engine/collision/metrics.py`：`_solid_cube` / `_shared_grids` / `_limit_to_cell` / `measure_collision`
  原样搬入（正文与原 109–212 行逐字节相同），`run.py` 从 metrics 取 `measure_collision`。
- 求解器不再 chdir 到一条不存在的 `tools/collision/`：`solve.solve_command()` 出
  `python -m engine.collision.run`，`solve.solver_env()` 补 PYTHONPATH，批处理与工作室任务共用同一张
  `MODES` 表（此前两处各写一份 flag 列表，studio 侧还引用着不存在的目录）。
- 真实入口实测：`mcmodel run collision-solve-all --only <stem>` 0.4 s / 2 格 / 2 盒；
  工作室 `jobs.start_solve` 走 Popen 跑完 code 0 并写出 `build/collision/<stem>.json`。

**修复：分层搬迁后留在函数体里的 8 个未定义名**（compileall 与 import 门都绿，调用才炸）：

| 位置 | 症状 |
|---|---|
| `collision/boxes.py` | `compress_adaptive` 里 `VoxelGrid` / `compress_voxels` / `math` / `np` 全未导入 → 任何模型部署碰撞即 NameError |
| `collision/solve.py` | `COLLISION = TOOLS / "collision"` 指向已不存在的目录 |
| `studio/jobs.py` | `uuid` / `solvable_model` / `TOOLS` 未导入，`solve_command` 自带一份 flag 列表 |
| `icons/sheet.py`、`model/vanilla_palettes.py` | `ROOT` 未导入 |
| `icons/proxy_fit.py`、`studio/icon_server.py` | `Any` 未导入 |
| `icons/proxy_select.py` | `json` / `Path` 未导入 |
| `icons/normalizer.py` | 入口 guard 调 `main()` 却只在 `normalize_run` 里有 → 改为 guard 内惰性导入 |
| `collision/face_coverage.py` | `rebuild_voxel_from_faces` 调不存在的 `_face_solid_rect` 且必抛 NotImplementedError —— 无调用方，删除 |

- `gate-engine-entry-smoke` 加 `CollisionEntriesTest` 4 条（斜体 `compress_adaptive` 出六元盒、盒覆盖自身时
  air/miss 为 0、`solve_command` 走 `-m`、工作室 mode flag 与求解器同一张表），21 → 25 tests。

## 未发布 — 求解器热循环改为数组（输出逐位不变）

`collision/` 的求解路径从"逐体素 Python 循环"改成数组切片，盒坐标与 metrics 由金标准验证未变：

| 场景 | 改前 | 改后 |
|---|---|---|
| 多格挂架件 exact | 146.4 s | 0.56 s |
| piece_closed exact | 106.0 s | 0.70 s |
| 十格拼件 exact（10 格） | 337.2 s | 7.1 s |
| 十格拼件 fast（10 个斜体） | 210.6 s | 10.0 s |

- `optimize.calc_air`：每体素遍历全部盒子 → 每盒一次覆盖切片求和。
- `generate.VoxelGrid`：α 通道预摊平；`build_grid` 内部改用 `build_grid_np`，实体/薄壳/局部镂空/旋转四路都按掩膜写数组，出口再转 list。
- `generate.compress_voxels`：消费式数组切片替代 `visited` 逐格标记；整块实心走单盒短路。
- `generate.segment_rotated`：命中体素用向量化逆旋转，分段取 `argwhere` 结果。
- `run._shared_grids` / `_limit_to_cell` / `measure_collision`：数组标记、按掩膜裁格、三个计数字段直接求和；删掉 `_grid_columns` 等三个列跨度辅助。
- 新增门 `gate-collision-air`、`gate-collision-compress`，随机用例对逐体素定义。
- 金标准：`build/collision_ref`（改动前的副本）× 3 模型 × 2 模式，盒数与全部 metrics 逐位一致。


## v1.0.1 — 2026-11-25

**补回被误删的碰撞层**

- `collision/`（10 个 .py）与 `common/`（1 个 .py）回到仓库。v1.0.0 把它们当成死代码删掉，依据是
  "97 个脚本零 import"——而真实调用写的是 `sys.path.insert(.../collision)` 之后的
  `from run import deploy_collision`，模块名是文件不是目录，按目录名 grep 永远搜不到。
  代价是 mod 的 `processResources` 直接 `ModuleNotFoundError`。
- 重写 `run.deploy_collision` / `measure_collision` / `run.clip_cubes_to_bounds`，新增
  `generate.merge_exact_union_boxes`、`parse_model.filter_collision_cubes`、`audit_java_shapes.read_shape`
  （解析 `Shapes.or`/`Box.box`/`Shapes.box`/`.move()`/算术参数/常量递归）。
- 测量口径统一为**两侧都体素化、两侧都裁到 0..16 格**：倾斜件按真实薄片计，而不是它的大外接盒。
  判据是工具自己的候选必须能被自己的审计判绿——AABB 口径下候选自己都有 0.2–0.4% 的漏。
- `deploy/collision_profiles/recent_outdoor.json` 的 air/miss 上限按新口径重新标定，每条都写了
  重测日期与理由（某件 600→800 / miss 0.1→1.0、骨架 1.6→110）。
- 删除 `deploy/export_blockbench_assets.py`：它 import 的 `mcp_client` 早在 `tmp/` 清理时消失，
  现代替路径是 `mcpfabric/bb_mcp.mjs export_model`。

**新的门**

- `gate-imports`（`deploy/test_python_imports.py`）：读 AST 还原每条 import，指向空气就红。
  命令表 59→**60 条**，门 22→**23 个**。
- `deploy/test_entryway_models.py` 的 air 上限 35→220，理由写进断言旁：两像素板材的包络盒
  天然回吐 2.6 倍体积，35 是旧口径下的数字。

## v1.0.0 — 2026-11-25

工具独立成仓的第一个正式版本。

**能力**

- 命令表 59 条，四个阶段：source 5 / build 25 / gate 22 / observe 7。
  `python -m mcmodel list` 是唯一文档，`deploy/test_command_registry.py` 保证它描述的是磁盘现状。
- 22 个门，每条对应一次真实踩过的事故：分片模型漏声明 `RenderShape.MODEL` 会整块消失、
  模型 alpha 不声明会被涂成实心、跨格 uv 被镜像、生成器不重跑导致门报出已经修好的错。
- `gate` 默认先重跑 19 条批处理生成器，再跑需要的门。

**独立成仓**

- 从 mod 仓库 `git subtree split` 出来，mod 侧改为 submodule 引用；
  旧一代 JS 工具与 `collision/`、`common/` 一并移除（97 个脚本零 import），历史留在 `legacy` 分支。
- `deploy/audit_model_uv_sources.py` 的源路径改为相对自身文件，独立 clone 与 mod 内两种布局都成立。

**门面**

- `README.md`：定位、三条支柱、命令全表、安装、六十秒上手、已知边界、长远方向、许可。
- `LICENSE`（MIT）、`.github/workflows/gates.yml`（push 跑不依赖 mod 工程的静态门）、
  仓库 description 与 topics、release v1.0.0。
