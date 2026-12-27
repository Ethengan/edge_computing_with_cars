"""场景配置（dataclass，可序列化为 scenario_config.json sidecar）。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class TaskType:
    name: str
    weight: float
    cycles: tuple[float, float]  # 计算量范围 (cycles)，均匀分布
    input_bits: tuple[float, float]  # 上行输入数据量 (bit)
    output_bits: tuple[float, float]  # 下行结果数据量 (bit)
    deadline_s: float  # 截止期 (s)

    @classmethod
    def from_dict(cls, d: dict) -> "TaskType":
        d = dict(d)
        for key in ("cycles", "input_bits", "output_bits"):
            d[key] = tuple(d[key])
        return cls(**d)


def default_task_types() -> list[TaskType]:
    return [
        TaskType(
            name="compute_heavy",
            weight=0.4,
            cycles=(6e8, 1.2e9),
            input_bits=(1e5, 5e5),
            output_bits=(5e4, 2e5),
            deadline_s=1.2,
        ),
        TaskType(
            name="data_heavy",
            weight=0.3,
            cycles=(1e8, 3e8),
            input_bits=(1e6, 3e6),
            output_bits=(2e5, 6e5),
            deadline_s=1.0,
        ),
        TaskType(
            name="latency_sensitive",
            weight=0.3,
            cycles=(2e8, 5e8),
            input_bits=(2e5, 6e5),
            output_bits=(5e4, 2e5),
            deadline_s=0.25,
        ),
    ]


@dataclass
class ScenarioConfig:
    name: str = "demo"
    seed: int = 0  # 场景生成种子（车辆初始位置/方向）
    # 路网
    rows: int = 3
    cols: int = 3
    horizon_ticks: int = 300
    tick_seconds: float = 0.1
    vehicle_count: int = 6
    cell_time_ticks: int = 10  # 车辆每走一格所需 tick 数
    # 网络
    base_station_wireless_delay_ms: float = 5.0
    wired_link_delay_ms: float = 5.0
    wired_bandwidth_mbps: float = 100.0
    wireless_uplink_bps: float = 10e6  # 每任务上行速率 (bit/s)
    wireless_downlink_bps: float = 20e6  # 每任务下行速率 (bit/s)
    # RSU（EdgeServer）
    rsu_cpu_cores: int = 4
    rsu_cycles_per_core_per_sec: float = 5e8
    rsu_max_power_w: float = 265.0
    rsu_static_power_percentage: float = 0.6
    # 云端（虚拟节点，不计能耗）
    cloud_compute_cycles_per_sec: float = 2e10
    cloud_backhaul_delay_s: float = 0.05
    # 车辆
    vehicle_local_cycles_per_sec: float = 5e8
    local_energy_coefficient: float = 2e-27  # e_loc = kappa * cycles * f^2 (J)
    tx_power_w: float = 0.5  # 上行发射功率 (W)
    # 任务
    arrival_rate_per_vehicle_per_sec: float = 1.0
    task_types: list[TaskType] = field(default_factory=default_task_types)

    @property
    def rsu_capacity_cycles_per_sec(self) -> float:
        return self.rsu_cpu_cores * self.rsu_cycles_per_core_per_sec

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ScenarioConfig":
        d = dict(d)
        if "task_types" in d:
            d["task_types"] = [TaskType.from_dict(t) for t in d["task_types"]]
        return cls(**d)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ScenarioConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
