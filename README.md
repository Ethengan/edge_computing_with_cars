# 面向车联网的边缘计算任务卸载仿真

基于 EdgeSimPy v1.1.0 的车-路-云协同任务卸载仿真平台与策略评估框架：每个任务可选择在**本地（车辆）/ 路侧边缘节点（RSU）/ 云端**执行，支持车辆移动性约束、RSU 处理器共享、时延/能耗/均衡多指标统计、多策略批量对比与统计检验。

## 快速开始

环境：`.venv/`（Python 3.14.0，EdgeSimPy 1.1.0，pandas，numpy，matplotlib）

```bash
# 1. 全部校验（Phase 1–4）
.venv/bin/python -m offloading.verify

# 2. 单次运行（演示场景）
.venv/bin/python -m offloading.runner --scenario scenarios/demo --policy greedy_latency --seed 0 --no-logs

# 3. 批量评估（多策略 × 多 seed）
.venv/bin/python -m offloading.evaluate --scenarios scenarios/demo \
  --policies all_local all_edge all_cloud random fifo_first_fit greedy_latency greedy_weighted greedy_energy \
  --seeds 0-9 --output results/phase3_demo

# 4. Phase 4 参数矩阵（生成 13 个场景 + 1040 次运行，约 3.5 分钟）
.venv/bin/python -m offloading.experiments generate --output scenarios/phase4
.venv/bin/python -m offloading.experiments run --seeds 0-9 --output results/phase4

# 5. 生成论文图表（读取 results/phase4/summary.csv → docs/figures/）
.venv/bin/python -m offloading.plots
```

## 目录结构

```
.
├── offloading/                 # 核心代码
│   ├── config.py               # 场景配置 ScenarioConfig / 任务类型 TaskType（JSON 序列化）
│   ├── scenario.py             # 场景生成器（网格路网、车辆轨迹、任务流参数）→ dataset.json + scenario_config.json
│   ├── agents.py               # 任务层核心：OffloadingWorld（任务到达、决策校验、连续时间推进、能耗与指标统计）
│   ├── scheduler.py            # OffloadingScheduler（每 tick 驱动自定义 agent 与任务层）
│   ├── runner.py               # run_simulation()：加载场景 → 挂策略 → 运行 → RunResult
│   ├── policies/               # 卸载策略（通过 __init__.py 注册）
│   │   ├── __init__.py         # POLICIES / POLICY_FACTORIES / resolve_policy / all_policy_names
│   │   ├── base.py             # 基线：all_local / all_edge / all_cloud
│   │   ├── baselines.py        # 基线：random / fifo_first_fit（任务级 FIFO 首次适配 + 队列阈值溢出）
│   │   └── heuristics.py       # 启发式：greedy_latency(α=1) / greedy_weighted(α=0.5) / greedy_energy(α=0)
│   ├── metrics.py              # 指标层：类型分解、run 级指标、跨 seed 聚合、Wilcoxon 配对检验
│   ├── evaluate.py             # 批量实验：多策略 × 多场景 × 多 seed → metrics/tasks/summary/wilcoxon CSV
│   ├── experiments.py          # Phase 4 参数矩阵定义、场景生成与批量运行 CLI
│   ├── plots.py                # 论文图表生成（matplotlib → docs/figures/*.png）
│   └── verify.py               # 校验脚本：Phase 1–4 全部正确性检查
├── scenarios/                  # 场景目录（dataset.json + scenario_config.json）
│   ├── demo/                   # 演示场景（3×3、6 车、30 s）
│   └── phase4/                 # 13 个 Phase 4 矩阵场景（负载 9 + 条件 4）
├── docs/                       # 文档与报告
│   ├── modeling.md             # 建模说明与各阶段实现约定（§1–§13）
│   ├── phase1_handoff.md       # Phase 1 → Phase 2 交接摘要
│   ├── phase1_report.md        # Phase 1 报告（校验 + 演示场景三基线）
│   ├── phase2_report.md        # Phase 2 报告（评估框架 + 3 策略 × 10 seed）
│   ├── phase3_report.md        # Phase 3 报告（FIFO/随机/贪心策略对比）
│   ├── phase4_report.md        # Phase 4 报告（13 场景参数矩阵 + 结论与推荐策略）
│   ├── thesis_outline.md       # 毕业论文提纲（各章素材映射）
│   └── figures/                # 论文图表 PNG（fig1–fig5）
└── results/                    # 批量实验输出（本地生成，不纳入 git）
```

## 实验输出说明（`results/<name>/`）

| 文件 | 说明 |
|---|---|
| `metrics.csv` | 每行 = scenario × policy × seed：run 级指标 + 派生指标 + `<type>.<metric>` 类型分解 |
| `tasks.csv` | 全部任务明细（含 scenario/policy/seed 列） |
| `summary.csv` | 长表聚合：scenario, policy, metric, n, mean, std, median, q1, q3, iqr |
| `wilcoxon.csv` | 同场景同 seed 配对 Wilcoxon：policy_a, policy_b, metric, n_pairs, mean_a/b, stat, p_value |
| `run_config.json` | 本次实验参数快照 |

字段定义与口径约定见 `docs/modeling.md` §11。

## 核心约定

- **策略接口**：`policy(state) -> {task_id: {"place": "local|edge|cloud", "rsu_id": int|None}}`，只看当前状态，不得预知未来；`edge` 只能卸载到车辆当前关联 RSU
- **时间语义**：tick k 区间 `[(k-1)dt, k*dt]`，`dt = 0.1 s`，任务在区间起点到达
- **能耗边界**：RSU（线性功率模型，含静态功耗）+ 本地 `κ·c·f²` + 上行发射 `P_tx·t_upload`；云端与交换机不计
- **指标口径**：`timeout_rate = tasks_timed_out / tasks_arrived`；`avg_delay/p95` 基于已完成任务；`arrived = completed + unfinished`；无 RSU 负载时 CV/Jain 记为 NaN（不适用）
- **可复现**：同 seed 确定性；策略若使用随机数自带 seed，工厂策略每次运行新建实例
- **日志**：`save_logs=False`（批量默认）跳过逐 tick msgpack 日志

## 文档阅读顺序

`modeling.md`（建模与约定）→ `phase1_report.md` → `phase2_report.md` → `phase3_report.md` → `phase4_report.md` → `thesis_outline.md`
