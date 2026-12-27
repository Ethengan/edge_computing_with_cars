"""场景生成器：输出 EdgeSimPy 兼容 dataset.json + scenario_config.json sidecar。

约束（来自 EdgeSimPy v1.1.0 实现）：
- dataset.json 顶层 key 必须是 EdgeSimPy 已注册的组件类名（EdgeServer/BaseStation/...），
  自定义参数放在同目录的 scenario_config.json。
- User.step() 用"坐标完全相等"关联基站，因此车辆轨迹坐标必须落在基站（格子）坐标上。
- 云端为虚拟节点（参数在 sidecar 中），不生成 EdgeSimPy 实体。
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from .config import ScenarioConfig


def _make_vehicle_trace(config: ScenarioConfig, rng: random.Random) -> list[list[int]]:
    """生成一条在网格上匀速移动、到边界折返的坐标轨迹（长度 horizon_ticks + 3）。"""
    rows, cols = config.rows, config.cols
    cell = rng.randrange(rows * cols)
    r, c = divmod(cell, cols)

    axes = []
    if cols > 1:
        axes.append("h")
    if rows > 1:
        axes.append("v")
    axis = rng.choice(axes) if axes else None
    sign = rng.choice([-1, 1])

    total_ticks = config.horizon_ticks + 3
    n_cells = (total_ticks + config.cell_time_ticks - 1) // config.cell_time_ticks + 1
    cells = []
    for _ in range(n_cells):
        cells.append((r, c))
        if axis == "h":
            if not (0 <= c + sign < cols):
                sign = -sign
            c += sign
        elif axis == "v":
            if not (0 <= r + sign < rows):
                sign = -sign
            r += sign
    return [[cells[t // config.cell_time_ticks][1], cells[t // config.cell_time_ticks][0]] for t in range(total_ticks)]


def build_dataset(config: ScenarioConfig) -> dict:
    """构建 EdgeSimPy 格式的场景数据字典。"""
    rng = random.Random(config.seed)
    nodes = [
        {"id": r * config.cols + c + 1, "coordinates": [c, r]}
        for r in range(config.rows)
        for c in range(config.cols)
    ]

    switches, base_stations, edge_servers = [], [], []
    for node in nodes:
        nid, coord = node["id"], node["coordinates"]
        switches.append(
            {
                "attributes": {
                    "id": nid,
                    "coordinates": coord,
                    "active": True,
                    "power_model_parameters": {"chassis_power": 60, "ports_power_consumption": {"125": 1, "12.5": 0.3}},
                },
                "relationships": {
                    # 任务层不计算交换机能耗（系统能耗边界 = RSU + 车辆），置 None 以避免原生拓扑依赖报错
                    "power_model": None,
                    "edge_servers": [{"class": "EdgeServer", "id": nid}],
                    "links": [],
                    "base_station": {"class": "BaseStation", "id": nid},
                },
            }
        )
        base_stations.append(
            {
                "attributes": {"id": nid, "coordinates": coord, "wireless_delay": config.base_station_wireless_delay_ms},
                "relationships": {
                    "users": [],
                    "edge_servers": [{"class": "EdgeServer", "id": nid}],
                    "network_switch": {"class": "NetworkSwitch", "id": nid},
                },
            }
        )
        edge_servers.append(
            {
                "attributes": {
                    "id": nid,
                    "available": True,
                    "model_name": f"RSU-{nid}",
                    "cpu": config.rsu_cpu_cores,
                    "memory": 16384,
                    "disk": 131072,
                    "cpu_demand": 0,
                    "memory_demand": 0,
                    "disk_demand": 0,
                    "coordinates": coord,
                    "max_concurrent_layer_downloads": 3,
                    "active": True,
                    "power_model_parameters": {
                        "max_power_consumption": config.rsu_max_power_w,
                        "static_power_percentage": config.rsu_static_power_percentage,
                    },
                },
                "relationships": {
                    "power_model": "LinearServerPowerModel",
                    "base_station": {"class": "BaseStation", "id": nid},
                    "network_switch": {"class": "NetworkSwitch", "id": nid},
                    "services": [],
                    "container_layers": [],
                    "container_images": [],
                    "container_registries": [],
                },
            }
        )

    links = []
    link_id = 1
    for r in range(config.rows):
        for c in range(config.cols):
            nid = r * config.cols + c + 1
            neighbors = []
            if c + 1 < config.cols:
                neighbors.append(nid + 1)
            if r + 1 < config.rows:
                neighbors.append(nid + config.cols)
            for other in neighbors:
                links.append(
                    {
                        "attributes": {
                            "id": link_id,
                            "delay": config.wired_link_delay_ms,
                            "bandwidth": config.wired_bandwidth_mbps,
                            "bandwidth_demand": 0,
                            "active": True,
                        },
                        "relationships": {
                            "topology": {"class": "Topology", "id": 1},
                            "active_flows": [],
                            "applications": [],
                            "nodes": [{"class": "NetworkSwitch", "id": nid}, {"class": "NetworkSwitch", "id": other}],
                        },
                    }
                )
                link_id += 1

    users = []
    for vid in range(1, config.vehicle_count + 1):
        trace = _make_vehicle_trace(config, rng)
        start = trace[0]
        bs_id = start[1] * config.cols + start[0] + 1
        users.append(
            {
                "attributes": {
                    "id": vid,
                    "coordinates": start,
                    "coordinates_trace": trace,
                    "delays": {},
                    "delay_slas": {},
                    "communication_paths": {},
                    "making_requests": {},
                },
                "relationships": {
                    "mobility_model": None,
                    "applications": [],
                    "base_station": {"class": "BaseStation", "id": bs_id},
                    "access_patterns": {},
                },
            }
        )

    return {
        "NetworkSwitch": switches,
        "NetworkLink": links,
        "BaseStation": base_stations,
        "EdgeServer": edge_servers,
        "User": users,
    }


def generate_scenario(config: ScenarioConfig, output_dir: str | Path) -> tuple[Path, Path]:
    """生成场景文件，返回 (dataset_path, config_path)。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = output_dir / "dataset.json"
    config_path = output_dir / "scenario_config.json"
    dataset_path.write_text(json.dumps(build_dataset(config), ensure_ascii=False, indent=1), encoding="utf-8")
    config.save(config_path)
    return dataset_path, config_path


def load_scenario(scenario_dir: str | Path) -> tuple[Path, ScenarioConfig]:
    scenario_dir = Path(scenario_dir)
    config = ScenarioConfig.load(scenario_dir / "scenario_config.json")
    return scenario_dir / "dataset.json", config


def main() -> None:
    parser = argparse.ArgumentParser(description="生成任务卸载仿真场景")
    parser.add_argument("--output", default="scenarios/demo", help="输出目录")
    parser.add_argument("--name", default="demo")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--rows", type=int, default=3)
    parser.add_argument("--cols", type=int, default=3)
    parser.add_argument("--vehicles", type=int, default=6)
    parser.add_argument("--horizon-ticks", type=int, default=300)
    parser.add_argument("--arrival-rate", type=float, default=1.0, help="每车每秒任务到达率")
    args = parser.parse_args()

    config = ScenarioConfig(
        name=args.name,
        seed=args.seed,
        rows=args.rows,
        cols=args.cols,
        vehicle_count=args.vehicles,
        horizon_ticks=args.horizon_ticks,
        arrival_rate_per_vehicle_per_sec=args.arrival_rate,
    )
    dataset_path, config_path = generate_scenario(config, args.output)
    print(f"已生成场景: {dataset_path} , {config_path}")


if __name__ == "__main__":
    main()
