"""Phase 3 基线策略：随机、任务级 FIFO 首次适配（边缘优先 + 队列阈值溢出）。

均为工厂函数：make_xxx(config) -> policy(state)，由 evaluate / runner 在每次运行时新建实例，
保证内部状态（如随机数生成器）在运行间重置、可复现。
"""

from __future__ import annotations


def make_random_node(config):
    """随机策略：每个任务在 {local, edge(当前关联 RSU), cloud} 中均匀随机。固定内部 seed 保证可复现。"""
    import random

    rng = random.Random(config.seed + 7919)

    def random_node(state: dict) -> dict:
        decisions = {}
        for t in state["new_tasks"]:
            rsu_id = state["vehicles"][t["vehicle_id"]]["rsu_id"]
            place = rng.choice(("local", "edge", "cloud"))
            decisions[t["id"]] = {"place": place, "rsu_id": rsu_id if place == "edge" else None}
        return decisions

    return random_node


def make_fifo_first_fit(config):
    """任务级 FIFO 首次适配：按到达顺序逐个决策，首选关联 RSU；并发任务数达到 rsu_cpu_cores 时溢出。

    溢出顺序：云端（预估时延 ≤ deadline 时）→ 否则本地。
    """
    max_queue = config.rsu_cpu_cores
    r_up = config.wireless_uplink_bps
    r_down = config.wireless_downlink_bps
    f_cloud = config.cloud_compute_cycles_per_sec
    backhaul = config.cloud_backhaul_delay_s

    def fifo_first_fit(state: dict) -> dict:
        decisions = {}
        extra_edge: dict[int, int] = {}  # 本 tick 已分配到各 RSU 的任务数（同 tick 内不反映在 state 中）
        for t in sorted(state["new_tasks"], key=lambda x: x["id"]):
            rsu_id = state["vehicles"][t["vehicle_id"]]["rsu_id"]
            q = state["rsus"][rsu_id]["queue_len"] + extra_edge.get(rsu_id, 0)
            if q < max_queue:
                decisions[t["id"]] = {"place": "edge", "rsu_id": rsu_id}
                extra_edge[rsu_id] = extra_edge.get(rsu_id, 0) + 1
                continue
            est_cloud = (
                t["input_bits"] / r_up + backhaul + t["cycles"] / f_cloud + backhaul + t["output_bits"] / r_down
            )
            if est_cloud <= t["deadline_s"]:
                decisions[t["id"]] = {"place": "cloud", "rsu_id": None}
            else:
                decisions[t["id"]] = {"place": "local", "rsu_id": None}
        return decisions

    return fifo_first_fit
