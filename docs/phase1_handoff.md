# Phase 1 → Phase 2 交接摘要

## 已完成的核心目标

- 在 EdgeSimPy v1.1.0 之上建成任务卸载仿真层 `offloading/`：
  - 决策位置：本地 / 路侧 RSU / 云端；RSU 计算资源按处理器共享（连续 CPU 份额）在任务间划分；
  - 约束：车辆移动性（只能卸载到车辆当前关联 RSU，违反抛 `ValueError`）、容量（份额和 ≤ 容量）、任务异构（3 类任务）、超时判定；
  - 指标：端到端时延（均值 / P95）、超时率、完成率、系统能耗（RSU + 本地计算 + 上行发射）、RSU 平均利用率、负载均衡（CV / Jain 公平指数）；
  - 场景生成器：网格路网（每格 BS + Switch + RSU）、车辆折返轨迹、泊松任务流；
  - 3 个 sanity 基线：`all_local` / `all_edge` / `all_cloud`；
  - 校验脚本 `verify.py` 全部通过：闭式解精确吻合（误差 < 1e-6）、超时判定、守恒、同 seed 确定性、不同 seed 随机性、移动性约束拒绝；
  - 演示场景（3×3、6 车、30 s、192 任务）三策略已跑通，结果见 `docs/phase1_report.md`。

## 关键架构 / 设计决策及原因

| 决策 | 原因 |
|---|---|
| 自建任务层，不使用原生 Service/Application 容器部署 | 原生无本地/云端、无任务级计算与排队、无截止期/超时、无车辆能耗 |
| 自定义配置放 `scenario_config.json` sidecar | `Simulator.initialize` 要求 dataset.json 顶层 key 必须是已注册组件类名 |
| 车辆轨迹坐标必须落在网格格子（= 基站坐标）上 | 原生 `User.step()` 用"坐标完全相等"关联基站 |
| 自定义 `OffloadingScheduler(DefaultScheduler)` | `DefaultScheduler` 不步进自定义 agent；每 tick 顺序：`world.progress_tick()` → `User.step()` → 时钟 +1 |
| 策略挂在 `Simulator.resource_management_algorithm` 回调 | 复用 EdgeSimPy 的 tick 循环与 `current_step`；`on_tick` → `begin_tick(k)` 生成任务到达并调用策略 |
| tick 内用事件驱动连续时间推进 | 完成时刻精确到 tick 内，与闭式解误差 < 1e-6；处理处理器共享份额与阶段切换（上传→计算→回程→下载） |
| 云端为虚拟节点（非 EdgeSimPy 实体） | 任务层不使用原生 NetworkFlow；云端参数在 sidecar，容量无限、不计能耗 |
| RSU 能耗用线性功率模型按忙时积分：`busy*P_max + (dt-busy)*P_static`；并写回 `server.cpu_demand = u*cpu` | 与 EdgeSimPy `LinearServerPowerModel` 一致；`EdgeServer.collect()` 原生日志同步正确 |
| 交换机 `power_model = None` | 能耗边界不含交换机，且空拓扑（1×1 网格）下原生 Conterato 模型会报错 |
| 本地能耗 `κ·cycles·f²`；通信只计上行 `P_tx·t_upload`；云端能耗不计 | 已确认的默认建模选择（`docs/modeling.md` §8） |
| `OffloadingWorld` 通过 `initialize_agent` 注册并实现 `collect()` | 自动进入 EdgeSimPy monitor 的 msgpack 日志（`OffloadingWorld.msgpack`） |
| `dump_interval = horizon_ticks + 1` | Simulator 每次 dump 会清空内存并覆盖文件，默认 100 步会丢前面数据 |
| 任务到达用独立 `random.Random(seed)` + 手写 Knuth 泊松 | 标准库 `random.Random` 无 `poisson`；保证可复现 |
| 移动性约束：`edge` 目标 RSU 必须等于车辆当前关联 RSU | 已确认的默认建模选择；不跨 RSU 切换，回传按当前关联 RSU 计下行 |
| 超时语义：执行中累计耗时 > deadline 即标记（仍完成）；结束时未完成计 `tasks_unfinished` | 超时率分母 = arrived，保证 arrived = completed + unfinished |
| 策略接口：`policy(state) -> {task_id: {"place": "local\|edge\|cloud", "rsu_id": int\|None}}` | 只暴露当前状态，便于统一评估与后续策略插拔 |

## 重要的文件路径和修改摘要

| 路径 | 内容 |
|---|---|
| `offloading/config.py` | `ScenarioConfig`、`TaskType`，默认参数与 3 类任务分布，`save/load` JSON |
| `offloading/scenario.py` | `build_dataset / generate_scenario / load_scenario`，CLI `python -m offloading.scenario` |
| `offloading/agents.py` | `TaskState`、`RsuState`、`OffloadingWorld`（到达、决策校验、进度推进、统计、`collect()`、`summary()`、`task_records()`） |
| `offloading/scheduler.py` | `OffloadingScheduler` |
| `offloading/runner.py` | `run_simulation(...) -> RunResult(summary, tasks, ticks, logs_directory)`，CLI `python -m offloading.runner` |
| `offloading/policies/__init__.py` | `POLICIES` 注册表、`register_policy()` |
| `offloading/policies/base.py` | `all_local` / `all_edge` / `all_cloud` |
| `offloading/verify.py` | 校验脚本，CLI `python -m offloading.verify` |
| `docs/modeling.md` | 建模说明（映射、公式、约束、默认选择、实施阶段、§10 Phase 1 实现约定） |
| `docs/phase1_report.md` | Phase 1 实验步骤与结果报告 |
| `scenarios/demo/` | 演示场景 `dataset.json`、`scenario_config.json` 及 `logs/<policy>_seed0/` |
| `FIFO/` | 原有容器放置基线（未改动，仅作参考） |
| `datasets/sample_dataset2.json`、`.venv/` | 官方示例数据集、虚拟环境（Python 3.14.0） |

## 遗留问题或下一步计划

Phase 2（指标与评估框架）：
- 统一结果落盘：多策略 × 多场景 × 多 seed 批量运行 → `metrics.csv`（明细）+ `summary.csv`（mean ± std / median [IQR]）；目前 `summary.csv` 仅存在于内存 `RunResult.summary`，任务明细仅在 `RunResult.tasks` 未落盘；
- 按任务类型分解指标（数据在 `task_records()` 的 `type` 字段，尚未进入汇总）；
- 固定仿真时长 T、K 个 seed、公共随机数（同 seed 集合用于所有策略）、配对显著性检验（如 Wilcoxon）；
- 日志量控制：当前每 tick 记录全部 `EdgeServer` / `User` / `NetworkSwitch` 日志，大规模实验需评估体积或裁剪；
- 无负载时利用率 CV/Jain 目前记为 0，需在报告中约定或改报"不适用"。

建模简化（Phase 2/3 可按需再评估）：
- 无线速率按任务固定（上行 10 Mbps / 下行 20 Mbps），不随位置/信道变化，多任务同时上传不共享带宽；
- RSU 内存容量与节点能量预算 `B_k` 仅统计、未作为硬约束；
- 云端为理想化强基线（无限容量、无排队、不计能耗）；
- 尚未实现任务级 FIFO 与启发式策略（Phase 3）；Phase 4 参数矩阵场景未生成。

## 阶段 2 必须遵守的约束

1. **接口契约**：保持 `policy(state)` 签名与 state 字段结构不变（`tick/time/tick_seconds/vehicles/rsus/cloud/new_tasks`）；新策略只通过 `policies/__init__.py` 注册。
2. **时间语义**：tick k 区间为 `[(k-1)dt, k*dt]`，任务在区间起点到达，`dt = 0.1 s`；不得更改 tick 定义。
3. **能耗边界与公式**：系统能耗 = RSU（线性功率模型，含空闲静态功耗）+ 本地 `κ·c·f²` + 上行发射 `P_tx·t_upload`；云端与交换机不计；不得私自改动口径，如需变更要新旧指标并列。
4. **指标定义**：`timeout_rate = tasks_timed_out / tasks_arrived`；`avg_delay/p95` 基于已完成任务；超时任务仍完成；`arrived = completed + unfinished`。
5. **公平评估**：同场景、同 horizon T、同 seed 集合、同 `tick_duration`、同停止条件下对比策略；每次运行独立 `logs_directory`（默认 `scenario_dir/logs/<policy>_seed<seed>`，会覆盖），`dump_interval` 必须 > horizon；策略只看当前状态，不得预知未来。
6. **可复现性**：沿用 `random.seed(seed)` + `simulator.random.seed(seed)` + 独立 `random.Random(seed)`；策略若用随机数需自带 seed。
7. **不破坏 Phase 1**：`python -m offloading.verify` 必须持续通过；不改动 `FIFO/` 遗留基线；`dataset.json` 顶层只能包含 EdgeSimPy 已注册组件类名，自定义配置放 sidecar。
8. **流程约束**：涉及 3 个以上文件改动先出中文实施方案待确认；修改配置文件（settings/CLAUDE.md/.env 等）前先说明并获允许。
