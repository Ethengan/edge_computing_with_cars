# Phase 2 报告：指标与评估框架

> 日期：2026-12-28　环境：`.venv`（Python 3.14.0，EdgeSimPy 1.1.0，pandas 3.1.2，numpy 2.5.5）
> 约定与字段定义见 `docs/modeling.md` §11。

## 1. 阶段目标

把 Phase 1 的单次运行能力扩展为可复用的批量评估流程：

- 多策略 × 多场景 × K 个 seed 批量运行（公共随机数）；
- 任务明细与指标统一落盘：`metrics.csv` / `tasks.csv` / `summary.csv` / `wilcoxon.csv` / `run_config.json`；
- 按任务类型分解指标；
- 固定仿真时长 T、K 个 seed、配对 Wilcoxon 显著性检验；
- 日志量控制（批量运行默认不写逐 tick msgpack 日志）；
- 明确空负载时公平指标（CV / Jain）的「不适用」口径。

## 2. 实现内容

| 文件 | 变更 |
|---|---|
| `offloading/metrics.py`（新增） | `per_type_metrics` / `run_metrics` / `aggregate` / `wilcoxon_signed_rank` / `paired_tests` |
| `offloading/evaluate.py`（新增） | 批量实验 CLI：`python -m offloading.evaluate`，支持多场景、多策略、seed 列表、`--save-logs`、`--skip-existing` |
| `offloading/runner.py`（修改） | `run_simulation(..., save_logs=True)`；CLI `--no-logs` |
| `offloading/verify.py`（修改） | 追加 Phase 2 校验（类型分解、公平口径、聚合、Wilcoxon、日志开关、批量落盘） |
| `docs/modeling.md`（修改） | 新增 §11 Phase 2 实现约定；清理已删除的 `FIFO/` 引用 |
| `.gitignore`（修改） | 忽略 `results/`、`scenarios/*/logs/` |

### 输出文件一览（`results/<name>/`）

| 文件 | 本次规模 | 说明 |
|---|---|---|
| `metrics.csv` | 30 行 × 44 列，13.8 KB | 每行 = scenario × policy × seed；run 级指标 + 派生指标 + 3 类任务的 `<type>.<metric>` 分解 |
| `tasks.csv` | 5433 行 × 19 列，914 KB | 全部任务明细（含 scenario / policy / seed） |
| `summary.csv` | 13.3 KB | 长表：scenario, policy, metric, n, mean, std, median, q1, q3, iqr |
| `wilcoxon.csv` | 3.1 KB | 策略两两配对检验：n_pairs, mean_a, mean_b, stat, p_value |
| `run_config.json` | 311 B | 实验参数快照（时间、场景、策略、seed、日志开关） |

## 3. 校验结果（`python -m offloading.verify`）

Phase 1 全部检查继续通过；新增 Phase 2 检查全部 [OK]：

| 检查项 | 结果 |
|---|---|
| 类型分解守恒 | 3 类任务 arrived / completed / timed_out 之和 = 总数 |
| 类型平均时延 | 与任务明细手算一致 |
| 公平指标口径 | `all_local`：`fairness_applicable=False`，CV/Jain 为 NaN，`rsu_active_count=0`；`all_edge`：正常计算且 Jain ∈ (0,1] |
| 聚合 | 已知样本 mean=2.5、std(ddof=1)=1.290994、median=2.5、Q1=1.75、Q3=3.25、IQR=1.5；NaN 被忽略、n 按有效样本计 |
| Wilcoxon | n=5 全正 → p=0.0625；n=6 → 0.03125；零差值丢弃后 n=4 → 0.125；全零 → NaN；n=20 正态近似与闭式公式一致 |
| 日志开关 | `save_logs=False` 不创建日志目录；`save_logs=True` 正常写出 msgpack |
| 批量落盘 | 2 策略 × 2 seed 生成 4 行 metrics、36 行 tasks、summary/wilcoxon 完整；`skip_existing` 重跑不产生重复行 |

## 4. 演示场景批量实验

- 场景：`scenarios/demo`（3×3 网格、6 车、30 s = 300 tick、到达率 1.0 任务/车/s）
- 策略：`all_local` / `all_edge` / `all_cloud`
- seed：0–9（公共随机数，30 次运行总耗时约 1.0 s，不写逐 tick 日志）

命令：
```
.venv/bin/python -m offloading.evaluate --scenarios scenarios/demo \
  --policies all_local all_edge all_cloud --seeds 0-9 --output results/phase2_demo
```

### 4.1 各策略汇总（10 seed：mean ± std，median [IQR]）

| 指标 | all_local | all_edge | all_cloud |
|---|---|---|---|
| 平均时延 (s) | 3.906 ± 0.440，3.913 [0.778] | 0.512 ± 0.018，0.520 [0.029] | 0.229 ± 0.007，0.228 [0.007] |
| P95 时延 (s) | 11.28 ± 1.39，10.98 [2.05] | 1.173 ± 0.077，1.162 [0.135] | 0.398 ± 0.008，0.399 [0.011] |
| 超时率 | 0.887 ± 0.029，0.883 [0.027] | 0.231 ± 0.045，0.225 [0.064] | 0.000 ± 0.000 |
| 完成率 | 0.789 ± 0.074，0.795 [0.075] | 0.985 ± 0.006，0.984 [0.008] | 0.995 ± 0.004，0.995 [0.005] |
| 总能耗 (J) | 42968.54 ± 1.61，42969.02 [2.37] | 47795.49 ± 462.35，47866.95 [480.99] | 42937.84 ± 0.99，42937.92 [1.39] |
| ├ RSU 能耗 (J) | 42930.00 ± 0 | 47787.65 ± 461.73 | 42930.00 ± 0 |
| ├ 本地能耗 (J) | 38.54 ± 1.61 | 0 | 0 |
| └ 发射能耗 (J) | 0 | 7.84 ± 0.99 | 7.84 ± 0.99 |
| RSU 平均利用率 | 0 | 0.1697 ± 0.0161 | 0 |
| 利用率 CV | 不适用 (NaN) | 0.650 ± 0.068 | 不适用 (NaN) |
| Jain 公平指数 | 不适用 (NaN) | 0.703 ± 0.043 | 不适用 (NaN) |
| 单完成任务能耗 (J/任务) | 303.50 ± 20.87 | 269.15 ± 18.48 | 239.55 ± 18.72 |

共 10 seed 任务总数：compute_heavy 679、data_heavy 581、latency_sensitive 551，合计 1811（每 seed 约 181 个）。

### 4.2 按任务类型分解（10 seed 均值 ± std）

| 任务类型 | 指标 | all_local | all_edge | all_cloud |
|---|---|---|---|---|
| compute_heavy | 超时率 | 0.955 ± 0.023 | 0.119 ± 0.051 | 0 |
| compute_heavy | 平均时延 (s) | 7.188 ± 1.131 | 0.769 ± 0.033 | 0.193 ± 0.004 |
| data_heavy | 超时率 | 0.705 ± 0.079 | 0.009 ± 0.012 | 0 |
| data_heavy | 平均时延 (s) | 1.982 ± 0.252 | 0.380 ± 0.031 | 0.330 ± 0.006 |
| latency_sensitive | 超时率 | 0.992 ± 0.013 | 0.603 ± 0.041 | 0 |
| latency_sensitive | 平均时延 (s) | 3.223 ± 0.487 | 0.342 ± 0.027 | 0.169 ± 0.002 |

解读：
- `all_edge` 的超时主要来自 **latency_sensitive（60.3%）** 与 **compute_heavy（11.9%）**；`data_heavy` 几乎不超时（上行传输仅 0.1–0.3 s，但计算量小、deadline 宽松）。
- 云端在给定参数下（2e10 cycles/s、无限容量、理想回程）全面占优，作为「理想化强基线」；边缘相对本地的优势体现在时延与时延敏感类超时。

### 4.3 配对 Wilcoxon 检验（同场景同 seed，n_pairs=10，双侧）

| 对比 (a vs b) | avg_delay_s | timeout_rate | total_energy_j |
|---|---|---|---|
| all_cloud vs all_edge | T=0, p=0.00195 | T=0, p=0.00195 | T=0, p=0.00195 |
| all_cloud vs all_local | T=0, p=0.00195 | T=0, p=0.00195 | T=0, p=0.00195 |
| all_edge vs all_local | T=0, p=0.00195 | T=0, p=0.00195 | T=0, p=0.00195 |

- n=10 时精确分布的最小双侧 p = 2/2¹⁰ = 0.00195，三组对比在所有 10 个 seed 上方向完全一致，达到该样本量下的显著性下限。
- CV / Jain 仅 `all_edge` 适用，无法配对（n_pairs=0，p=NaN）；`all_cloud` vs `all_local` 的 `rsu_avg_utilization` 全为 0，差值为零被丢弃 → p=NaN（正确）。
- 注意：`energy_per_completed_task_j` 含 RSU 静态功耗，云端约 240 J/任务（≈ 0.23 s 期间 9 台 RSU 静态功耗），不代表计算能效优势。

## 5. 日志量控制效果

| 模式 | 单 run 体积 | 30 runs 估算 |
|---|---|---|
| `--save-logs`（EdgeServer / NetworkSwitch / User / OffloadingWorld msgpack） | 约 1.3 MB | 约 39 MB |
| 默认（`save_logs=False`，monitor 置空） | 0 | 0（批量输出合计约 0.94 MB） |

`save_logs=False` 同时跳过每 tick 的全部 agent `collect()` 与 msgpack 序列化；`run_simulation` / `runner --no-logs` 也可单独使用。

## 6. 口径说明与已知局限

- **公平指标不适用**：RSU 全时空闲（`rsu_avg_utilization = 0`）时 CV / Jain 无意义，统一记 NaN + `fairness_applicable=False`；Phase 1 `summary()` 原字段保持 0.0，新旧并存。
- **P95 时延**：与 Phase 1 一致取排序后第 `ceil(0.95·n)-1` 个（已完成任务）；无完成任务时类型分解为 NaN、run 级为 0。
- **单完成任务能耗**：`total_energy_j / tasks_completed`，含 RSU 静态功耗，解读需结合能耗分项。
- **Wilcoxon 实现**：自实现（无 scipy 依赖）；零差值丢弃；无并列且 n≤15 用精确分布，n>15 或存在并列时用正态近似（连续性校正 + 并列校正），`stat = min(W+, W-)`。
- **配对样本**：按 (scenario, policy 对, metric) 取 seed 交集；任一侧为 NaN 的配对剔除。
- 多场景批量（`--scenarios a b`）已支持，尚未生成场景矩阵（Phase 4）。
- 任务级 FIFO / 贪心策略尚未实现（Phase 3）。

## 7. 阶段结论

Phase 2 评估框架已就绪：批量运行、全指标落盘（含任务明细）、类型分解、跨 seed 聚合、配对 Wilcoxon、日志开关均可复用并通过校验。演示场景 3 策略 × 10 seed 结果与 Phase 1 单 seed 结论一致（`all_local` 时延/超时最高、`all_edge` 居中且存在 RSU 负载不均 CV≈0.65、`all_cloud` 为理想化强基线），可直接用于 Phase 3 策略对比。
