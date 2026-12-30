"""Phase 1 校验：闭式解对比、超时判定、守恒、确定性、移动性约束。

运行: .venv/bin/python -m offloading.verify
"""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from statistics import NormalDist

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


def check_per_type_and_fairness() -> None:
    print("== Phase 2: 按任务类型分解 + 公平指标口径 ==")
    from .metrics import run_metrics

    cfg = ScenarioConfig(name="verify_p2", seed=1, rows=2, cols=2, horizon_ticks=100, vehicle_count=3,
                         arrival_rate_per_vehicle_per_sec=2.0)
    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(cfg, tmp)
        res_edge = run_simulation(tmp, all_edge, seed=7, logs_directory=Path(tmp) / "e", save_logs=False)
        row = run_metrics(res_edge.summary, res_edge.tasks)

        types = sorted({t["type"] for t in res_edge.tasks})
        assert sum(row[f"{t}.arrived"] for t in types) == row["tasks_arrived"]
        assert sum(row[f"{t}.completed"] for t in types) == row["tasks_completed"]
        assert sum(row[f"{t}.timed_out"] for t in types) == row["tasks_timed_out"]
        print(f"  [OK] 类型分解守恒: {len(types)} 类任务 arrived/completed/timed_out 之和与总数一致")

        for t in types:
            delays = [r["delay_s"] for r in res_edge.tasks if r["type"] == t and r["finished"]]
            expected = sum(delays) / len(delays)
            assert math.isclose(row[f"{t}.avg_delay_s"], expected, abs_tol=1e-9)
        print("  [OK] 各类型平均时延与任务明细手算一致")

        assert row["fairness_applicable"] is True and 0 < row["jain_fairness_index"] <= 1
        res_local = run_simulation(tmp, all_local, seed=7, logs_directory=Path(tmp) / "l", save_logs=False)
        row_local = run_metrics(res_local.summary, res_local.tasks)
        assert row_local["fairness_applicable"] is False
        assert math.isnan(row_local["rsu_utilization_cv"]) and math.isnan(row_local["jain_fairness_index"])
        assert row_local["rsu_active_count"] == 0
        print("  [OK] 无 RSU 负载时 fairness_applicable=False，CV/Jain 记为 NaN；有负载时正常计算")


def check_aggregation() -> None:
    print("== Phase 2: 跨 seed 聚合 ==")
    from .metrics import aggregate

    rows = [
        {"scenario": "s", "policy": "p", "seed": i, "metric_a": v, "flag_metric": float("nan") if i < 2 else 1.0}
        for i, v in enumerate([1.0, 2.0, 3.0, 4.0])
    ]
    agg = {(r["policy"], r["metric"]): r for r in aggregate(rows)}
    a = agg[("p", "metric_a")]
    _approx("aggregate mean", a["mean"], 2.5)
    _approx("aggregate std(ddof=1)", a["std"], math.sqrt(5 / 3))
    _approx("aggregate median", a["median"], 2.5)
    _approx("aggregate q1", a["q1"], 1.75)
    _approx("aggregate q3", a["q3"], 3.25)
    _approx("aggregate iqr", a["iqr"], 1.5)
    assert a["n"] == 4
    nan_metric = agg[("p", "flag_metric")]
    assert nan_metric["n"] == 2 and math.isclose(nan_metric["mean"], 1.0)
    print("  [OK] 聚合忽略 NaN，按有效样本计算 n / mean / std / median / IQR")


def check_wilcoxon() -> None:
    print("== Phase 2: Wilcoxon 配对检验 ==")
    from .metrics import wilcoxon_signed_rank

    stat, p = wilcoxon_signed_rank([1, 2, 3, 4, 5], [0, 0, 0, 0, 0])
    assert stat == 0 and math.isclose(p, 2 / 32), (stat, p)
    print(f"  [OK] n=5 全正差值: T={stat}, p={p:.6f} (精确解 0.0625)")

    stat, p = wilcoxon_signed_rank([1, 2, 3, 4, 5, 6], [0] * 6)
    assert stat == 0 and math.isclose(p, 2 / 64), (stat, p)
    print(f"  [OK] n=6 全正差值: T={stat}, p={p:.6f} (精确解 0.03125)")

    stat, p = wilcoxon_signed_rank([0, 1, 2, 3, 4], [0] * 5)
    assert stat == 0 and math.isclose(p, 2 / 16), (stat, p)
    print(f"  [OK] 零差值丢弃后 n=4: T={stat}, p={p:.6f} (精确解 0.125)")

    stat, p = wilcoxon_signed_rank([1, 2, 3], [1, 2, 3])
    assert math.isnan(stat) and math.isnan(p)
    print("  [OK] 全零差值返回 NaN")

    stat, p = wilcoxon_signed_rank(list(range(20, 0, -1)), [0] * 20)
    mean = 20 * 21 / 4
    z = (mean - 0.5) / math.sqrt(20 * 21 * 41 / 24)
    expected_p = 2 * NormalDist().cdf(-z)
    assert stat == 0 and math.isclose(p, expected_p, rel_tol=1e-12)
    print(f"  [OK] n=20 走正态近似: p={p:.6e} (期望 {expected_p:.6e})")


def check_log_switch() -> None:
    print("== Phase 2: 日志开关 ==")
    cfg = _single_task_config()
    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(cfg, tmp)
        logs_dir = Path(tmp) / "logs_off"
        run_simulation(tmp, all_local, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=logs_dir, save_logs=False)
        assert not logs_dir.exists(), "save_logs=False 时不应创建日志目录"
        print("  [OK] save_logs=False 不生成日志目录")

        logs_on = Path(tmp) / "logs_on"
        run_simulation(tmp, all_local, seed=0, scripted_tasks=[SCRIPTED_TASK], logs_directory=logs_on, save_logs=True)
        assert (logs_on / "OffloadingWorld.msgpack").exists(), "save_logs=True 应写出 msgpack 日志"
        print("  [OK] save_logs=True 正常写出日志")


def check_batch_pipeline() -> None:
    print("== Phase 2: 批量实验落盘 ==")
    import pandas as pd

    from .evaluate import parse_seeds, run_batch

    assert parse_seeds("0-2,5") == [0, 1, 2, 5]
    print("  [OK] seed 列表解析: 0-2,5 -> [0, 1, 2, 5]")

    cfg = ScenarioConfig(name="verify_batch", seed=1, rows=2, cols=2, horizon_ticks=50, vehicle_count=2,
                         arrival_rate_per_vehicle_per_sec=1.0)
    with tempfile.TemporaryDirectory() as tmp:
        scenario_dir = Path(tmp) / "sc"
        generate_scenario(cfg, scenario_dir)
        out = Path(tmp) / "res"
        paths = run_batch([str(scenario_dir)], ["all_local", "all_edge"], [0, 1], out, verbose=False)
        metrics = pd.read_csv(paths["metrics"])
        tasks = pd.read_csv(paths["tasks"])
        summary = pd.read_csv(paths["summary"])
        wilcoxon = pd.read_csv(paths["wilcoxon"])
        assert len(metrics) == 4, len(metrics)
        assert len(tasks) == int(metrics["tasks_arrived"].sum()), len(tasks)
        assert set(summary["policy"]) == {"all_local", "all_edge"}
        assert len(wilcoxon) > 0 and set(wilcoxon["metric"]) <= set(metrics.columns)
        assert not (out / "logs").exists(), "默认不写逐 tick 日志"
        print(f"  [OK] metrics={len(metrics)} 行, tasks={len(tasks)} 行, summary={len(summary)} 行, wilcoxon={len(wilcoxon)} 行")

        paths2 = run_batch([str(scenario_dir)], ["all_local", "all_edge"], [0, 1], out, skip_existing=True, verbose=False)
        assert len(pd.read_csv(paths2["metrics"])) == 4
        print("  [OK] skip_existing 重跑不产生重复行")


def _unit_state(task_specs: list[dict], rsu_queue: int = 0, capacity: float = 2e9,
                cloud_rate: float = 2e10, backhaul: float = 0.05, local_queue: int = 0) -> dict:
    return {
        "tick": 1,
        "time": 0.0,
        "tick_seconds": 0.1,
        "vehicles": {1: {"rsu_id": 1, "coordinates": None, "local_queue_len": local_queue}},
        "rsus": {1: {"capacity_cycles": capacity, "utilization": 0.0, "power_w": 159.0,
                     "queue_len": rsu_queue, "energy_used_j": 0.0}},
        "cloud": {"compute_rate_cycles_per_sec": cloud_rate, "backhaul_delay_s": backhaul, "queue_len": 0},
        "new_tasks": task_specs,
    }


def _unit_tasks(n: int, cycles: float = 1e8, s_in: float = 1e5, s_out: float = 1e5, deadline: float = 10.0) -> list[dict]:
    return [
        {"id": i, "vehicle_id": 1, "type": "unit", "cycles": cycles, "input_bits": s_in,
         "output_bits": s_out, "deadline_s": deadline, "arrival_time": 0.0}
        for i in range(1, n + 1)
    ]


def check_phase3_policies() -> None:
    print("== Phase 3: 基线/启发式策略 ==")
    from .policies import all_policy_names, resolve_policy
    from .policies.heuristics import make_greedy

    cfg = ScenarioConfig()

    # 1) FIFO 首次适配：阈值内走边缘、超载溢出云端、云端超 deadline 溢出本地
    fifo = resolve_policy("fifo_first_fit", cfg)
    dec = fifo(_unit_state(_unit_tasks(6)))
    places = [dec[i]["place"] for i in range(1, 7)]
    assert places == ["edge"] * 4 + ["cloud"] * 2, places
    assert all(dec[i]["rsu_id"] == 1 for i in range(1, 5))
    print("  [OK] FIFO: 队列空时前 4 个任务走边缘（=rsu_cpu_cores），第 5-6 个溢出到云端")

    dec = fifo(_unit_state(_unit_tasks(6, deadline=0.01)))
    assert [dec[i]["place"] for i in range(5, 7)] == ["local", "local"]
    print("  [OK] FIFO: 预估云端时延超过 deadline 时溢出到本地")

    dec = fifo(_unit_state(_unit_tasks(3), rsu_queue=3))
    assert dec[1]["place"] == "edge" and dec[2]["place"] == "cloud" and dec[3]["place"] == "cloud"
    print("  [OK] FIFO: RSU 已有 3 个并发任务时仅再接纳 1 个")

    # 2) 贪心：云端很慢时，时延优先选边缘；能耗优先选云端（仅上行发射能耗）；
    #    均衡策略因本地执行能耗远小于 RSU 边际能耗而选本地
    cloud_slow = _unit_state(_unit_tasks(1), cloud_rate=1e3)
    assert make_greedy(cfg, alpha=1.0)(cloud_slow)[1]["place"] == "edge"
    assert make_greedy(cfg, alpha=0.5)(cloud_slow)[1]["place"] == "local"
    assert make_greedy(cfg, alpha=0.0)(cloud_slow)[1]["place"] == "cloud"
    print("  [OK] 贪心: 云端慢时 latency→边缘、weighted→本地、energy→云端")

    cloud_fast = _unit_state(_unit_tasks(1, cycles=1e9))  # 计算量大：边缘 0.5 s > 云端回程+计算 0.165 s
    assert make_greedy(cfg, alpha=1.0)(cloud_fast)[1]["place"] == "cloud"
    print("  [OK] 贪心: 计算量大时 greedy_latency 选云端（抵消 0.1 s 回程时延）")

    # 3) 所有新策略在泊松场景下可跑通且决策合法（不抛异常）
    pcfg = ScenarioConfig(name="verify_p3", seed=1, rows=2, cols=2, horizon_ticks=50, vehicle_count=2,
                          arrival_rate_per_vehicle_per_sec=2.0)
    with tempfile.TemporaryDirectory() as tmp:
        generate_scenario(pcfg, tmp)
        new_names = [n for n in all_policy_names() if n not in ("all_local", "all_edge", "all_cloud")]
        for name in new_names:
            res = run_simulation(tmp, resolve_policy(name, pcfg), seed=3, policy_name=name, save_logs=False)
            assert res.summary["tasks_arrived"] > 0, name
            assert res.summary["tasks_arrived"] == res.summary["tasks_completed"] + res.summary["tasks_unfinished"], name
        print(f"  [OK] {len(new_names)} 个新策略在泊松场景下运行通过: {', '.join(new_names)}")

        # 4) 随机策略每次 resolve 重置 RNG：同 seed 两次运行结果完全一致
        r1 = run_simulation(tmp, resolve_policy("random", pcfg), seed=3, policy_name="random", save_logs=False)
        r2 = run_simulation(tmp, resolve_policy("random", pcfg), seed=3, policy_name="random", save_logs=False)
        assert r1.summary == r2.summary and r1.tasks == r2.tasks
        print("  [OK] random 策略可复现（每次运行新建实例，RNG 重置）")


def check_phase4_matrix() -> None:
    print("== Phase 4: 参数矩阵 ==")
    from .experiments import ARRIVAL_RATES, VEHICLE_COUNTS, generate_matrix, phase4_configs
    from .scenario import load_scenario

    configs = phase4_configs()
    names = [c.name for c in configs]
    assert len(configs) == 13 and len(set(names)) == 13, names
    grid = {(c.vehicle_count, c.arrival_rate_per_vehicle_per_sec) for c in configs[:9]}
    assert grid == {(v, r) for v in VEHICLE_COUNTS for r in ARRIVAL_RATES}, grid
    assert all(c.rows == 3 and c.cols == 3 and c.horizon_ticks == 300 for c in configs)
    by_name = {c.name: c for c in configs}
    assert by_name["cloud_far"].cloud_backhaul_delay_s == 0.2
    assert by_name["cloud_weak"].cloud_compute_cycles_per_sec == 2e9
    assert by_name["rsu_low"].rsu_cpu_cores == 2
    assert by_name["cloud_weak_rsu_low"].cloud_compute_cycles_per_sec == 2e9
    assert by_name["cloud_weak_rsu_low"].rsu_cpu_cores == 2
    print(f"  [OK] 矩阵共 {len(configs)} 个唯一场景: 负载矩阵 3x3 + 条件矩阵 4")

    with tempfile.TemporaryDirectory() as tmp:
        dirs = generate_matrix(tmp)
        assert len(dirs) == 13
        for cfg in configs:
            dataset_path, loaded = load_scenario(dirs[cfg.name])
            assert dataset_path.exists() and loaded.name == cfg.name
            assert loaded.vehicle_count == cfg.vehicle_count
        print("  [OK] 13 个场景目录均生成成功，sidecar 配置可回读且一致")


def main() -> None:
    check_closed_form()
    check_timeout()
    check_conservation_and_determinism()
    check_mobility_constraint()
    print("\nPhase 1 全部校验通过。")

    check_per_type_and_fairness()
    check_aggregation()
    check_wilcoxon()
    check_log_switch()
    check_batch_pipeline()
    print("\nPhase 2 全部校验通过。")

    check_phase3_policies()
    print("\nPhase 3 全部校验通过。")

    check_phase4_matrix()
    print("\nPhase 4 校验通过。")


if __name__ == "__main__":
    main()
