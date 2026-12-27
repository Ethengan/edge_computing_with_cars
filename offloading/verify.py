"""Phase 1 校验：闭式解对比、超时判定、守恒、确定性、移动性约束。

运行: .venv/bin/python -m offloading.verify
"""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path

from .config import ScenarioConfig
from .policies.base import all_cloud, all_edge, all_local
from .runner import run_simulation
from .scenario import generate_scenario

SCRIPTED_TASK = {
    "arrival_tick": 1,
    "vehicle_id": 1,
    "type_name": "scripted",
    "cycles": 5e8,
    "input_bits": 5e5,
    "output_bits": 4e5,
    "deadline_s": 10.0,
}


def _single_task_config(**overrides) -> ScenarioConfig:
    cfg = ScenarioConfig(
        name="verify_single",
        seed=0,
        rows=1,
        cols=1,
        horizon_ticks=10,
        tick_seconds=0.1,
        vehicle_count=1,
        cell_time_ticks=100,
        base_station_wireless_delay_ms=5.0,
        wired_link_delay_ms=5.0,
        wired_bandwidth_mbps=100.0,
        wireless_uplink_bps=1e7,
        wireless_downlink_bps=2e7,
        rsu_cpu_cores=1,
        rsu_cycles_per_core_per_sec=2e9,
        rsu_max_power_w=265.0,
        rsu_static_power_percentage=0.6,
        cloud_compute_cycles_per_sec=1e10,
        cloud_backhaul_delay_s=0.05,
        vehicle_local_cycles_per_sec=1e9,
        local_energy_coefficient=2e-27,
        tx_power_w=0.5,
        arrival_rate_per_vehicle_per_sec=0.0,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def _approx(name: str, actual: float, expected: float, tol: float = 1e-6) -> None:
    if not math.isclose(actual, expected, rel_tol=0, abs_tol=tol):
        raise AssertionError(f"{name}: 期望 {expected:.6f}，实际 {actual:.6f}")
    print(f"  [OK] {name} = {actual:.6f} (期望 {expected:.6f})")


def check_closed_form() -> None:
    print("== 闭式解对比（单任务、无排队、1x1 网格、10 tick = 1.0 s）==")
    cfg = _single_task_config()
    dt = cfg.tick_seconds
    horizon_s = cfg.horizon_ticks * dt
    p_max = cfg.rsu_max_power_w
    p_static = p_max * cfg.rsu_static_power_percentage
    f_local = cfg.vehicle_local_cycles_per_sec
    cycles, s_in, s_out = 5e8, 5e5, 4e5

    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(cfg, tmp)

        # 1) 全本地: d = c / f_local; e_local = kappa * c * f^2; RSU 全时空闲
        res = run_simulation(tmp, all_local, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=Path(tmp) / "logs_local")
        s = res.summary
        _approx("local delay", s["avg_delay_s"], cycles / f_local)
        _approx("local local_energy", s["local_energy_j"], cfg.local_energy_coefficient * cycles * f_local**2)
        _approx("local tx_energy", s["tx_energy_j"], 0.0)
        _approx("local rsu_energy", s["rsu_energy_j"], p_static * horizon_s)

        # 2) 全边缘: d = s_in/r_up + c/F + s_out/r_down; RSU 忙 0.25 s
        res = run_simulation(tmp, all_edge, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=Path(tmp) / "logs_edge")
        s = res.summary
        upload = s_in / cfg.wireless_uplink_bps
        compute = cycles / cfg.rsu_capacity_cycles_per_sec
        download = s_out / cfg.wireless_downlink_bps
        _approx("edge delay", s["avg_delay_s"], upload + compute + download)
        _approx("edge tx_energy", s["tx_energy_j"], cfg.tx_power_w * upload)
        _approx("edge rsu_energy", s["rsu_energy_j"], compute * p_max + (horizon_s - compute) * p_static)
        _approx("edge local_energy", s["local_energy_j"], 0.0)

        # 3) 全云端: d = upload + backhaul + c/f_cloud + backhaul + download; RSU 恒空闲
        res = run_simulation(tmp, all_cloud, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=Path(tmp) / "logs_cloud")
        s = res.summary
        cloud_compute = cycles / cfg.cloud_compute_cycles_per_sec
        _approx(
            "cloud delay",
            s["avg_delay_s"],
            upload + cfg.cloud_backhaul_delay_s + cloud_compute + cfg.cloud_backhaul_delay_s + download,
        )
        _approx("cloud rsu_energy (idle)", s["rsu_energy_j"], p_static * horizon_s)
        _approx("cloud tx_energy", s["tx_energy_j"], cfg.tx_power_w * upload)


def check_timeout() -> None:
    print("== 超时判定 ==")
    cfg = _single_task_config()
    task = dict(SCRIPTED_TASK, deadline_s=0.1)  # 本地耗时 0.5 s > 0.1 s
    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(cfg, tmp)
        res = run_simulation(tmp, all_local, seed=0, scripted_tasks=[task], logs_directory=Path(tmp) / "logs")
        s = res.summary
        assert s["tasks_timed_out"] == 1, s
        assert res.tasks[0]["timed_out"] is True
        print(f"  [OK] 本地任务 delay={s['avg_delay_s']:.2f}s > deadline=0.1s → 标记超时")


def check_conservation_and_determinism() -> None:
    print("== 守恒 + 确定性 ==")
    cfg = ScenarioConfig(name="verify_poisson", seed=1, rows=2, cols=2, horizon_ticks=100, vehicle_count=3,
                         arrival_rate_per_vehicle_per_sec=2.0)
    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(cfg, tmp)
        r1 = run_simulation(tmp, all_edge, seed=7, logs_directory=Path(tmp) / "a")
        r2 = run_simulation(tmp, all_edge, seed=7, logs_directory=Path(tmp) / "b")
        r3 = run_simulation(tmp, all_edge, seed=8, logs_directory=Path(tmp) / "c")

        s = r1.summary
        assert s["tasks_arrived"] == s["tasks_completed"] + s["tasks_unfinished"], s
        assert s["tasks_arrived"] > 0, "泊松到达应有任务生成"
        print(f"  [OK] 守恒: arrived={s['tasks_arrived']} = completed={s['tasks_completed']} + unfinished={s['tasks_unfinished']}")

        assert r1.summary == r2.summary, "同 seed 两次运行 summary 应完全一致"
        assert [t["delay_s"] for t in r1.tasks] == [t["delay_s"] for t in r2.tasks], "同 seed 任务时延应完全一致"
        print("  [OK] 确定性: seed=7 两次运行结果完全一致")

        assert r1.summary["tasks_arrived"] != r3.summary["tasks_arrived"] or r1.tasks != r3.tasks, "不同 seed 应产生不同任务流"
        print(f"  [OK] 不同 seed 产生不同任务流: seed7 arrived={r1.summary['tasks_arrived']}, seed8 arrived={r3.summary['tasks_arrived']}")


def check_mobility_constraint() -> None:
    print("== 移动性约束 ==")
    cfg = _single_task_config(rows=1, cols=2, horizon_ticks=10)
    with tempfile.TemporaryDirectory() as tmp:
        dataset_path, _ = generate_scenario(cfg, tmp)
        start = json.loads(Path(dataset_path).read_text(encoding="utf-8"))["User"][0]["attributes"]["coordinates"]
        start_bs = start[1] * cfg.cols + start[0] + 1
        illegal_rsu = 3 - start_bs  # 两节点场景下另一台 RSU

        def illegal_policy(state: dict) -> dict:
            return {t["id"]: {"place": "edge", "rsu_id": illegal_rsu} for t in state["new_tasks"]}

        try:
            run_simulation(tmp, illegal_policy, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=Path(tmp) / "logs")
        except ValueError as exc:
            print(f"  [OK] 非法决策被拒绝: {exc}")
            return
        raise AssertionError("卸载到非关联 RSU 应抛出 ValueError")


def main() -> None:
    check_closed_form()
    check_timeout()
    check_conservation_and_determinism()
    check_mobility_constraint()
    print("\nPhase 1 全部校验通过。")


if __name__ == "__main__":
    main()
