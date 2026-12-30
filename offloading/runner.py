"""仿真运行入口：加载场景 → 挂策略 → 跑 EdgeSimPy Simulator → 返回结果。"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from edge_sim_py import Simulator

from .agents import OffloadingWorld
from .config import ScenarioConfig
from .scenario import load_scenario
from .scheduler import OffloadingScheduler


@dataclass
class RunResult:
    policy_name: str
    seed: int
    summary: dict
    tasks: list[dict] = field(default_factory=list)
    ticks: list[dict] = field(default_factory=list)
    logs_directory: str = ""
    scenario_dir: str = ""


def run_simulation(
    scenario_dir: str | Path,
    policy,
    seed: int = 0,
    policy_name: str | None = None,
    logs_directory: str | Path | None = None,
    scripted_tasks: list[dict] | None = None,
    config_override: ScenarioConfig | None = None,
    save_logs: bool = True,
) -> RunResult:
    scenario_dir = Path(scenario_dir)
    dataset_path, config = load_scenario(scenario_dir)
    if config_override is not None:
        config = config_override
    policy_name = policy_name or getattr(policy, "__name__", "custom")
    logs_dir = Path(logs_directory) if logs_directory else scenario_dir / "logs" / f"{policy_name}_seed{seed}"

    random.seed(seed)
    simulator = Simulator(
        stopping_criterion=lambda model: model.schedule.steps >= config.horizon_ticks,
        resource_management_algorithm=lambda parameters: None,  # 初始化后替换为 world.on_tick
        scheduler=OffloadingScheduler,
        tick_duration=config.tick_seconds,
        tick_unit="seconds",
        dump_interval=config.horizon_ticks + 1 if save_logs else float("inf"),  # > 总步数，避免日志被分块覆盖
        logs_directory=str(logs_dir),
    )
    if not save_logs:
        simulator.monitor = lambda: None  # 批量实验跳过逐 tick 日志收集与落盘
    simulator.random.seed(seed)
    simulator.initialize(input_file=str(dataset_path))

    world = OffloadingWorld(
        simulator=simulator,
        config=config,
        policy_fn=policy,
        seed=seed,
        scripted_tasks=scripted_tasks,
        policy_name=policy_name,
    )
    simulator.world = world
    simulator.initialize_agent(agent=world)  # 注册进 schedule，使 monitor() 记录其 collect()
    simulator.resource_management_algorithm = world.on_tick

    simulator.run_model()

    return RunResult(
        policy_name=policy_name,
        seed=seed,
        summary=world.summary(),
        tasks=world.task_records(),
        ticks=world.tick_records,
        logs_directory=str(logs_dir),
        scenario_dir=str(scenario_dir),
    )


def main() -> None:
    from .policies import all_policy_names, resolve_policy

    parser = argparse.ArgumentParser(description="运行任务卸载仿真")
    parser.add_argument("--scenario", default="scenarios/demo", help="场景目录")
    parser.add_argument("--policy", default="all_edge", choices=all_policy_names())
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--logs-dir", default=None)
    parser.add_argument("--no-logs", action="store_true", help="不写 EdgeSimPy 逐 tick 日志")
    args = parser.parse_args()

    _, config = load_scenario(args.scenario)
    result = run_simulation(
        args.scenario,
        resolve_policy(args.policy, config),
        seed=args.seed,
        policy_name=args.policy,
        logs_directory=args.logs_dir,
        save_logs=not args.no_logs,
    )
    print(json.dumps(result.summary, ensure_ascii=False, indent=2))
    print(f"日志目录: {result.logs_directory}")


if __name__ == "__main__":
    main()
