"""Phase 1 sanity 基线策略：全本地 / 全边缘（当前关联 RSU）/ 全云端。"""

from __future__ import annotations


def all_local(state: dict) -> dict:
    return {t["id"]: {"place": "local"} for t in state["new_tasks"]}


def all_edge(state: dict) -> dict:
    return {
        t["id"]: {"place": "edge", "rsu_id": state["vehicles"][t["vehicle_id"]]["rsu_id"]} for t in state["new_tasks"]
    }


def all_cloud(state: dict) -> dict:
    return {t["id"]: {"place": "cloud"} for t in state["new_tasks"]}
