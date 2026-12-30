"""Phase 2 批量实验入口：多策略 × 多场景 × K 个 seed → metrics/tasks/summary/wilcoxon CSV。

用法示例:
    .venv/bin/python -m offloading.evaluate --scenarios scenarios/demo \
        --policies all_local all_edge all_cloud --seeds 0-9 --output results/phase2_demo
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .metrics import KEY_METRICS, aggregate, paired_tests, run_metrics
from .policies import all_policy_names, resolve_policy
from .runner import run_simulation
from .scenario import load_scenario


def parse_seeds(spec: str) -> list[int]:
    """解析 seed 列表: "0-9"、"0,2,5"、"0-3,7"。"""
    seeds: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
            if lo > hi:
                raise ValueError(f"seed 范围非法: {part}")
            seeds.extend(range(lo, hi + 1))
        else:
            seeds.append(int(part))
    if not seeds:
        raise ValueError(f"未解析出任何 seed: {spec!r}")
    return sorted(set(seeds))


def _ordered_columns(rows: list[dict], leading: tuple[str, ...]) -> list[str]:
    cols = list(leading)
    for row in rows:
        for key in row:
            if key not in cols:
                cols.append(key)
    return cols


def _write_csv(rows: list[dict], path: Path, leading: tuple[str, ...]) -> None:
    cols = _ordered_columns(rows, leading)
    df = pd.DataFrame(rows)
    df = df.reindex(columns=cols)
    df.to_csv(path, index=False, encoding="utf-8")


def run_batch(
    scenarios: list[str],
    policies: list[str],
    seeds: list[int],
    output_dir: str | Path,
    save_logs: bool = False,
    skip_existing: bool = False,
    verbose: bool = True,
) -> dict[str, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = output_dir / "metrics.csv"
    tasks_path = output_dir / "tasks.csv"

    done_keys: set[tuple[str, str, int]] = set()
    metric_rows: list[dict] = []
    task_rows: list[dict] = []
    if skip_existing and metrics_path.exists():
        old = pd.read_csv(metrics_path)
        for _, r in old.iterrows():
            done_keys.add((str(r["scenario"]), str(r["policy"]), int(r["seed"])))
        metric_rows = old.to_dict("records")
        if tasks_path.exists():
            task_rows = pd.read_csv(tasks_path).to_dict("records")

    total = len(scenarios) * len(policies) * len(seeds)
    idx = 0
    for scenario in scenarios:
        scenario_name = Path(scenario).name
        _, config = load_scenario(scenario)
        for policy_name in policies:
            for seed in seeds:
                idx += 1
                key = (scenario_name, policy_name, seed)
                if key in done_keys:
                    if verbose:
                        print(f"[{idx}/{total}] 跳过已完成: {scenario_name} {policy_name} seed={seed}")
                    continue
                logs_dir = output_dir / "logs" / f"{scenario_name}_{policy_name}_seed{seed}" if save_logs else None
                result = run_simulation(
                    scenario,
                    resolve_policy(policy_name, config),
                    seed=seed,
                    policy_name=policy_name,
                    logs_directory=logs_dir,
                    save_logs=save_logs,
                )
                row = {"scenario": scenario_name, "policy": policy_name, "seed": seed}
                row.update(run_metrics(result.summary, result.tasks))
                metric_rows.append(row)
                for rec in result.tasks:
                    task_rows.append({"scenario": scenario_name, "policy": policy_name, "seed": seed, **rec})
                if verbose:
                    print(
                        f"[{idx}/{total}] {scenario_name} {policy_name} seed={seed} "
                        f"arrived={row['tasks_arrived']} completed={row['tasks_completed']} "
                        f"avg_delay={row['avg_delay_s']:.4f}s timeout_rate={row['timeout_rate']:.3f}"
                    )

    metric_rows.sort(key=lambda r: (r["scenario"], r["policy"], int(r["seed"])))
    task_rows.sort(key=lambda r: (r["scenario"], r["policy"], int(r["seed"]), int(r["id"])))

    _write_csv(metric_rows, metrics_path, ("scenario", "policy", "seed"))
    _write_csv(task_rows, tasks_path, ("scenario", "policy", "seed"))

    summary_rows = aggregate(metric_rows)
    summary_path = output_dir / "summary.csv"
    _write_csv(summary_rows, summary_path, ("scenario", "policy", "metric"))

    wilcoxon_rows = paired_tests(metric_rows, KEY_METRICS)
    wilcoxon_path = output_dir / "wilcoxon.csv"
    _write_csv(wilcoxon_rows, wilcoxon_path, ("scenario", "policy_a", "policy_b", "metric"))

    config = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scenarios": scenarios,
        "policies": policies,
        "seeds": seeds,
        "save_logs": save_logs,
        "n_runs": len(metric_rows),
        "n_task_rows": len(task_rows),
    }
    (output_dir / "run_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "metrics": metrics_path,
        "tasks": tasks_path,
        "summary": summary_path,
        "wilcoxon": wilcoxon_path,
        "run_config": output_dir / "run_config.json",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 2 批量实验")
    parser.add_argument("--scenarios", nargs="+", default=["scenarios/demo"], help="一个或多个场景目录")
    parser.add_argument("--policies", nargs="+", default=all_policy_names(), choices=all_policy_names())
    parser.add_argument("--seeds", default="0-9", help="seed 列表，如 0-9 或 0,2,5")
    parser.add_argument("--output", default="results/batch", help="输出目录")
    parser.add_argument("--save-logs", action="store_true", help="额外写 EdgeSimPy 逐 tick 日志到 <output>/logs/")
    parser.add_argument("--skip-existing", action="store_true", help="跳过 metrics.csv 中已完成的 (场景, 策略, seed)")
    args = parser.parse_args()

    paths = run_batch(
        scenarios=args.scenarios,
        policies=args.policies,
        seeds=parse_seeds(args.seeds),
        output_dir=args.output,
        save_logs=args.save_logs,
        skip_existing=args.skip_existing,
    )
    print("\n输出文件:")
    for name, path in paths.items():
        print(f"  {name}: {path}")


if __name__ == "__main__":
    sys.exit(main())
