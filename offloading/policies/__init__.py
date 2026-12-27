"""策略注册表。策略签名: policy(state: dict) -> {task_id: {"place": "local|edge|cloud", "rsu_id": int|None}}"""

from .base import all_cloud, all_edge, all_local

POLICIES = {
    "all_local": all_local,
    "all_edge": all_edge,
    "all_cloud": all_cloud,
}


def register_policy(name: str, fn) -> None:
    POLICIES[name] = fn


__all__ = ["POLICIES", "register_policy", "all_local", "all_edge", "all_cloud"]
