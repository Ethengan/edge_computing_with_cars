# Phase 3 报告：任务级 FIFO 与启发式策略

> 日期：2026-12-30　环境：`.venv`（Python 3.14.0，EdgeSimPy 1.1.0）
> 策略实现约定见 `docs/modeling.md` §12。

## 1. 阶段目标

在 Phase 1/2 基础上补齐有区分度的基线策略与启发式策略，并通过 Phase 2 评估框架统一对比（同场景、同 seed 集合、公共随机数、配对 Wilcoxon）。

## 2. 新增/修改内容

| 文件 | 变更 |
|---|---|
| `offloading/policies/baselines.py`（新增） | `make_random_node`（`random`）、`make_fifo_first_fit`（`fifo_first_fit`） |
| `offloading/policies/heuristics.py`（新增） | `make_greedy(config, alpha)` → 注册 `greedy_latency`(α=1) / `greedy_weighted`(α=0.5) / `greedy_energy`(α=0) |
| `offloading/policies/__init__.py`（修改） | 新增 `POLICY_FACTORIES`、`resolve_policy(name, config)`、`all_policy_names()`；工厂策略每次运行新建实例（重置 RNG 等内部状态） |
| `offloading/evaluate.py`、`runner.py`（修改） | 按场景配置解析策略；CLI choices 覆盖全部已注册策略 |
| `offloading/verify.py`（修改） | 追加 Phase 3 检查 |
| `docs/modeling.md`（修改） | 新增 §12 Phase 3 实现约定 |

## 3. 策略定义

| 名称 | 类型 | 决策规则 |
|---|---|---|
| `all_local` / `all_edge` / `all_cloud` | 基线 | 全部任务分别放本地 / 当前关联 RSU / 云端 |
| `random` | 基线 | 每任务在 {本地, 关联 RSU, 云端} 均匀随机；内部 `Random(seed+7919)` |
| `fifo_first_fit` | 基线 | 按到达顺序逐个决策；关联 RSU 当前并发任务数（含本 tick 已接纳）< `rsu_cpu_cores`(4) 则卸载到边缘；否则若预估云端时延 ≤ deadline 则云端，否则本地 |
| `greedy_latency` (α=1) | 启发式 | 最小预估时延：本地 `c(q+1)/f_v`；RSU `t_up + c(q+1)/F_k + t_down`；云端 `t_up + bh + c(q+1)/f_cloud + bh + t_down` |
| `greedy_weighted` (α=0.5) | 启发式 | 最小 `α·(d_est/deadline) + (1-α)·(e_est/e_local)` |
| `greedy_energy` (α=0) | 启发式 | 最小边际能耗：本地 `κ·c·f_v²`；RSU `P_tx·t_up + (P_max-P_static)·t_compute`；云端 `P_tx·t_up` |

预估只用当前 `state` 中可见信息，不做未来预测；全部策略复杂度 O(新任务数)。

## 4. 校验结果（`python -m offloading.verify`）

Phase 1/2 检查全部保持通过；新增 Phase 3 检查全部 [OK]：

| 检查项 | 结果 |
|---|---|
| FIFO 阈值 | 队列空 + 6 任务 → 前 4 个（= `rsu_cpu_cores`）走边缘，后 2 个溢出云端 |
| FIFO deadline 溢出 | 云端预估时延 0.12 s > deadline 0.01 s → 溢出本地 |
| FIFO 已有负载 | RSU 已有 3 个并发任务 → 本 tick 仅再接纳 1 个 |
| 贪心三档对照（云端慢） | latency→边缘、weighted→本地（本地能耗远小于 RSU 边际能耗）、energy→云端 |
| 贪心（计算量大） | 1e9 cycles 时 greedy_latency 选云端（0.165 s < 边缘 0.515 s，抵消 0.1 s 回程） |
| 新策略可运行 | 5 个新策略在泊松场景均跑通且 arrived = completed + unfinished |
| random 可复现 | 每次 resolve 新建实例，同 seed 两次运行 summary 与任务明细完全一致 |

## 5. 演示场景实验（8 策略 × 10 seed）

- 场景：`scenarios/demo`（3×3 网格、6 车、30 s、到达率 1.0 任务/车/s）
- seed：0–9（公共随机数），命令：
```
.venv/bin/python -m offloading.evaluate --scenarios scenarios/demo \
  --policies all_local all_edge all_cloud random fifo_first_fit greedy_latency greedy_weighted greedy_energy \
  --seeds 0-9 --output results/phase3_demo
```

### 5.1 总表（10 seed：mean ± std）

| 策略 | 平均时延 (s) | P95 时延 (s) | 超时率 | 完成率 | 总能耗 (J) | RSU 平均利用率 | 利用率 CV | Jain |
|---|---|---|---|---|---|---|---|---|
| all_local | 3.906 ± 0.440 | 11.282 ± 1.395 | 0.887 ± 0.029 | 0.789 ± 0.074 | 42968.5 ± 1.6 | 0 | N/A | N/A |
| all_edge | 0.512 ± 0.018 | 1.173 ± 0.077 | 0.231 ± 0.045 | 0.985 ± 0.006 | 47795.5 ± 462.3 | 0.170 ± 0.016 | 0.650 ± 0.068 | 0.703 ± 0.043 |
| all_cloud | 0.229 ± 0.007 | 0.398 ± 0.008 | 0.000 | 0.995 ± 0.004 | 42937.8 ± 1.0 | 0 | N/A | N/A |
| random | 0.727 ± 0.098 | 2.837 ± 0.709 | 0.282 ± 0.024 | 0.979 ± 0.008 | 44541.1 ± 207.6 | 0.056 ± 0.007 | 0.730 ± 0.141 | 0.655 ± 0.088 |
| fifo_first_fit | 0.475 ± 0.014 | 1.069 ± 0.063 | 0.205 ± 0.038 | 0.985 ± 0.006 | 47695.2 ± 457.8 | 0.166 ± 0.016 | 0.632 ± 0.064 | 0.715 ± 0.041 |
| greedy_latency | **0.219 ± 0.005** | **0.376 ± 0.016** | 0.000 | 0.995 ± 0.004 | 43246.9 ± 55.7 | 0.011 ± 0.002 | 0.741 ± 0.193 | 0.651 ± 0.116 |
| greedy_weighted | 0.225 ± 0.007 | 0.389 ± 0.021 | 0.000 | 0.995 ± 0.004 | **42936.9 ± 0.8** | 0 | N/A | N/A |
| greedy_energy | 0.228 ± 0.007 | 0.405 ± 0.030 | 0.000 | 0.994 ± 0.004 | 42936.9 ± 0.8 | 0 | N/A | N/A |

（median / IQR 见 `results/phase3_demo/summary.csv`；N/A = `fairness_applicable=False`。）

### 5.2 决策位置分布（10 seed 全部任务占比）

| 策略 | local | edge | cloud |
|---|---|---|---|
| random | 33.1% | 32.1% | 34.7% |
| fifo_first_fit | 0% | 97.9% | 2.1% |
| greedy_latency | 7.5% | 17.1% | 75.4% |
| greedy_weighted | 14.9% | 0% | 85.1% |
| greedy_energy | 16.8% | 0% | 83.2% |

- `greedy_latency`：小计算量的数据密集任务选本地（避免 0.1–0.3 s 上行），中等计算任务选边缘（避免 0.1 s 回程），计算密集任务选云端。
- `greedy_weighted` / `greedy_energy`：RSU 边际能耗（106 W × 计算时长，约 5–50 J）远高于本地 `κ·c·f²`（约 0.05–0.5 J），几乎从不选边缘；在云端与本地间按"小数据量/小计算量"任务选本地、其余选云端。
- 因此这两个策略的 RSU 利用率为 0，公平指标不适用（NaN）。

### 5.3 按任务类型超时率（10 seed 均值）

| 策略 | compute_heavy | data_heavy | latency_sensitive |
|---|---|---|---|
| all_edge | 0.119 | 0.009 | 0.603 |
| random | 0.340 | 0.034 | 0.466 |
| fifo_first_fit | 0.077 | 0.000 | 0.576 |
| greedy_latency / weighted / energy | 0.000 | 0.000 | 0.000 |

`fifo_first_fit` 把时延敏感类超时率从 `all_edge` 的 60.3% 降到 57.6%（溢出到云端缓解了 RSU 排队），但提升有限；贪心三档将超时全部消除。

### 5.4 关键配对 Wilcoxon（n_pairs=10，双侧，`results/phase3_demo/wilcoxon.csv`）

| 对比 (a vs b) | 指标 | mean_a | mean_b | T | p |
|---|---|---|---|---|---|
| all_cloud vs greedy_latency | 平均时延 (s) | 0.2290 | 0.2192 | 0 | 0.00195 |
| all_cloud vs greedy_latency | 总能耗 (J) | 42937.8 | 43246.9 | 0 | 0.00195 |
| greedy_latency vs greedy_weighted | 平均时延 (s) | 0.2192 | 0.2247 | 0 | 0.00195 |
| greedy_latency vs greedy_weighted | 总能耗 (J) | 43246.9 | 42936.9 | 0 | 0.00195 |
| all_edge vs fifo_first_fit | 平均时延 (s) | 0.5121 | 0.4749 | 0 | 0.00195 |
| all_edge vs fifo_first_fit | 超时率 | 0.2310 | 0.2047 | 0 | 0.00195 |
| fifo_first_fit vs random | 平均时延 (s) | 0.4749 | 0.7265 | 0 | 0.00195 |
| all_edge vs random | 超时率 | 0.2310 | 0.2818 | 3 | 0.00977 |
| fifo_first_fit vs greedy_latency | 超时率 | 0.2047 | 0.0000 | 0 | 0.00195 |

- 全部对比方向在 10 个 seed 上一致，达到精确下限 p=0.00195（`all_edge vs random` 超时率有 1 对几乎持平，T=3，p=0.0098）。
- 时延/超时率为 0/0 的对比（如两策略超时率均为 0）差值为零被丢弃 → p=NaN。

## 6. 结果解读与 trade-off

| 目标 | 最优策略 | 说明 |
|---|---|---|
| 最低时延 / P95 | `greedy_latency` | 平均 0.219 s，比 `all_cloud`（0.229 s）低 4.3%，P95 低 5.6%：为小任务选本地/边缘避开回程时延 |
| 最低总能耗 | `greedy_weighted` / `greedy_energy` | 约 42936.9 J（≈ 仅 RSU 静态功耗），但代价是完全不用边缘、吞吐质量接近云端 |
| 时延–能耗均衡 | `greedy_weighted` | 能耗与 `all_cloud` 持平，时延略优于 `all_cloud`（0.2247 vs 0.2290 s），超时率 0 |
| 边缘资源利用 / 均衡 | `fifo_first_fit` | 边缘卸载 97.9%，Jain 0.715 略高于 `all_edge` 0.703，超时率从 0.231 降至 0.205 |

**关键发现**：
1. 在本演示场景参数下（云端 2e10 cycles/s、0.05 s 回程、无限容量、不计能耗），云端是强基线；但 `greedy_latency` 通过"小任务不绕云端"反超云端 —— 回程时延使边缘/本地对短任务更优。
2. 能耗口径下 RSU 的边际能耗远大于本地与云端发射能耗，纯能耗策略退化为"几乎全云端 + 少量本地"，说明若强调边缘能效需配合 RSU 静态功耗摊薄（利用率）看，而不只是单任务边际能耗。
3. 边缘集中卸载（`all_edge` / `fifo_first_fit`）的瓶颈在于路侧算力与负载不均（CV≈0.63–0.65，Jain≈0.70–0.72），负载均衡仍有提升空间（Phase 4 或后续策略方向）。

## 7. 局限与下一步（Phase 4）

- 当前仅演示场景 1 个；Phase 4 需生成参数矩阵场景（车辆数 × 到达率 × RSU 容量/回程时延）并对比策略；建议加入"云端较弱/回程更长"的场景，以体现边缘卸载策略的差异（演示场景下云端过于强势）。
- 贪心策略基于单步均分近似（假设任务等大、只看当前并发数），未考虑任务剩余计算量；可作为后续改进方向。
- Lyapunov / RL 策略留作扩展，不在本阶段范围。
- `docs/thesis_outline.md` 第 5 章策略清单已同步更新。
