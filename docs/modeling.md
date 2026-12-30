# 车联网边缘卸载仿真建模说明

> 依据：EdgeSimPy v1.1.0（Mesa tick 推进）。在 EdgeSimPy 之上构建**任务卸载层**（不使用原生容器部署流程）。
> 状态：设计定稿（默认选项已确认），Phase 1 实现前以此为准。

## 1. 研究问题

- **卸载决策**：每个任务在 本地（车辆）/ 路侧边缘节点（RSU）/ 云端 三者之一执行。
- **资源分配**：路侧计算资源在多车、多任务之间如何划分。
- **约束**：车辆移动、任务异构、节点容量与能耗限制。
- **优化目标**：
  1. 降低任务平均端到端时延与超时率；
  2. 降低系统能耗，提高路侧资源利用率；
  3. 兼顾边缘节点之间的负载均衡。

## 2. 与 EdgeSimPy 原生模型的差距

原生模型（`Service`/`Application`/`ContainerImage` 容器部署）不适用于任务卸载：

| 缺口 | 说明 |
|---|---|
| 无本地 / 云端选项 | 原生只有"服务放到某台 EdgeServer" |
| 无任务级计算模型 | `User.Delays` = 无线时延 + 链路传播时延，无排队、无 CPU 计算时间；部署时间 = 镜像层拉取时间 |
| 无"任务"实体 | 无任务到达、截止期、超时、异构负载概念 |
| 无车辆侧能耗 | 原生只记录 EdgeServer / NetworkSwitch 功率 |

**结论**：在 EdgeSimPy 的 tick 循环、场景加载、拓扑、基站关联、车辆移动、msgpack 日志机制之上自建任务层；**不使用原生 Service/Application 容器部署流程**。

## 3. 实体映射

| 现实概念 | 仿真载体 | 扩展属性 |
|---|---|---|
| 车辆 | `User` agent | 本地 CPU 频率 `f_local`、本地任务队列、本地能耗系数 |
| 车辆移动 | `User.coordinates_trace`（每 tick 坐标轨迹，预留 SUMO 轨迹替换接口） | 每 tick 关联基站（原生逻辑：坐标 = 基站坐标） |
| 任务 | 自定义 `Task` agent | 输入/输出数据量（bit）、计算量 `c_i`（cycles）、截止期 `deadline`、任务类型（计算密集 / 数据密集 / 时延敏感）、到达时刻、状态 |
| 路侧边缘节点 (RSU) | `BaseStation` + `EdgeServer` + `NetworkSwitch` | CPU 容量 `F_k`（cycles/s）、RAM `M_k`、功率模型（沿用 `LinearServerPowerModel` 等）、能量预算 `B_k` |
| 无线接入 | 基站 `wireless_delay` + 上下行速率 | 每车每 tick 的上行/下行传输速率 `r_up(t)`、`r_down(t)` |
| 云端 | 虚拟云节点（参数在 sidecar 配置中，不生成 EdgeSimPy 实体） | 容量无限大、固定回程时延、云端排队模型 |
| 仿真时钟 / 日志 | `Simulator`（tick 推进、`monitor()` → msgpack） | 自定义 agent 实现 `collect()` 即自动入日志 |

## 4. 任务生命周期与时间推进

```
任务到达(车辆 v, tick t)
  → 决策：本地 / 关联 RSU（或覆盖内指定 RSU）/ 云端
  → 卸载：排队等待 → RSU/云端按本 tick 分配的 CPU 份额推进计算
  → 计算完成 → 结果回传
  → 记录端到端时延；若 时延 > deadline 记一次超时（任务仍算完成但计罚）
```

每 tick 顺序：

1. 收集新到达任务；
2. 调用策略函数（决策 + 资源分配）；
3. 各节点按本 tick CPU 份额推进任务剩余计算量；
4. 结算完成 / 超时；
5. `collect()` 写日志。

## 5. 时延、能耗与约束

### 5.1 端到端时延

设任务 `i` 计算量 `c_i`（cycles），输入/输出数据量 `s_i^in`、`s_i^out`（bit）。

| 执行位置 | 公式 | 符号 |
|---|---|---|
| 本地 | `d_loc = q_local,i + c_i / f_v` | `q_local,i` 本地排队等待；`f_v` 车辆本地 CPU 频率 |
| RSU | `d_edge = s_i^in / r_up(t) + w_q + c_i / f_{i,k}(t) + s_i^out / r_down(t)` | `w_q` RSU 排队等待；`f_{i,k}(t)` 任务在 RSU k 上本 tick 获得的 CPU 份额 |
| 云端 | `d_cloud = t_up + t_backhaul + w_cloud + c_i / f_cloud + t_backhaul + t_down` | 固定回程时延 `t_backhaul`；云端排队 `w_cloud`；云端算力 `f_cloud` |

### 5.2 系统能耗（边界：车辆 + RSU）

| 来源 | 公式 |
|---|---|
| RSU | `E_RSU = Σ_t Σ_k P_k(t) · Δt`，`P_k(t)` 由 EdgeSimPy 功率模型按利用率计算 |
| 车辆本地执行 | `e_loc = κ · c_i · f_v²`（CMOS 模型，可简化为每 cycle 固定能耗系数） |
| 通信 | `P_tx · t_tx`（上行 / 下行分别计） |
| 云端 | **不计入系统能耗**（仅计时延） |

### 5.3 约束条件

- **容量**：`Σ_i f_{i,k}(t) ≤ F_k`，`Σ_i mem_i ≤ M_k`
- **能耗**：节点瞬时功率上限或周期能量预算 `Σ_t P_k(t)Δt ≤ B_k`
- **移动性**：tick t 只能卸载到车辆当前关联基站对应的 RSU（或覆盖范围内 RSU）；任务开始后在 RSU 上继续执行，回传经车辆**当前**关联 RSU 送达（不做跨 RSU 切换，后续可扩展）
- **任务**：每个任务只在一个位置执行；超时计罚，不丢弃

## 6. 指标定义（对应优化目标）

| 目的 | 指标 |
|---|---|
| 降低平均时延、超时率 | 平均端到端时延、P95 时延、超时率、按时完成率、按任务类型分解 |
| 降能耗、提利用率 | 总能耗（J）、RSU 平均 CPU 利用率、单完成任务能耗、活跃 RSU 数 |
| 负载均衡 | 各 RSU 利用率的变异系数 CV = σ/μ、Jain 公平指数 `(Σu)² / (N·Σu²)`、最大/最小利用率比 |

辅助指标（部署/迁移/网络，如放置成功率、部署时延分解、层拉取次数、数据量）在原生日志模式（`save_logs=True`）下可另行统计。

## 7. 策略接口

- 每 tick 被调用一次的纯函数：输入当前状态（车辆位置、新任务、各 RSU 利用率/队列/能耗），
- 输出：每个新任务的 `(执行位置, 目标 RSU)` + 各 RSU 的 CPU 份额分配向量；
- 不得预知未来；策略可带内部状态。
- 基线策略：全本地、全边缘、全云端、随机、**任务级 FIFO 首次适配**、贪心加权（时延/能耗权重可调）。
- 新策略（贪心加权、Lyapunov、启发式、RL 等）同签名插件接入，统一评估框架跑 策略 × 场景 × seed。

## 8. 已确认的默认建模选择

| # | 选择 | 决定 |
|---|---|---|
| 1 | 建模路线 | 在 EdgeSimPy 上自建任务层，不走原生容器模型 |
| 2 | 云端 | 容量无限大、固定回程时延；云端能耗不计入系统能耗，只算时延 |
| 3 | 时间粒度 | 1 tick = 0.1 s |
| 4 | RSU 资源分配 | 每 tick 连续 CPU 份额、可抢占（策略输出比例；离散核/非抢占后续扩展） |
| 5 | 移动性 | 卸载时须在车辆当前关联 RSU 覆盖内；卸载后车辆移动不影响任务执行，结果经车辆当前关联 RSU 回传 |
| 6 | 本地执行 | 本地单队列排队；电量仅作能耗统计，暂不做硬约束 |
| 7 | 车辆轨迹 | 先合成轨迹（可控可复现），接口预留 SUMO 真实轨迹替换 |

## 9. 实施阶段

| 阶段 | 内容 | 产出 |
|---|---|---|
| Phase 1 场景与任务模型 | 场景生成器（RSU 路网拓扑、车辆轨迹、任务流参数）+ `Task` agent + `OffloadingManager`（时延/队列/能耗推进）+ 3 个 sanity 基线（全本地/全边缘/全云端）及闭式解校验 | 场景 JSON、任务层代码 |
| Phase 2 指标与评估框架 | `collect()` 落 msgpack；`compute_metrics.py` 输出平均/P95 时延、超时率、能耗、利用率、负载均衡指标；固定 T、K 个 seed、统一日志目录 | `metrics.csv`、`summary.csv` |
| Phase 3 基线与新策略 | 任务级 FIFO 及基础启发式基线；策略注册机制 | 策略插件 |
| Phase 4 实验矩阵 | 车辆数（10/20/40）× 任务到达率（低/中/高）× RSU 容量/能耗权重；对比策略、显著性检验、时延-能耗-均衡 trade-off 表 | 实验报告/图表 |

## 10. Phase 1 实现约定（代码：`offloading/`）

- 入口：`python -m offloading.scenario` 生成场景；`python -m offloading.runner --scenario ... --policy ...` 运行；`python -m offloading.verify` 校验。
- 任务生成：每车每 tick 泊松到达（`arrival_rate_per_vehicle_per_sec × tick_seconds`），任务类型按权重抽样，参数均匀分布。
- 调度：`OffloadingScheduler` 每 tick 先推进任务层，再执行 `User.step()` 更新车辆位置/基站关联；自定义算子在 `resource_management_algorithm` 回调（`begin_tick`）中生成到达并调用策略。
- 计算/资源：本地、RSU、云端均为处理器共享（组内任务均分算力）；tick 内用事件驱动连续时间推进，完成时刻精确到 tick 内。
- 能耗：RSU 用线性功率模型（busy 时 P_max，空闲时 P_static），按 tick 内实际忙时积分；本地 `κ·cycles·f²`；通信只计上行 `P_tx·t_upload`；交换机不计能耗（power_model=None）。
- 利用率 = RSU 忙时占 tick 比例；负载均衡用各 RSU 平均利用率的 CV 与 Jain 公平指数。
- 超时：任务仍在执行时若已耗时超过 deadline 即标记超时；时延 = 完成时刻 − 到达时刻。到达但仿真结束仍未完成的任务计入 `tasks_unfinished`。
- 策略接口：`policy(state) -> {task_id: {"place": "local|edge|cloud", "rsu_id": int|None}}`，`edge` 的目标 RSU 必须等于车辆当前关联 RSU，否则抛 `ValueError`。
- 日志：`OffloadingWorld.msgpack` 记录每 tick 汇总指标；`dump_interval = horizon_ticks + 1` 保证单次 dump 不丢数据。

## 11. Phase 2 实现约定（代码：`offloading/metrics.py`、`offloading/evaluate.py`）

- 批量入口：`python -m offloading.evaluate --scenarios ... --policies ... --seeds 0-9 --output results/<name>`；同场景所有策略使用同一 seed 集合（公共随机数），seed 同时驱动任务到达流与车辆初始状态。
- 日志控制：`run_simulation(..., save_logs=False)`（`evaluate` 默认）把 `simulator.monitor` 置为空操作、`dump_interval=inf`，不写任何逐 tick 日志；`--save-logs` 或 `runner --no-logs` 反向切换。
- 输出文件（`results/<name>/`，不建议提交）：
  - `metrics.csv`：每行 = scenario × policy × seed；列为 run 级指标（同 `summary()` 字段，不含 `rsu_avg_utilization_by_id`）+ 派生指标 + `<type>.<metric>` 类型分解列。
  - `tasks.csv`：全部任务明细，前 3 列为 scenario / policy / seed，其余同 `task_records()`。
  - `summary.csv`（长表）：scenario, policy, metric, n, mean, std(ddof=1, n<2 为 NaN), median, q1, q3, iqr（分位数线性插值，忽略 NaN；n 为有效样本数）。
  - `wilcoxon.csv`：scenario, policy_a, policy_b, metric, n_pairs, mean_a, mean_b, stat, p_value。同场景同 seed 配对，`stat = min(W+, W-)`，双侧 p；零差值丢弃；无并列且 n≤15 用精确分布，否则正态近似（连续性校正 + 并列校正）。检验指标为 `KEY_METRICS`（时延、超时率、完成率、各能耗项、利用率、CV、Jain、单完成任务能耗）。
  - `run_config.json`：策略 / seed / 场景 / 日志开关快照。
- 派生指标：
  - `energy_per_completed_task_j = total_energy_j / tasks_completed`（含 RSU 静态功耗，无可比性时需结合能耗分项看）；
  - `rsu_active_count`：平均利用率 > 0 的 RSU 数；
  - `fairness_applicable = rsu_avg_utilization > 0`；不适用时 `rsu_utilization_cv` 与 `jain_fairness_index` 记为 NaN（不适用），Phase 1 的 `summary()` 原字段口径不变（仍为 0.0）。
- 类型分解：按 `type` 统计 arrived / completed / timed_out / timeout_rate / completion_rate / avg_delay_s / p95_delay_s（时延仅基于已完成任务，无完成任务时为 NaN）。
- `--skip-existing`：读取已有 `metrics.csv` 跳过已完成的 (scenario, policy, seed)，支持断点续跑。
- 校验：`python -m offloading.verify` 在 Phase 1 检查之后追加 Phase 2 检查（类型分解守恒、公平指标口径、聚合、Wilcoxon 已知样例、日志开关、批量落盘）。

## 12. Phase 3 实现约定（代码：`offloading/policies/baselines.py`、`heuristics.py`）

- 注册机制：`POLICIES` 放无状态 `policy(state)` 函数；`POLICY_FACTORIES` 放工厂 `make_xxx(config) -> policy(state)`，由 `resolve_policy(name, config)` 在**每次运行时新建实例**（保证随机数等内部状态在运行间重置）；`register_policy(name, fn, factory=False)` 可注册任意自定义策略。
- 新策略（均只读当前 `state`、不预知未来、不修改 state）：
  - `random`：每任务在 {local, edge(当前关联 RSU), cloud} 均匀随机；内部 `random.Random(config.seed + 7919)`。
  - `fifo_first_fit`：任务按 id（到达顺序）升序逐个决策；首选当前关联 RSU，适配条件为该 RSU 当前 `queue_len` + 本 tick 已接纳数 `< rsu_cpu_cores`；不适配时预估云端时延 `s_in/r_up + backhaul + c/f_cloud + backhaul + s_out/r_down ≤ deadline` 则云端，否则本地。
  - `greedy_latency` / `greedy_weighted` / `greedy_energy`（`alpha = 1.0 / 0.5 / 0.0`）：对三种位置计算 `cost = alpha·(d_est/deadline) + (1-alpha)·(e_est/e_local_ref)`，取最小：
    - 时延估计：本地 `c·(q_local+1)/f_local`；RSU `t_up + c·(q_edge+1)/F_k + t_down`；云端 `t_up + backhaul + c·(q_cloud+1)/f_cloud + backhaul + t_down`
    - 边际能耗估计：本地 `κ·c·f_local²`；RSU `P_tx·t_up + (P_max-P_static)·t_compute`（静态功耗与卸载决策无关，只计边际）；云端 `P_tx·t_up`
    - 归一化参考 `e_local_ref` = 该任务本地执行能耗（为 0 时取 1.0）
  - 注：`queue_len` 只统计计算中（`edge_compute` / `local_compute` / `cloud_compute`）的任务数，上传/下载/回程阶段不计入。
- 校验：`verify.py` 追加 FIFO 溢出分支、贪心三档对照、新策略泊松场景合法运行、random 可复现等检查。

## 13. Phase 4 参数矩阵（代码：`offloading/experiments.py`）

- 场景矩阵（13 个，统一 3×3 网格、300 tick、dt=0.1 s、默认 3 类任务、场景 seed=0）：
  - 负载矩阵 9 个：车辆数 {10, 20, 40} × 到达率 {0.5, 1.0, 2.0} 任务/车/s，命名 `v{车数}_r{到达率}`；
  - 条件矩阵 4 个（20 车、到达率 1.0）：`cloud_far`（回程 0.2 s）、`cloud_weak`（云端 2e9 cycles/s + 回程 0.1 s）、`rsu_low`（RSU 2 核 = 1e9 cycles/s）、`cloud_weak_rsu_low`（组合）。
- 场景落盘到 `scenarios/phase4/<name>/`（纳入版本控制）；`python -m offloading.experiments generate` 生成，`python -m offloading.experiments run --seeds 0-9 --output results/phase4` 生成并评估。
- 评估沿用 Phase 2 `run_batch`（8 策略 × 10 seed × 13 场景 = 1040 次运行）；结果结构不变（`scenario` 列区分场景），`results/` 不提交。结果分析见 `docs/phase4_report.md`。
- 校验：`verify.py` 追加 Phase 4 检查（矩阵 13 个唯一场景、维度/条件参数、场景目录生成与配置回读）。
