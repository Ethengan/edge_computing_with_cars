"""Phase 2 指标与统计：按任务类型分解、跨 seed 聚合、配对 Wilcoxon 符号秩检验。

约定：
- 公平指标（CV / Jain）在全部 RSU 平均利用率为 0 时「不适用」，记为 NaN，并输出 fairness_applicable=False；
- 聚合时忽略 NaN（按有效样本数 n 计算 mean / std(ddof=1) / median / q1 / q3 / IQR，分位数线性插值）；
- Wilcoxon：零差值丢弃（同 scipy 默认 zero_method="wilcox"）；无并列且 n<=15 用精确分布，否则正态近似 + 连续性校正 + 并列校正。
"""

from __future__ import annotations

import math
from collections import defaultdict
from statistics import NormalDist

import numpy as np

ID_COLUMNS = ("scenario", "policy", "seed")

RUN_METRIC_KEYS = (
    "ticks",
    "sim_time_s",
    "tasks_arrived",
    "tasks_completed",
    "tasks_timed_out",
    "tasks_unfinished",
    "avg_delay_s",
    "p95_delay_s",
    "timeout_rate",
    "completion_rate",
    "rsu_energy_j",
    "local_energy_j",
    "tx_energy_j",
    "total_energy_j",
    "rsu_avg_utilization",
    "rsu_utilization_cv",
    "jain_fairness_index",
)

# 默认做配对检验的指标
KEY_METRICS = (
    "avg_delay_s",
    "p95_delay_s",
    "timeout_rate",
    "completion_rate",
    "total_energy_j",
    "rsu_energy_j",
    "local_energy_j",
    "tx_energy_j",
    "rsu_avg_utilization",
    "rsu_utilization_cv",
    "jain_fairness_index",
    "energy_per_completed_task_j",
)

NAN = float("nan")


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)]


def per_type_metrics(tasks: list[dict]) -> dict[str, dict]:
    """按任务类型分解：counts、超时率、完成率、平均/P95 时延（时延仅基于已完成任务）。"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in tasks:
        groups[t["type"]].append(t)
    out: dict[str, dict] = {}
    for type_name in sorted(groups):
        ts = groups[type_name]
        arrived = len(ts)
        completed = sum(1 for t in ts if t["finished"])
        timed_out = sum(1 for t in ts if t["timed_out"])
        delays = [t["delay_s"] for t in ts if t["finished"] and t["delay_s"] is not None]
        out[type_name] = {
            "arrived": arrived,
            "completed": completed,
            "timed_out": timed_out,
            "timeout_rate": timed_out / arrived if arrived else 0.0,
            "completion_rate": completed / arrived if arrived else 0.0,
            "avg_delay_s": sum(delays) / len(delays) if delays else NAN,
            "p95_delay_s": _p95(delays) if delays else NAN,
        }
    return out


def run_metrics(summary: dict, tasks: list[dict]) -> dict:
    """把一次运行的 summary + 任务记录拍平成一行指标 dict。"""
    row: dict = {key: summary[key] for key in RUN_METRIC_KEYS if key in summary}

    completed = summary["tasks_completed"]
    row["energy_per_completed_task_j"] = summary["total_energy_j"] / completed if completed else NAN

    util_by_id = summary.get("rsu_avg_utilization_by_id", {})
    row["rsu_active_count"] = sum(1 for u in util_by_id.values() if u > 0)

    applicable = summary["rsu_avg_utilization"] > 0
    row["fairness_applicable"] = applicable
    if not applicable:
        # 无负载时 CV / Jain 无意义，记为 NaN（不适用）
        row["rsu_utilization_cv"] = NAN
        row["jain_fairness_index"] = NAN

    for type_name, m in per_type_metrics(tasks).items():
        for key, value in m.items():
            row[f"{type_name}.{key}"] = value
    return row


def _numeric_columns(rows: list[dict]) -> list[str]:
    cols: list[str] = []
    for row in rows:
        for key, value in row.items():
            if key in ID_COLUMNS or key in ("fairness_applicable",):
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool) and key not in cols:
                cols.append(key)
    return cols


def aggregate(rows: list[dict]) -> list[dict]:
    """按 (scenario, policy) 跨 seed 聚合 → 长表 [{scenario, policy, metric, n, mean, std, median, q1, q3, iqr}]。"""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["scenario"], row["policy"])].append(row)

    out: list[dict] = []
    for (scenario, policy), rs in groups.items():
        for metric in _numeric_columns(rs):
            vals = np.array([float(r[metric]) for r in rs if metric in r and not _is_nan(r[metric])], dtype=float)
            n = int(vals.size)
            if n == 0:
                stats = {"n": 0, "mean": NAN, "std": NAN, "median": NAN, "q1": NAN, "q3": NAN, "iqr": NAN}
            else:
                q1, median, q3 = (float(v) for v in np.percentile(vals, [25, 50, 75]))
                stats = {
                    "n": n,
                    "mean": float(vals.mean()),
                    "std": float(vals.std(ddof=1)) if n > 1 else NAN,
                    "median": median,
                    "q1": q1,
                    "q3": q3,
                    "iqr": q3 - q1,
                }
            out.append({"scenario": scenario, "policy": policy, "metric": metric, **stats})
    return out


def _is_nan(value) -> bool:
    return isinstance(value, float) and math.isnan(value)


# --------------------------------------------------------------------------- Wilcoxon
def wilcoxon_signed_rank(x: list[float], y: list[float]) -> tuple[float, float]:
    """配对 Wilcoxon 符号秩检验（双侧），返回 (T, p)。

    T = min(W+, W-)；丢弃零差值；若样本为空返回 (NaN, NaN)。
    无并列且 2 <= n <= 15 用精确分布；否则用正态近似（带连续性校正与并列校正）。
    """
    diffs = [a - b for a, b in zip(x, y) if not (math.isnan(a) or math.isnan(b)) and a != b]
    n = len(diffs)
    if n == 0:
        return NAN, NAN

    abs_d = [abs(d) for d in diffs]
    order = sorted(range(n), key=lambda i: abs_d[i])
    ranks = [0.0] * n
    tie_sizes: list[int] = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs_d[order[j + 1]] == abs_d[order[i]]:
            j += 1
        avg_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        if j > i:
            tie_sizes.append(j - i + 1)
        i = j + 1

    w_plus = sum(r for d, r in zip(diffs, ranks) if d > 0)
    w_minus = sum(r for d, r in zip(diffs, ranks) if d < 0)
    t_stat = min(w_plus, w_minus)
    total = n * (n + 1) / 2

    if not tie_sizes and n <= 15:
        # DP 统计秩和分布：dp[s] = 用若干秩凑出 s 的方案数
        dp = [0] * (int(total) + 1)
        dp[0] = 1
        for r in range(1, n + 1):
            for s in range(int(total), r - 1, -1):
                dp[s] += dp[s - r]
        tail = sum(dp[s] for s in range(0, int(t_stat) + 1))
        p = min(1.0, 2.0 * tail / (2**n))
        return float(t_stat), float(p)

    mean = n * (n + 1) / 4
    var = n * (n + 1) * (2 * n + 1) / 24
    if tie_sizes:
        var -= sum(t**3 - t for t in tie_sizes) / 48
    if var <= 0:
        return float(t_stat), NAN
    z = max(0.0, (mean - t_stat) - 0.5) / math.sqrt(var)
    p = min(1.0, 2.0 * NormalDist().cdf(-z))
    return float(t_stat), float(p)


def paired_tests(rows: list[dict], metrics: list[str] | tuple[str, ...] = KEY_METRICS) -> list[dict]:
    """同场景同 seed 下策略两两配对检验。

    输出长表: scenario, policy_a, policy_b, metric, n_pairs, mean_a, mean_b, stat, p_value
    policy_a < policy_b 按字典序；stat 为 T=min(W+, W-)。
    """
    # (scenario, metric) -> policy -> seed -> value
    values: dict[tuple[str, str], dict[str, dict[int, float]]] = defaultdict(lambda: defaultdict(dict))
    policies_by_scenario: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        scenarios_policies = policies_by_scenario[row["scenario"]]
        scenarios_policies.add(row["policy"])
        for metric in metrics:
            if metric in row:
                values[(row["scenario"], metric)][row["policy"]][int(row["seed"])] = row[metric]

    out: list[dict] = []
    for scenario in sorted(policies_by_scenario):
        policies = sorted(policies_by_scenario[scenario])
        for i, pa in enumerate(policies):
            for pb in policies[i + 1 :]:
                for metric in metrics:
                    by_policy = values.get((scenario, metric), {})
                    if pa not in by_policy or pb not in by_policy:
                        continue
                    common = sorted(set(by_policy[pa]) & set(by_policy[pb]))
                    pairs = [
                        (by_policy[pa][s], by_policy[pb][s])
                        for s in common
                        if not _is_nan(by_policy[pa][s]) and not _is_nan(by_policy[pb][s])
                    ]
                    xa = [a for a, _ in pairs]
                    xb = [b for _, b in pairs]
                    stat, p_value = wilcoxon_signed_rank(xa, xb)
                    out.append(
                        {
                            "scenario": scenario,
                            "policy_a": pa,
                            "policy_b": pb,
                            "metric": metric,
                            "n_pairs": len(pairs),
                            "mean_a": float(sum(xa) / len(xa)) if xa else NAN,
                            "mean_b": float(sum(xb) / len(xb)) if xb else NAN,
                            "stat": stat,
                            "p_value": p_value,
                        }
                    )
    return out
