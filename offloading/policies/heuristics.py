"""Phase 3 启发式策略：贪心加权（时延 / 能耗加权代价最小）。

代价 = alpha * (预估时延 / deadline) + (1 - alpha) * (预估边际能耗 / 本地执行能耗)
- alpha=1: 纯时延优先（greedy_latency）
- alpha=0.5: 时延能耗均衡（greedy_weighted）
- alpha=0: 纯能耗优先（greedy_energy）

预估仅使用 state 中当前可见信息（队列长度、算力、功率参数、任务参数），不预知未来。
RSU 能耗按边际口径：(P_max - P_static) * t_busy（静态功耗与是否卸载无关，不计入决策）。
"""

from __future__ import annotations


def make_greedy(config, alpha: float = 0.5):
    f_local = config.vehicle_local_cycles_per_sec
    r_up = config.wireless_uplink_bps
    r_down = config.wireless_downlink_bps
    kappa = config.local_energy_coefficient
    tx_power = config.tx_power_w
    p_max = config.rsu_max_power_w
    p_static = p_max * config.rsu_static_power_percentage
    backhaul = config.cloud_backhaul_delay_s

    def _cost(delay: float, energy: float, deadline: float, e_ref: float) -> float:
        return alpha * (delay / deadline) + (1.0 - alpha) * (energy / e_ref)

    def greedy_weighted(state: dict) -> dict:
        decisions = {}
        for t in state["new_tasks"]:
            vid = t["vehicle_id"]
            rsu_id = state["vehicles"][vid]["rsu_id"]
            rsu = state["rsus"][rsu_id]
            cloud = state["cloud"]

            c = t["cycles"]
            s_in = t["input_bits"]
            s_out = t["output_bits"]
            deadline = t["deadline_s"]
            t_up = s_in / r_up
            t_down = s_out / r_down

            # 本地：单队列处理器共享，按 (q + 1) 均分算力
            q_local = state["vehicles"][vid]["local_queue_len"]
            d_local = c * (q_local + 1) / f_local
            e_local = kappa * c * f_local**2
            e_ref = e_local if e_local > 0 else 1.0

            # 边缘：按 (queue_len + 1) 均分当前关联 RSU 算力
            q_edge = rsu["queue_len"]
            t_comp_edge = c * (q_edge + 1) / rsu["capacity_cycles"]
            d_edge = t_up + t_comp_edge + t_down
            e_edge = tx_power * t_up + (p_max - p_static) * t_comp_edge

            # 云端：按 (queue_len + 1) 均分云端算力
            q_cloud = cloud["queue_len"]
            t_comp_cloud = c * (q_cloud + 1) / cloud["compute_rate_cycles_per_sec"]
            d_cloud = t_up + backhaul + t_comp_cloud + backhaul + t_down
            e_cloud = tx_power * t_up

            candidates = [
                ("local", _cost(d_local, e_local, deadline, e_ref), None),
                ("edge", _cost(d_edge, e_edge, deadline, e_ref), rsu_id),
                ("cloud", _cost(d_cloud, e_cloud, deadline, e_ref), None),
            ]
            place, _, target_rsu = min(candidates, key=lambda x: x[1])
            decisions[t["id"]] = {"place": place, "rsu_id": target_rsu}
        return decisions

    return greedy_weighted
