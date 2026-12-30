"""策略注册表。策略签名: policy(state: dict) -> {task_id: {"place": "local|edge|cloud", "rsu_id": int|None}}

两类策略：
- POLICIES：无状态函数，直接注册；
- POLICY_FACTORIES：工厂函数 make_xxx(config) -> policy，需要场景配置或内部状态（如 RNG），
  由 resolve_policy(name, config) 在每次运行时新建实例。
"""

from .base import all_cloud, all_edge, all_local
from .baselines import make_fifo_first_fit, make_random_node
from .heuristics import make_greedy

POLICIES = {
    "all_local": all_local,
    "all_edge": all_edge,
    "all_cloud": all_cloud,
}

POLICY_FACTORIES = {
    "random": make_random_node,
    "fifo_first_fit": make_fifo_first_fit,
    "greedy_latency": lambda config: make_greedy(config, alpha=1.0),
    "greedy_weighted": lambda config: make_greedy(config, alpha=0.5),
    "greedy_energy": lambda config: make_greedy(config, alpha=0.0),
}


def register_policy(name: str, fn, factory: bool = False) -> None:
    """factory=False: fn 为 policy(state)；factory=True: fn 为 make_xxx(config) -> policy。"""
    (POLICY_FACTORIES if factory else POLICIES)[name] = fn


def all_policy_names() -> list[str]:
    return sorted(set(POLICIES) | set(POLICY_FACTORIES))


def resolve_policy(name: str, config):
    """按名称解析为可调用的 policy(state)；工厂策略每次调用都返回新实例。"""
    if name in POLICY_FACTORIES:
        return POLICY_FACTORIES[name](config)
    return POLICIES[name]


__all__ = [
    "POLICIES",
    "POLICY_FACTORIES",
    "register_policy",
    "all_policy_names",
    "resolve_policy",
    "all_local",
    "all_edge",
    "all_cloud",
]
