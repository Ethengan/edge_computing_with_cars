"""Phase 4 参数矩阵实验：负载矩阵（车辆数 × 到达率）+ 条件矩阵（云端/边缘条件）。

用法：
    python -m offloading.experiments generate --output scenarios/phase4
    python -m offloading.experiments run --seeds 0-9 --output results/phase4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import ScenarioConfig
from .scenario import generate_scenario

DEFAULT_SCENARIO_ROOT = "scenarios/phase4"

# 负载矩阵：车辆数 × 到达率（任务/车/s）
VEHICLE_COUNTS = (10, 20, 40)
ARRIVAL_RATES = (0.5, 1.0, 2.0)

# B 组条件矩阵：固定 20 车、到达率 1.0
_CONDITION_BASE = dict(
    seed=0,
    rows=3,
    cols=3,
    horizon_ticks=300,
    tick_seconds=0.1,
    vehicle_count=20,
    arrival_rate_per_vehicle_per_sec=1.0,
)


def phase4_configs() -> list[ScenarioConfig]:
    """返回 13 个 Phase 4 场景配置：9 个负载矩阵 + 4 个条件矩阵。"""
    configs: list[ScenarioConfig] = []
    for v in VEHICLE_COUNTS:
        for r in ARRIVAL_RATES:
            configs.append(
                ScenarioConfig(
                    name=f"v{v}_r{r:g}",
                    seed=0,
                    rows=3,
                    cols=3,
                    horizon_ticks=300,
                    tick_seconds=0.1,
                    vehicle_count=v,
                    arrival_rate_per_vehicle_per_sec=r,
                )
            )
    configs.append(ScenarioConfig(name="cloud_far", **_CONDITION_BASE, cloud_backhaul_delay_s=0.2))
    configs.append(
        ScenarioConfig(
            name="cloud_weak", **_CONDITION_BASE, cloud_backhaul_delay_s=0.1, cloud_compute_cycles_per_sec=2e9
        )
    )
    configs.append(ScenarioConfig(name="rsu_low", **_CONDITION_BASE, rsu_cpu_cores=2))
    configs.append(
        ScenarioConfig(
            name="cloud_weak_rsu_low",
            **_CONDITION_BASE,
            cloud_backhaul_delay_s=0.1,
            cloud_compute_cycles_per_sec=2e9,
            rsu_cpu_cores=2,
        )
    )
    return configs


def generate_matrix(output_root: str | Path = DEFAULT_SCENARIO_ROOT) -> dict[str, Path]:
    """生成 Phase 4 全部场景目录，返回 {场景名: 场景目录}。"""
    output_root = Path(output_root)
    dirs: dict[str, Path] = {}
    for cfg in phase4_configs():
        scenario_dir = output_root / cfg.name
        generate_scenario(cfg, scenario_dir)
        dirs[cfg.name] = scenario_dir
    return dirs


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 4 参数矩阵实验")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="仅生成场景")
    p_gen.add_argument("--output", default=DEFAULT_SCENARIO_ROOT, help="场景根目录")

    p_run = sub.add_parser("run", help="生成场景并批量评估")
    p_run.add_argument("--scenarios-dir", default=DEFAULT_SCENARIO_ROOT, help="场景根目录")
    p_run.add_argument("--policies", nargs="+", default=None, help="策略列表（默认全部已注册策略）")
    p_run.add_argument("--seeds", default="0-9", help="seed 列表，如 0-9")
    p_run.add_argument("--output", default="results/phase4", help="结果输出目录")
    p_run.add_argument("--save-logs", action="store_true", help="额外写逐 tick 日志")
    p_run.add_argument("--skip-existing", action="store_true", help="跳过已完成 (场景, 策略, seed)")
    args = parser.parse_args()

    if args.command == "generate":
        dirs = generate_matrix(args.output)
        print(f"已生成 {len(dirs)} 个场景到 {args.output}:")
        for name, path in dirs.items():
            print(f"  {name}: {path}")
        return

    from .evaluate import parse_seeds, run_batch
    from .policies import all_policy_names

    dirs = generate_matrix(args.scenarios_dir)
    paths = run_batch(
        scenarios=[str(p) for p in dirs.values()],
        policies=args.policies or all_policy_names(),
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
