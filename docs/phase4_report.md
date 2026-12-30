# Phase 4 报告：参数矩阵实验

> 日期：2026-12-30　环境：`.venv`（Python 3.14.0，EdgeSimPy 1.1.0）
> 场景与实验约定见 `docs/modeling.md` §13。

## 1. 阶段目标

在 13 个场景（负载矩阵 9 + 条件矩阵 4）上对比 8 个策略（× 10 seed，公共随机数），回答 Phase 3 遗留问题：边缘卸载何时有价值、能耗与负载均衡表现如何、极端负载下的策略鲁棒性。

## 2. 场景矩阵

统一：3×3 网格（9 RSU）、30 s（300 tick，dt=0.1 s）、默认 3 类任务分布、场景生成 seed=0、RSU 4 核（2e9 cycles/s）、云端 2e10 cycles/s + 回程 0.05 s（除非下表改动）。

**A. 负载矩阵（9 个）**：车辆数 {10, 20, 40} × 到达率 {0.5, 1.0, 2.0} 任务/车/s，命名 `v10_r0.5` … `v40_r2`。

**B. 条件矩阵（4 个，20 车、到达率 1.0）**：

| 场景 | 改动 |
|---|---|
| `cloud_far` | `cloud_backhaul_delay_s = 0.2` |
| `cloud_weak` | 云端算力 2e9 cycles/s、回程 0.1 s |
| `rsu_low` | `rsu_cpu_cores = 2`（边缘算力减半） |
| `cloud_weak_rsu_low` | 云端弱 + 边缘算力减半 |

**策略（8）**：`all_local` / `all_edge` / `all_cloud` / `random` / `fifo_first_fit` / `greedy_latency` / `greedy_weighted` / `greedy_energy`；**seed** 0–9。

## 3. 实现与运行

| 文件 | 变更 |
|---|---|
| `offloading/experiments.py`（新增） | `phase4_configs()`、`generate_matrix()`；CLI `python -m offloading.experiments generate\|run` |
| `offloading/verify.py`（修改） | 追加 Phase 4 矩阵校验（13 个唯一场景、维度匹配、条件参数正确、目录生成与回读） |
| `scenarios/phase4/` | 13 个生成场景（纳入版本控制，可复现） |
| `docs/modeling.md` §13、`docs/thesis_outline.md` §6 | 同步更新 |

```
.venv/bin/python -m offloading.experiments generate --output scenarios/phase4
.venv/bin/python -m offloading.experiments run --seeds 0-9 --output results/phase4
```

- 共 13 × 8 × 10 = **1040 次运行**，总耗时约 **3 分 29 秒**（单核，不写逐 tick 日志）。
- 产出：`metrics.csv`（1040 行，0.5 MB）、`summary.csv`（0.5 MB）、`wilcoxon.csv`（0.4 MB）、`tasks.csv`（约 135 MB，已忽略）。
- 校验：`python -m offloading.verify` 全部通过（Phase 1–4），Phase 4 新增 2 项 [OK]。

## 4. 结果

### 4.1 平均时延 (s)（10 seed 均值）

| 场景 | all_local | all_edge | all_cloud | random | fifo_first_fit | greedy_latency | greedy_weighted | greedy_energy |
|---|---|---|---|---|---|---|---|---|
| v10_r0.5 | 1.923 | 0.416 | 0.225 | 0.603 | 0.412 | **0.216** | 0.221 | 0.223 |
| v10_r1 | 3.956 | 0.524 | 0.233 | 0.693 | 0.494 | **0.223** | 0.229 | 0.232 |
| v10_r2 | 7.998 | 0.964 | 0.256 | 0.935 | 0.582 | **0.241** | 0.249 | 0.254 |
| v20_r0.5 | 1.963 | 0.491 | 0.231 | 0.600 | 0.468 | **0.221** | 0.225 | 0.227 |
| v20_r1 | 4.011 | 0.967 | 0.255 | 0.701 | 0.579 | **0.240** | 0.247 | 0.250 |
| v20_r2 | 8.006 | 3.618 | 1.574 | 1.024 | 0.605 | **0.310** | 0.719 | 0.897 |
| v40_r0.5 | 1.988 | 1.200 | 0.255 | 0.614 | 0.576 | **0.239** | 0.246 | 0.247 |
| v40_r1 | 4.152 | 3.522 | 1.555 | 0.771 | 0.596 | **0.310** | 0.695 | 0.993 |
| v40_r2 | 7.925 | 7.272 | 7.836 | 1.475 | 2.615 | **0.894** | 3.248 | 5.584 |
| cloud_far | 4.011 | 0.967 | 0.555 | 0.814 | 0.621 | **0.392** | 0.494 | 0.503 |
| cloud_weak | 4.011 | 0.967 | 12.787 | 2.137 | 0.664 | **0.590** | 2.939 | 3.640 |
| rsu_low | 4.011 | 4.053 | 0.255 | 0.863 | 0.608 | **0.246** | 0.247 | 0.250 |
| cloud_weak_rsu_low | 4.011 | 4.053 | 12.787 | 2.359 | 1.729 | **0.997** | 2.939 | 3.640 |

`greedy_latency` 在全部 13 个场景中平均时延最低；配对 Wilcoxon 对比其余 7 个策略在 13/13 场景均显著（p=0.0020，n=10 精确下限）。

### 4.2 超时率（10 seed 均值）

| 场景 | all_local | all_edge | all_cloud | random | fifo_first_fit | greedy_latency | greedy_weighted | greedy_energy |
|---|---|---|---|---|---|---|---|---|
| v10_r0.5 | 0.745 | 0.158 | 0.000 | 0.277 | 0.155 | 0.002 | 0.000 | 0.000 |
| v10_r1 | 0.876 | 0.240 | 0.001 | 0.274 | 0.221 | 0.002 | 0.001 | 0.001 |
| v10_r2 | 0.958 | 0.459 | 0.013 | 0.305 | 0.290 | 0.011 | 0.011 | 0.011 |
| v20_r0.5 | 0.752 | 0.213 | 0.000 | 0.271 | 0.199 | 0.001 | 0.000 | 0.000 |
| v20_r1 | 0.876 | 0.451 | 0.015 | 0.282 | 0.287 | 0.013 | 0.013 | 0.013 |
| v20_r2 | 0.958 | 0.844 | 0.687 | 0.346 | 0.309 | **0.090** | 0.409 | 0.474 |
| v40_r0.5 | 0.754 | 0.494 | 0.014 | 0.276 | 0.287 | 0.014 | 0.013 | 0.013 |
| v40_r1 | 0.884 | 0.823 | 0.647 | 0.336 | 0.301 | **0.087** | 0.383 | 0.469 |
| v40_r2 | 0.959 | 0.956 | 0.960 | 0.487 | 0.774 | **0.558** | 0.867 | 0.820 |
| cloud_far | 0.876 | 0.451 | 0.297 | 0.389 | 0.320 | **0.171** | 0.298 | 0.297 |
| cloud_weak | 0.876 | 0.451 | 0.969 | 0.635 | 0.348 | **0.296** | 0.826 | 0.822 |
| rsu_low | 0.876 | 0.888 | 0.015 | 0.395 | 0.318 | 0.013 | 0.013 | 0.013 |
| cloud_weak_rsu_low | 0.876 | 0.888 | 0.969 | 0.747 | 0.732 | **0.582** | 0.826 | 0.822 |

### 4.3 完成率（10 seed 均值，重点看高负载）

| 场景 | all_edge | all_cloud | random | fifo_first_fit | greedy_latency | greedy_weighted | greedy_energy |
|---|---|---|---|---|---|---|---|
| v20_r2 | 0.706 | 0.908 | 0.957 | 0.980 | **0.990** | 0.976 | 0.958 |
| v40_r1 | 0.656 | 0.896 | 0.975 | 0.981 | **0.990** | 0.968 | 0.937 |
| v40_r2 | 0.291 | 0.337 | 0.907 | 0.795 | **0.973** | 0.829 | 0.428 |
| cloud_weak | 0.961 | 0.074 | 0.758 | 0.974 | **0.978** | 0.868 | 0.204 |
| cloud_weak_rsu_low | 0.687 | 0.074 | 0.751 | 0.797 | **0.963** | 0.868 | 0.204 |

注意：平均时延只统计已完成任务；在高负载下 `all_edge` / `all_cloud` 因大量任务未完成（未完成不计入时延），其"时延"与其他策略的完成率不可比 —— 必须结合完成率/超时率解读。

### 4.4 能耗与 RSU 利用率

- **总能耗**：`all_local` / `all_cloud` ≈ 43.0 kJ（9 台 RSU 静态功耗 42.93 kJ + 少量本地/发射）；`all_edge` 随负载升到 59–71 kJ（RSU 忙时 265 W）；`greedy_weighted` / `greedy_energy` 恒定 ≈ 42.94–43.22 kJ（几乎不用 RSU）；`greedy_latency` 43.2–67.3 kJ（负载越大 RSU 用得越多，v40_r2 达 67.3 kJ / 利用率 0.847）。
- **单完成任务能耗**（J/完成，含静态功耗摊销）：
  - v40_r2：greedy_weighted 21.6 < greedy_latency 28.6 < fifo 36.0 < greedy_energy 41.6 < all_cloud 52.8 < all_local 54.4 < all_edge 101.4
  - cloud_weak：greedy_weighted 82.1 < greedy_latency 94.0 < fifo 98.0 < all_local 98.1 < all_edge 102.0 << all_cloud 972.8（大量未完成摊高）
  - 低负载：各策略 70–317 J，差异主要来自完成率与 RSU 静态功耗摊薄。
- **RSU 平均利用率**：`all_edge` 在 v40_r2 达 0.987（饱和）；`greedy_latency` 在云端正常时仅 0.009–0.055（低负载）~0.847（极端过载），在 `cloud_far` 0.264、`cloud_weak` 0.442、`cloud_weak_rsu_low` 0.546 —— **云端变弱时贪心策略会主动更多使用边缘**。

### 4.5 负载均衡

- 低/中负载：`all_edge` 利用率 CV 0.28–0.39、Jain 0.87–0.93；`fifo_first_fit` 在 8/13 场景 CV 低于 `all_edge`（如 v20_r1：0.247 vs 0.279；Jain 0.942 vs 0.927），改善幅度有限（溢出触发阈值较粗）；在 v20_r2、v40_r1、v40_r2、rsu_low、cloud_weak_rsu_low 中 `all_edge` 的 CV 反而更低（RSU 接近饱和，负载自然拉平）。
- 高负载（v40_r2）：RSU 基本饱和，所有用边缘的策略 CV ≈ 0.016–0.099、Jain ≈ 0.98–0.99，负载自然均衡。
- `greedy_latency` 不追求均衡，CV/Jain 一般差于 all_edge / fifo（除饱和场景）。`rsu_low` 下 `greedy_latency` 仅极少量使用一个 RSU（平均利用率 0.0004），触发「有负载但极小」的数值病态：CV=2.05、Jain=0.219，解读时需结合利用率（此时公平指标无实际意义）。
- `greedy_weighted` / `greedy_energy` 全场景 RSU 利用率 0 → 公平指标 NaN（不适用）。

### 4.6 关键 Wilcoxon（n_pairs=10，双侧）

| 对比 | 结论 | 场景覆盖 |
|---|---|---|
| greedy_latency vs 其余 7 策略（avg_delay） | 全部显著更优，p=0.0020 | 13/13 |
| greedy_latency vs greedy_weighted（avg_delay） | greedy_latency 更优，p=0.0020 | 13/13 |
| greedy_latency vs greedy_weighted（total_energy） | greedy_weighted 更低，p=0.0020 | 13/13 |
| fifo_first_fit vs all_edge（avg_delay / timeout） | fifo 更优，p=0.0020（v10_r0.5 不显著 p=0.125） | 12/13 |
| fifo_first_fit vs all_edge（中高负载 v20_r2、v40_r1、rsu_low 等） | 时延从 3.6–4.1 s 降到 0.6 s，超时率 0.45–0.89 降到 0.29–0.32 | 显著 |

## 5. 结论（回答 Phase 3 的遗留问题）

1. **边缘卸载的价值**：云端回程变长或算力变弱时体现明显 —— `cloud_far` 下 all_cloud 时延 0.555 s（vs 默认 0.255）；`cloud_weak` 下 all_cloud 时延 12.79 s、完成率仅 7.4%，而 `greedy_latency` 0.59 s / 97.8%，`fifo_first_fit` 0.66 s / 97.4%。`greedy_latency` 会自适应地多走边缘（利用率 0.44–0.55）。
2. **过载鲁棒性**：v40_r2（80 任务/s，需求 4.2e10 cycles/s 远超云端 2e10 + 边缘 1.8e10）下，`greedy_latency` 完成率 97.3%、时延 0.894 s；`all_edge` / `all_cloud` 均崩溃（完成率 29–34%）；`fifo_first_fit` 完成率 79.5%，是最好用的简单基线。
3. **能耗**：总能耗仍以 RSU 静态功耗为主；高负载下"省能耗"（greedy_weighted，稳定 43 kJ，完成率 82.9%）与"保时延"（greedy_latency，67.3 kJ，完成率 97.3%）构成清晰 trade-off；单完成任务能耗在 v40_r2 上 greedy_weighted 21.6 J 最低、all_edge 101.4 J 最高。
4. **负载均衡**：`fifo_first_fit` 以很小的代价（阈值溢出云端）略微改善 `all_edge` 的 CV/Jain；现有策略均无显式均衡目标，非饱和场景下 CV 仍在 0.25–0.39。若要追求均衡，可后续加轮询/负载感知策略（不在 Phase 4 范围）。
5. **能耗权重 α 的指导**：α=1（时延优先）综合最优（时延、超时、完成率）但能耗与 RSU 利用率最高；α=0.5 在过载以外与云端持平、过载时兼顾完成率；α=0 基本退化为"云端 + 少量本地"，不推荐。

### 各条件下推荐策略

| 条件 | 推荐 | 理由 |
|---|---|---|
| 云端正常（默认参数） | `greedy_latency` | 13/13 场景时延最低，超时接近 0 |
| 云端回程长 / 云端弱 | `greedy_latency`（次选 `fifo_first_fit`，实现简单） | 自适应使用边缘，避免云端拥堵 |
| 边缘算力紧张（rsu_low） | `greedy_latency` | 主动减少边缘使用，退化为云端 + 少量本地 |
| 极端过载（v40_r2） | `greedy_latency`（能耗敏感时 `greedy_weighted`） | 完成率 97.3% / 82.9% |
| 强约束能耗、可接受时延上升 | `greedy_weighted` | 总能耗恒定 ≈ 43 kJ |

### 4.7 图表（`docs/figures/`，由 `python -m offloading.plots` 生成）

| 文件 | 内容 | 对应结论 |
|---|---|---|
| `fig1_delay_vs_load.png` | 负载矩阵 3 面板折线（车辆数 10/20/40，横轴到达率，对数 y），5 策略 | 高负载下 all_edge/all_cloud/all_local 时延急剧上升，greedy_latency 最平稳 |
| `fig2_condition_scenarios.png` | 条件矩阵分组柱状（左：平均时延，对数；右：完成率），5 策略 | cloud_weak 下 all_cloud 时延崩到 12.8 s、完成率 7%；greedy_latency 稳 |
| `fig3_overload_v40_r2.png` | v40_r2 完成率与超时率水平条形（强调 greedy_latency，其余灰色） | 极端过载：greedy_latency 97.3% 完成率远高于其他策略 |
| `fig4_tradeoff.png` | v40_r2 与 cloud_weak 的时延–能耗散点（8 策略直接标注） | 时延优先（greedy_latency）vs 能耗优先（greedy_weighted）的 trade-off |
| `fig5_balance_cv.png` | 负载矩阵 3 面板折线：RSU 利用率 CV（4 个使用边缘的策略） | fifo_first_fit 在低/中负载 CV 略低于 all_edge；饱和时趋近 0 |

配色为固定实体色（同一策略在所有图中颜色一致），取自通过色盲安全校验的分类色板；静态 PNG 白底，DPI 200，可直接插入论文。

## 6. 局限与后续

- 云端仍为理想化参数（无限容量、不计能耗）；条件矩阵用 `cloud_far` / `cloud_weak` 做了补充，但云端排队模型是全局处理器共享，`cloud_weak` 下 all_cloud 崩溃较快，结论偏极端。
- 平均时延基于已完成任务，高负载时必须与完成率/超时率联合解读（报告中已注明）。
- `greedy_*` 预估基于"当前并发数等分算力"的近似，不跟踪任务剩余计算量。
- 公平指标在平均利用率极小时（如 rsu_low 下 greedy_latency 0.0004）数值不稳定，建议报告时同时给出利用率，或在后续版本给 `fairness_applicable` 加最小利用率阈值。
- 后续方向：轮询/负载感知均衡策略；云端排队模型现实化（有限容量 + M/G/1 或分片）；Lyapunov/RL 策略作为扩展。
