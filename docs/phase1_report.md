# Phase 1 实验报告：任务卸载仿真层搭建与校验

> 对应建模说明：`docs/modeling.md`；代码：`offloading/`；环境：`.venv`（Python 3.14.0 + edge_sim_py 1.1.0）。

## 1. 阶段目标

在 EdgeSimPy 的 tick 循环、场景加载、拓扑、车辆移动与 msgpack 日志机制之上搭建**任务卸载层**，支持：

- 每个任务在 本地 / 路侧边缘节点（RSU）/ 云端 三者之一执行；
- RSU 计算资源在任务间按处理器共享（连续性 CPU 份额）划分；
- 约束检查：车辆移动性（只能卸载到当前关联 RSU）、容量（份额和 ≤ 容量）、任务异构（3 类任务）、超时判定；
- 输出：端到端时延、超时率、完成率、系统能耗（RSU + 本地 + 上行发射）、RSU 利用率、负载均衡指标。

## 2. 代码与文件

| 文件 | 作用 |
|---|---|
| `offloading/config.py` | `ScenarioConfig` / `TaskType` 配置（默认参数、3 类异构任务分布） |
| `offloading/scenario.py` | 场景生成器：网格路网（每格 BS + Switch + RSU）、车辆折返轨迹、`dataset.json` + `scenario_config.json` |
| `offloading/agents.py` | `OffloadingWorld`：泊松到达、策略决策校验、tick 内事件驱动连续时间推进、能耗/利用率/超时统计、`collect()` 日志 |
| `offloading/scheduler.py` | `OffloadingScheduler`：每 tick 推进任务层后执行 `User.step()`（车辆移动/基站关联） |
| `offloading/runner.py` | `run_simulation()` 与命令行入口 |
| `offloading/policies/base.py` | Phase 1 sanity 基线：`all_local` / `all_edge` / `all_cloud` |
| `offloading/policies/__init__.py` | 策略注册表 `POLICIES` / `register_policy()` |
| `offloading/verify.py` | 校验脚本（闭式解、超时、守恒、确定性、移动性约束） |

运行环境与依赖：`.venv/bin/python`（Python 3.14.0），`edge_sim_py 1.1.0`（依赖 Mesa 1.2.1、networkx 3.4.2、msgpack 等），额外安装 matplotlib / seaborn / jupyter。

## 3. 实验步骤

### 3.1 运行校验

```bash
.venv/bin/python -m offloading.verify
```

### 3.2 生成演示场景

```bash
.venv/bin/python -m offloading.scenario --output scenarios/demo
```

默认参数：3×3 网格（9 个 RSU）、6 辆车、300 tick（1 tick = 0.1 s，共 30 s）、每车每秒 1 个任务（泊松到达）、任务类型按权重 0.4/0.3/0.3 抽样（compute_heavy / data_heavy / latency_sensitive）。

### 3.3 运行三个基线策略

```bash
.venv/bin/python -m offloading.runner --scenario scenarios/demo --policy all_local --seed 0
.venv/bin/python -m offloading.runner --scenario scenarios/demo --policy all_edge  --seed 0
.venv/bin/python -m offloading.runner --scenario scenarios/demo --policy all_cloud --seed 0
```

每个策略输出 JSON 汇总，并在 `scenarios/demo/logs/<policy>_seed0/` 生成 msgpack 日志（含 `OffloadingWorld.msgpack` 每 tick 汇总、`EdgeServer.msgpack`、`User.msgpack` 等）。

## 4. 校验结果（`python -m offloading.verify`）

测试场景：1×1 网格、1 辆车、10 tick = 1.0 s、脚本化单任务（cycles = 5e8，input = 5e5 bit，output = 4e5 bit，无排队）。参数：f_local = 1e9 cycles/s，F_RSU = 2e9 cycles/s，f_cloud = 1e10 cycles/s，上行 1e7 bit/s，下行 2e7 bit/s，回程 0.05 s，RSU P_max = 265 W、static = 60%（159 W），κ = 2e-27，P_tx = 0.5 W。

### 4.1 闭式解对比（全部 [OK]，误差 < 1e-6）

| 位置 | 指标 | 仿真值 | 闭式解 |
|---|---|---|---|
| 本地 | 端到端时延 | 0.500000 s | c / f_local = 0.5 s |
| 本地 | 本地能耗 | 1.000000 J | κ·c·f² = 1.0 J |
| 本地 | 发射能耗 | 0.000000 J | 0 |
| 本地 | RSU 能耗 | 159.000000 J | 空闲 P_static × 1.0 s = 159 J |
| 边缘 | 端到端时延 | 0.320000 s | 0.05 + 0.25 + 0.02 = 0.32 s |
| 边缘 | 发射能耗 | 0.025000 J | 0.5 W × 0.05 s |
| 边缘 | RSU 能耗 | 185.500000 J | 0.25×265 + 0.75×159 = 185.5 J |
| 边缘 | 本地能耗 | 0.000000 J | 0 |
| 云端 | 端到端时延 | 0.220000 s | 0.05 + 0.05 + 0.05 + 0.05 + 0.02 = 0.22 s |
| 云端 | RSU 能耗 | 159.000000 J | 空闲 159 J |
| 云端 | 发射能耗 | 0.025000 J | 0.5 W × 0.05 s |

### 4.2 其他校验

| 检查项 | 结果 |
|---|---|
| 超时判定 | 本地任务 delay = 0.50 s > deadline = 0.1 s → 正确标记 `timed_out`，`tasks_timed_out = 1` |
| 守恒 | arrived = 53 = completed 52 + unfinished 1 |
| 确定性 | 同 seed=7 两次运行 summary 与全部任务时延完全一致 |
| 随机性 | seed=7 arrived=53，seed=8 arrived=59，任务流不同 |
| 移动性约束 | 卸载到非关联 RSU 的决策抛出 `ValueError` 并被拒绝 |

结论：Phase 1 全部校验通过。

## 5. 演示场景结果（3×3 网格、6 车、30 s、192 任务，seed=0）

| 策略 | 到达 | 完成 | 未完成 | 超时数 | 平均时延 (s) | P95 时延 (s) | 超时率 | 完成率 | 总能耗 (J) | RSU 能耗 (J) | 本地能耗 (J) | 发射能耗 (J) | RSU 平均利用率 | 利用率 CV | Jain 公平指数 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all_local | 192 | 149 | 43 | 167 | 4.319 | 11.883 | 87.0% | 77.6% | 42969.96 | 42930.0 | 39.96 | 0.0 | 0.0% | 0.0 | 0.0 |
| all_edge | 192 | 189 | 3 | 39 | 0.520 | 1.085 | 20.3% | 98.4% | 48032.80 | 48024.21 | 0.0 | 8.59 | 17.8% | 0.657 | 0.698 |
| all_cloud | 192 | 191 | 1 | 0 | 0.232 | 0.397 | 0.0% | 99.5% | 42938.59 | 42930.0 | 0.0 | 8.59 | 0.0% | 0.0 | 0.0 |

结果解读（合理性检查）：

- **all_local**：本地单队列处理器共享，算力 5e8 cycles/s 远低于 RSU 的 2e9 cycles/s，排队严重 → 时延与超时率最高。
- **all_edge**：时延大幅下降，但 RSU 任务分布受车辆当前位置影响（CV ≈ 0.66），且负载集中时产生排队超时。
- **all_cloud**：云端 2e10 cycles/s + 无限容量 + 无开销回程，时延/超时最低，但 RSU 利用率 0、时间完全花在网络上，说明在给定参数下云端是"理想化强基线"；云能耗未计入系统能耗。
- **能耗**：总能耗约 43–48 kJ，主体为 9 台 RSU 的静态功耗（159 W × 30 s × 9 = 42.93 kJ）；all_edge 因计算时升至 265 W，能耗略高 5.1 kJ；本地/发射能耗占比极小。
- 负载均衡指标在 all_local / all_cloud 下为 0（RSU 未被使用），仅对 all_edge 有区分意义。

## 6. 实现约定与已知简化

- 云端为虚拟节点（参数在 `scenario_config.json`，不生成 EdgeSimPy 实体），云端能耗不计入系统能耗。
- 交换机 `power_model = None`，不计交换机能耗（能耗边界：RSU + 车辆本地 + 上行发射）。
- 处理器共享：本地 / RSU / 云端组内任务均分算力；RSU 内排队等待以计算变慢的形式体现，另有明确的传输阶段（上传/下载/回程）。
- 无线速率按任务固定（上行 10 Mbps、下行 20 Mbps），不随位置/信道变化；多任务同时上传不共享带宽。
- 超时：任务在执行中一旦累计耗时超过 deadline 即标记超时（仍继续完成）；到达但仿真结束仍未完成的任务计入 `tasks_unfinished`。
- 负载均衡指标：各 RSU 平均利用率的变异系数 CV 与 Jain 公平指数（全 0 时记为 0）。
- 参数与日志细节见 `docs/modeling.md` 第 10 节。

## 7. 阶段结论

Phase 1 的仿真基础设施、闭式解验证与标签日志均已就绪，三个 sanity 基线运行正常且结果符合物理直觉，可作为 Phase 2（统一指标提取与评估框架）和 Phase 3（任务级 FIFO 及优化策略）的基础。
