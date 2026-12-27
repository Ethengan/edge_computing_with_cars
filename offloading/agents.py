"""任务卸载层的核心状态机：任务生成、决策应用、连续时间推进、能耗与指标统计。

约定（见 docs/modeling.md）：
- 1 tick = config.tick_seconds；tick k 的时间区间为 [(k-1)*dt, k*dt]，新任务在区间起点到达。
- 本地 / RSU / 云端计算均为处理器共享（组内任务均分算力）。
- RSU 能耗 = busy_time * P_max + (dt - busy_time) * P_static（线性功率模型，与 EdgeSimPy 一致）。
- 本地能耗 = kappa * cycles * f_local^2；通信能耗只计上行发射 P_tx * t_upload。
- 云端能耗不计入系统能耗。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from edge_sim_py import EdgeServer, User

from .config import ScenarioConfig

EPS = 1e-9
_TOL = 1e-6


@dataclass
class TaskState:
    id: int
    vehicle_id: int
    type_name: str
    cycles: float
    input_bits: float
    output_bits: float
    deadline_s: float
    arrival_tick: int
    arrival_time: float
    place: str | None = None
    rsu_id: int | None = None
    phase: str = "pending"
    remaining: float = 0.0
    timed_out: bool = False
    finished: bool = False
    completion_time: float | None = None
    delay: float | None = None

    def to_record(self) -> dict:
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "type": self.type_name,
            "cycles": self.cycles,
            "input_bits": self.input_bits,
            "output_bits": self.output_bits,
            "deadline_s": self.deadline_s,
            "arrival_tick": self.arrival_tick,
            "arrival_time": self.arrival_time,
            "place": self.place,
            "rsu_id": self.rsu_id,
            "phase": self.phase,
            "finished": self.finished,
            "timed_out": self.timed_out,
            "completion_time": self.completion_time,
            "delay_s": self.delay,
        }


class RsuState:
    def __init__(self, server: EdgeServer, capacity_cycles: float):
        self.server = server
        self.capacity_cycles = capacity_cycles
        params = server.power_model_parameters
        self.p_max_w = float(params["max_power_consumption"])
        self.p_static_w = self.p_max_w * float(params["static_power_percentage"])
        self.energy_j = 0.0
        self.last_utilization = 0.0
        self.last_power_w = self.p_static_w


class OffloadingWorld:
    """挂接到 EdgeSimPy Simulator 的任务卸载世界（同时作为被 monitor 记录的 agent）。"""

    def __init__(
        self,
        simulator,
        config: ScenarioConfig,
        policy_fn,
        seed: int,
        scripted_tasks: list[dict] | None = None,
        policy_name: str = "custom",
    ):
        self.simulator = simulator
        self.config = config
        self.policy_fn = policy_fn
        self.policy_name = policy_name
        self.dt = config.tick_seconds
        self.rng = random.Random(seed)
        self.scripted_tasks = list(scripted_tasks) if scripted_tasks is not None else None

        self.f_local = config.vehicle_local_cycles_per_sec
        self.kappa = config.local_energy_coefficient
        self.tx_power = config.tx_power_w
        self.r_up = config.wireless_uplink_bps
        self.r_down = config.wireless_downlink_bps
        self.f_cloud = config.cloud_compute_cycles_per_sec
        self.backhaul_delay = config.cloud_backhaul_delay_s

        self.rsus: dict[int, RsuState] = {
            server.id: RsuState(server, config.rsu_capacity_cycles_per_sec) for server in EdgeServer.all()
        }
        self.users = {user.id: user for user in User.all()}

        self.tasks: dict[int, TaskState] = {}
        self.in_system: set[int] = set()
        self.new_tasks: list[TaskState] = []  # 本 tick 新到达（供 begin_tick 使用）
        self.completed_delays: list[float] = []
        self.completed_count = 0
        self.timeout_count = 0
        self.arrived_count = 0

        self.local_energy_by_vehicle: dict[int, float] = {vid: 0.0 for vid in self.users}
        self.tx_energy_j = 0.0
        self.rsu_energy_j = 0.0

        self.current_tick = 0
        self.tick_records: list[dict] = []
        self._next_task_id = 1

    # ------------------------------------------------------------------ policy hook
    def on_tick(self, parameters: dict) -> None:
        """resource_management_algorithm 回调：Simulator 每 tick 调用一次。"""
        self.begin_tick(int(parameters["current_step"]))

    # ------------------------------------------------------------------ arrivals + decisions
    def _vehicle_rsu(self, vid: int) -> int:
        user = self.users[vid]
        if user.base_station is None or not user.base_station.edge_servers:
            raise RuntimeError(f"车辆 {vid} 当前未关联到任何 RSU")
        return user.base_station.edge_servers[0].id

    def _poisson(self, lam: float) -> int:
        """Knuth 泊松采样（标准库 random 无 poisson）。"""
        if lam <= 0:
            return 0
        limit = math.exp(-lam)
        k, p = 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= limit:
                return k
            k += 1

    def _sample_task(self, arrival_tick: int, vehicle_id: int) -> TaskState:
        types = self.config.task_types
        weights = [t.weight for t in types]
        tt = self.rng.choices(types, weights=weights, k=1)[0]
        return TaskState(
            id=self._next_task_id,
            vehicle_id=vehicle_id,
            type_name=tt.name,
            cycles=self.rng.uniform(*tt.cycles),
            input_bits=self.rng.uniform(*tt.input_bits),
            output_bits=self.rng.uniform(*tt.output_bits),
            deadline_s=tt.deadline_s,
            arrival_tick=arrival_tick,
            arrival_time=(arrival_tick - 1) * self.dt,
        )

    def _spawn_arrivals(self, k: int) -> None:
        self.new_tasks = []
        if self.scripted_tasks is not None:
            for spec in self.scripted_tasks:
                if int(spec["arrival_tick"]) != k:
                    continue
                self.new_tasks.append(
                    TaskState(
                        id=self._next_task_id,
                        vehicle_id=int(spec.get("vehicle_id", 1)),
                        type_name=spec.get("type_name", "scripted"),
                        cycles=float(spec["cycles"]),
                        input_bits=float(spec["input_bits"]),
                        output_bits=float(spec["output_bits"]),
                        deadline_s=float(spec["deadline_s"]),
                        arrival_tick=k,
                        arrival_time=(k - 1) * self.dt,
                    )
                )
                self._next_task_id += 1
        else:
            lam_tick = self.config.arrival_rate_per_vehicle_per_sec * self.dt
            for vid in sorted(self.users):
                n = self._poisson(lam_tick)
                for _ in range(n):
                    self.new_tasks.append(self._sample_task(k, vid))
                    self._next_task_id += 1

        for t in self.new_tasks:
            if t.vehicle_id not in self.users:
                raise ValueError(f"任务 {t.id} 引用了不存在的车辆 {t.vehicle_id}")
            self.tasks[t.id] = t
            self.arrived_count += 1

    def _build_state(self, k: int) -> dict:
        vehicles_state = {}
        for vid, user in self.users.items():
            local_queue = sum(
                1 for tid in self.in_system if self.tasks[tid].vehicle_id == vid and self.tasks[tid].phase == "local_compute"
            )
            vehicles_state[vid] = {
                "rsu_id": self._vehicle_rsu(vid),
                "coordinates": list(user.coordinates) if user.coordinates is not None else None,
                "local_queue_len": local_queue,
            }
        rsus_state = {}
        for rid, rsu in self.rsus.items():
            computing = sum(
                1 for tid in self.in_system if self.tasks[tid].phase == "edge_compute" and self.tasks[tid].rsu_id == rid
            )
            rsus_state[rid] = {
                "capacity_cycles": rsu.capacity_cycles,
                "utilization": rsu.last_utilization,
                "power_w": rsu.last_power_w,
                "queue_len": computing,
                "energy_used_j": rsu.energy_j,
            }
        cloud_queue = sum(1 for tid in self.in_system if self.tasks[tid].phase == "cloud_compute")
        return {
            "tick": k,
            "time": (k - 1) * self.dt,
            "tick_seconds": self.dt,
            "vehicles": vehicles_state,
            "rsus": rsus_state,
            "cloud": {
                "compute_rate_cycles_per_sec": self.f_cloud,
                "backhaul_delay_s": self.backhaul_delay,
                "queue_len": cloud_queue,
            },
            "new_tasks": [
                {
                    "id": t.id,
                    "vehicle_id": t.vehicle_id,
                    "type": t.type_name,
                    "cycles": t.cycles,
                    "input_bits": t.input_bits,
                    "output_bits": t.output_bits,
                    "deadline_s": t.deadline_s,
                    "arrival_time": t.arrival_time,
                }
                for t in self.new_tasks
            ],
        }

    def _apply_decisions(self, decisions: dict) -> None:
        if not isinstance(decisions, dict):
            raise TypeError("策略必须返回 dict: {task_id: {'place': ..., 'rsu_id': ...}}")
        for t in self.new_tasks:
            if t.id not in decisions:
                raise ValueError(f"策略未给出任务 {t.id} 的决策")
            dec = decisions[t.id]
            place = dec.get("place")
            if place not in ("local", "edge", "cloud"):
                raise ValueError(f"任务 {t.id} 的 place 非法: {place!r}")
            if place == "edge":
                vehicle_rsu = self._vehicle_rsu(t.vehicle_id)
                rsu_id = dec.get("rsu_id", vehicle_rsu)
                if rsu_id is None:
                    rsu_id = vehicle_rsu
                if rsu_id not in self.rsus:
                    raise ValueError(f"任务 {t.id} 的目标 RSU {rsu_id} 不存在")
                if rsu_id != vehicle_rsu:
                    raise ValueError(
                        f"任务 {t.id} 违反移动性约束: 只能卸载到车辆当前关联 RSU {vehicle_rsu}，收到 {rsu_id}"
                    )
                t.rsu_id = rsu_id
                t.phase = "upload"
                t.remaining = t.input_bits
            elif place == "local":
                t.phase = "local_compute"
                t.remaining = t.cycles
            else:
                t.phase = "upload"
                t.remaining = t.input_bits
            t.place = place
            self.in_system.add(t.id)

    def begin_tick(self, k: int) -> None:
        self.current_tick = k
        self._spawn_arrivals(k)
        if self.new_tasks:
            state = self._build_state(k)
            decisions = self.policy_fn(state)
            self._apply_decisions(decisions)

    # ------------------------------------------------------------------ per-tick continuous progress
    def _next_phase(self, t: TaskState) -> None:
        if t.phase == "upload":
            if t.place == "edge":
                t.phase = "edge_compute"
                t.remaining = t.cycles
            else:
                t.phase = "cloud_backhaul_out"
                t.remaining = self.backhaul_delay
        elif t.phase == "edge_compute":
            t.phase = "download"
            t.remaining = t.output_bits
        elif t.phase == "cloud_backhaul_out":
            t.phase = "cloud_compute"
            t.remaining = t.cycles
        elif t.phase == "cloud_compute":
            t.phase = "cloud_backhaul_back"
            t.remaining = self.backhaul_delay
        elif t.phase == "cloud_backhaul_back":
            t.phase = "download"
            t.remaining = t.output_bits
        elif t.phase == "download":
            t.phase = "done"
            t.remaining = 0.0
        elif t.phase == "local_compute":
            t.phase = "done"
            t.remaining = 0.0

    def _mark_timeout(self, t: TaskState) -> None:
        if not t.timed_out:
            t.timed_out = True
            self.timeout_count += 1

    def _finish(self, t: TaskState, tau: float) -> None:
        t.finished = True
        t.phase = "done"
        t.completion_time = tau
        t.delay = tau - t.arrival_time
        if t.delay > t.deadline_s + EPS:
            self._mark_timeout(t)
        self.completed_count += 1
        self.completed_delays.append(t.delay)
        self.in_system.discard(t.id)

    def _advance_phase(self, t: TaskState, tau: float) -> None:
        for _ in range(16):
            if t.finished or t.remaining > _TOL:
                return
            if t.phase in ("local_compute", "download"):
                self._finish(t, tau)
                return
            self._next_phase(t)
            if t.phase == "done":
                self._finish(t, tau)
                return

    def progress_tick(self) -> None:
        k = self.current_tick
        if k <= 0:
            return
        tick_start = (k - 1) * self.dt
        tick_end = k * self.dt
        tau = tick_start
        busy_time = {rid: 0.0 for rid in self.rsus}
        active_ids = list(self.in_system)

        def groups():
            local, edge, cloud = {}, {}, []
            for tid in active_ids:
                t = self.tasks[tid]
                if t.finished:
                    continue
                if t.phase == "local_compute":
                    local.setdefault(t.vehicle_id, []).append(t)
                elif t.phase == "edge_compute":
                    edge.setdefault(t.rsu_id, []).append(t)
                elif t.phase == "cloud_compute":
                    cloud.append(t)
            return local, edge, cloud

        while tau < tick_end - 1e-12:
            local_g, edge_g, cloud_g = groups()
            rates: dict[int, float] = {}
            next_event = tick_end - tau
            for vid, ts in local_g.items():
                share = self.f_local / len(ts)
                for t in ts:
                    rates[t.id] = share
                    next_event = min(next_event, t.remaining / share)
            for rid, ts in edge_g.items():
                share = self.rsus[rid].capacity_cycles / len(ts)
                for t in ts:
                    rates[t.id] = share
                    next_event = min(next_event, t.remaining / share)
            for t in cloud_g:
                share = self.f_cloud / len(cloud_g)
                rates[t.id] = share
                next_event = min(next_event, t.remaining / share)
            for tid in active_ids:
                t = self.tasks[tid]
                if t.finished or tid in rates:
                    continue
                if t.phase == "upload":
                    rates[tid] = self.r_up
                    next_event = min(next_event, t.remaining / self.r_up)
                elif t.phase == "download":
                    rates[tid] = self.r_down
                    next_event = min(next_event, t.remaining / self.r_down)
                elif t.phase in ("cloud_backhaul_out", "cloud_backhaul_back"):
                    rates[tid] = 1.0  # remaining 以秒计，速率 1 s/s
                    next_event = min(next_event, t.remaining)

            if not rates:
                tau = tick_end
                break
            delta = max(0.0, min(next_event, tick_end - tau))
            if delta > 0:
                for tid, rate in rates.items():
                    t = self.tasks[tid]
                    done = rate * delta
                    t.remaining -= done
                    if t.phase == "local_compute":
                        self.local_energy_by_vehicle[t.vehicle_id] += self.kappa * done * self.f_local**2
                    elif t.phase == "upload":
                        self.tx_energy_j += self.tx_power * delta
                for rid in edge_g:
                    busy_time[rid] += delta
                tau += delta
            for tid, rate in rates.items():
                t = self.tasks[tid]
                if not t.finished and t.remaining <= _TOL:
                    self._advance_phase(t, tau)
            # 防御：delta 为 0 且没有任何阶段推进时避免死循环
            if delta <= 0 and all(self.tasks[tid].remaining > _TOL for tid in rates):
                tau = tick_end
                break

        # RSU 能耗与利用率（整 tick）
        for rid, rsu in self.rsus.items():
            busy = min(max(busy_time[rid], 0.0), self.dt)
            e = busy * rsu.p_max_w + (self.dt - busy) * rsu.p_static_w
            rsu.energy_j += e
            self.rsu_energy_j += e
            u = busy / self.dt
            rsu.last_utilization = u
            rsu.last_power_w = e / self.dt
            rsu.server.cpu_demand = u * rsu.server.cpu  # 与 EdgeSimPy 线性功率模型保持一致

        # 未完成任务：本 tick 结束时已超过截止期即标记超时
        for tid in list(self.in_system):
            t = self.tasks[tid]
            if not t.finished and not t.timed_out and (tick_end - t.arrival_time) > t.deadline_s + EPS:
                self._mark_timeout(t)

        self.tick_records.append(
            {
                "tick": k,
                "time": tick_end,
                "rsu_utilization": {rid: self.rsus[rid].last_utilization for rid in self.rsus},
                "rsu_power_w": {rid: self.rsus[rid].last_power_w for rid in self.rsus},
                "completed": self.completed_count,
                "timed_out": self.timeout_count,
                "in_system": len(self.in_system),
            }
        )

    # ------------------------------------------------------------------ EdgeSimPy monitor hook
    def collect(self) -> dict:
        avg_delay = sum(self.completed_delays) / len(self.completed_delays) if self.completed_delays else 0.0
        total_energy = self.rsu_energy_j + sum(self.local_energy_by_vehicle.values()) + self.tx_energy_j
        return {
            "Arrived": self.arrived_count,
            "Completed": self.completed_count,
            "Timed Out": self.timeout_count,
            "In System": len(self.in_system),
            "Avg Delay (s)": avg_delay,
            "Timeout Rate": self.timeout_count / self.arrived_count if self.arrived_count else 0.0,
            "RSU Utilization": {str(rid): rsu.last_utilization for rid, rsu in self.rsus.items()},
            "RSU Power (W)": {str(rid): rsu.last_power_w for rid, rsu in self.rsus.items()},
            "RSU Energy (J)": self.rsu_energy_j,
            "Local Energy (J)": sum(self.local_energy_by_vehicle.values()),
            "Tx Energy (J)": self.tx_energy_j,
            "Total Energy (J)": total_energy,
        }

    def step(self) -> None:  # 由自定义 Scheduler 驱动，这里不需要
        pass

    # ------------------------------------------------------------------ results
    def summary(self) -> dict:
        delays = sorted(self.completed_delays)
        n = len(delays)
        avg_delay = sum(delays) / n if n else 0.0
        p95 = delays[min(n - 1, math.ceil(0.95 * n) - 1)] if n else 0.0
        local_e = sum(self.local_energy_by_vehicle.values())
        total_e = self.rsu_energy_j + local_e + self.tx_energy_j

        n_rsu = len(self.rsus)
        avg_util = {
            rid: (sum(rec["rsu_utilization"][rid] for rec in self.tick_records) / len(self.tick_records))
            if self.tick_records
            else 0.0
            for rid in self.rsus
        }
        u_vals = list(avg_util.values())
        mean_u = sum(u_vals) / n_rsu if n_rsu else 0.0
        if mean_u > 0:
            std_u = math.sqrt(sum((u - mean_u) ** 2 for u in u_vals) / n_rsu)
            cv = std_u / mean_u
            jain = (sum(u_vals) ** 2) / (n_rsu * sum(u * u for u in u_vals))
        else:
            cv, jain = 0.0, 0.0

        return {
            "policy": self.policy_name,
            "ticks": self.config.horizon_ticks,
            "sim_time_s": self.config.horizon_ticks * self.dt,
            "tasks_arrived": self.arrived_count,
            "tasks_completed": self.completed_count,
            "tasks_timed_out": self.timeout_count,
            "tasks_unfinished": len(self.in_system),
            "avg_delay_s": avg_delay,
            "p95_delay_s": p95,
            "timeout_rate": self.timeout_count / self.arrived_count if self.arrived_count else 0.0,
            "completion_rate": self.completed_count / self.arrived_count if self.arrived_count else 0.0,
            "rsu_energy_j": self.rsu_energy_j,
            "local_energy_j": local_e,
            "tx_energy_j": self.tx_energy_j,
            "total_energy_j": total_e,
            "rsu_avg_utilization": mean_u,
            "rsu_utilization_cv": cv,
            "jain_fairness_index": jain,
            "rsu_avg_utilization_by_id": {str(k): v for k, v in avg_util.items()},
        }

    def task_records(self) -> list[dict]:
        return [self.tasks[tid].to_record() for tid in sorted(self.tasks)]
