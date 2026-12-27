"""EdgeSimPy README Quick Start 示例（可直接运行版）

与 README 示例的差异：
1. 数据集使用教程仓库的 sample_dataset2.json（README 中的 "sample_dataset.json" 未随仓库提供）
2. 修复了 README 中 get_sorted_list_of_edge_servers 引用未定义变量 service 的 bug
"""

import random
from pathlib import Path

from edge_sim_py import EdgeServer, Service, Simulator


def get_sorted_list_of_edge_servers(service_to_host):
    # 给每台边缘服务器打一个随机分数（占位逻辑，可替换为自定义算法）
    edge_servers = []
    for edge_server in EdgeServer.all():
        edge_server_metadata = {
            "object": edge_server,
            "score": random.randint(edge_server.id + service_to_host.id, 1000),
        }
        edge_servers.append(edge_server_metadata)

    # 按分数从高到低排序
    sorted_list_of_edge_servers_metadata = sorted(
        edge_servers, key=lambda server_metadata: server_metadata["score"], reverse=True
    )

    # 去掉分数，只保留 EdgeServer 对象
    return [server_metadata["object"] for server_metadata in sorted_list_of_edge_servers_metadata]


def my_algorithm(parameters):
    # 遍历场景中所有服务
    for service in Service.all():
        # 只处理尚未放置且不在部署/迁移过程中的服务
        if service.server is None and not service.being_provisioned:
            edge_servers = get_sorted_list_of_edge_servers(service_to_host=service)

            for edge_server in edge_servers:
                # 找到第一台资源足够的服务器就放置
                if edge_server.has_capacity_to_host(service=service):
                    service.provision(target_server=edge_server)
                    break


if __name__ == "__main__":
    # 创建仿真器
    simulator = Simulator(
        tick_duration=1,
        tick_unit="seconds",
        stopping_criterion=lambda model: all(service.server is not None for service in Service.all()),
        resource_management_algorithm=my_algorithm,
    )

    # 加载数据集并运行仿真
    dataset = Path(__file__).parent / "datasets" / "sample_dataset2.json"
    simulator.initialize(input_file=str(dataset))
    simulator.run_model()

    # 查看放置结果
    placed = 0
    for service in Service.all():
        print(f"{service}. Host: {service.server}")
        if service.server is not None:
            placed += 1
    print(f"\n已放置服务数: {placed}/{Service.count()}")
