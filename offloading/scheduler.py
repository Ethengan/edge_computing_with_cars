"""自定义 Scheduler：在 EdgeSimPy 的 tick 循环里驱动任务卸载层。

DefaultScheduler 只步进内置组件，因此这里只保留：
1. world.progress_tick()：推进上一阶段决策好的任务（传输/排队/计算/超时结算）；
2. User.step()：车辆移动与基站关联；
3. 时钟前进。
"""

from __future__ import annotations

from edge_sim_py import User
from edge_sim_py.activation_schedulers.default_scheduler import DefaultScheduler


class OffloadingScheduler(DefaultScheduler):
    def step(self) -> None:
        world = getattr(self.model, "world", None)
        if world is not None:
            world.progress_tick()
        for user in User.all():
            user.step()
        self.steps += 1
        self.time += 1
