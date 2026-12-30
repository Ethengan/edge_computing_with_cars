"""论文图表生成：读取 Phase 4 summary.csv，输出静态 PNG 到 docs/figures/。

用法: .venv/bin/python -m offloading.plots [--results results/phase4] [--output docs/figures]
配色：固定实体色（同一策略在所有图中同色），取自验证过的分类色板（light 模式）。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import NullFormatter

# 实体固定色：颜色跟随策略，不随筛选/排序变化
POLICY_COLOR = {
    "greedy_latency": "#257de0",
    "all_edge": "#f47230",
    "fifo_first_fit": "#00b894",
    "all_cloud": "#f2a600",
    "greedy_weighted": "#ee7fac",
    "random": "#008a17",
    "all_local": "#6a4ce2",
    "greedy_energy": "#ec4647",
}
POLICY_MARKER = {
    "greedy_latency": "o",
    "all_edge": "s",
    "fifo_first_fit": "^",
    "all_cloud": "D",
    "greedy_weighted": "v",
    "random": "P",
    "all_local": "X",
    "greedy_energy": "*",
}
POLICY_LABEL = {
    "greedy_latency": "greedy_latency",
    "all_edge": "all_edge",
    "fifo_first_fit": "fifo_first_fit",
    "all_cloud": "all_cloud",
    "greedy_weighted": "greedy_weighted",
    "random": "random",
    "all_local": "all_local",
    "greedy_energy": "greedy_energy",
}

TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#ececec"
NEUTRAL_GRAY = "#b3b3b3"

LOAD_SCENARIOS = ["v10_r0.5", "v10_r1", "v10_r2", "v20_r0.5", "v20_r1", "v20_r2", "v40_r0.5", "v40_r1", "v40_r2"]
CONDITION_SCENARIOS = ["v20_r1", "cloud_far", "cloud_weak", "rsu_low", "cloud_weak_rsu_low"]
CONDITION_LABELS = {
    "v20_r1": "默认\n(20车,1.0)",
    "cloud_far": "cloud_far\n回程0.2s",
    "cloud_weak": "cloud_weak\n云端弱",
    "rsu_low": "rsu_low\n边缘2核",
    "cloud_weak_rsu_low": "弱云+弱边",
}
ALL_POLICIES = [
    "all_local",
    "all_edge",
    "all_cloud",
    "random",
    "fifo_first_fit",
    "greedy_latency",
    "greedy_weighted",
    "greedy_energy",
]


def setup_style() -> None:
    plt.rcParams.update(
        {
            "font.family": ["PingFang SC", "Arial Unicode MS", "DejaVu Sans"],
            "axes.unicode_minus": False,
            "axes.edgecolor": "#d9d9d9",
            "axes.linewidth": 0.8,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "grid.linestyle": "-",
            "axes.axisbelow": True,
            "text.color": TEXT_PRIMARY,
            "axes.labelcolor": TEXT_PRIMARY,
            "xtick.color": TEXT_SECONDARY,
            "ytick.color": TEXT_SECONDARY,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.dpi": 200,
            "font.size": 10,
            "axes.titlesize": 11,
            "axes.titleweight": "normal",
            "legend.frameon": False,
            "legend.fontsize": 9,
        }
    )


def _mean(summary: pd.DataFrame, scenario: str, policy: str, metric: str) -> float:
    row = summary[(summary["scenario"] == scenario) & (summary["policy"] == policy) & (summary["metric"] == metric)]
    return float(row["mean"].iloc[0]) if len(row) else float("nan")


def fig1_delay_vs_load(summary: pd.DataFrame, out: Path) -> Path:
    policies = ["greedy_latency", "all_edge", "fifo_first_fit", "all_cloud", "greedy_weighted"]
    vehicles = [10, 20, 40]
    rates = [0.5, 1.0, 2.0]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.6), sharey=True)
    for ax, v in zip(axes, vehicles):
        for pol in policies:
            ys = [_mean(summary, f"v{v}_r{r:g}", pol, "avg_delay_s") for r in rates]
            ax.plot(
                rates,
                ys,
                color=POLICY_COLOR[pol],
                marker=POLICY_MARKER[pol],
                markersize=6,
                linewidth=2,
                label=POLICY_LABEL[pol],
            )
        ax.set_yscale("log")
        ax.set_yticks([0.2, 0.3, 0.4, 0.6, 1, 2, 3, 6])
        ax.set_yticklabels(["0.2", "0.3", "0.4", "0.6", "1", "2", "3", "6"])
        ax.yaxis.set_minor_formatter(NullFormatter())
        ax.set_xticks(rates)
        ax.set_xticklabels([f"{r:g}" for r in rates])
        ax.set_xlabel("到达率 (任务/车/s)")
        ax.set_title(f"{v} 辆车", color=TEXT_PRIMARY)
    axes[0].set_ylabel("平均端到端时延 (s, 对数轴)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=5, bbox_to_anchor=(0.5, 1.04))
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def fig2_condition_scenarios(summary: pd.DataFrame, out: Path) -> Path:
    policies = ["greedy_latency", "all_edge", "fifo_first_fit", "all_cloud", "greedy_weighted"]
    metrics = [("avg_delay_s", "平均端到端时延 (s, 对数轴)", True), ("completion_rate", "完成率", False)]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    n = len(policies)
    width = 0.8 / n
    xs = list(range(len(CONDITION_SCENARIOS)))
    for ax, (metric, ylabel, log_scale) in zip(axes, metrics):
        for i, pol in enumerate(policies):
            vals = [_mean(summary, sc, pol, metric) for sc in CONDITION_SCENARIOS]
            offsets = [x - 0.4 + width * (i + 0.5) for x in xs]
            ax.bar(
                offsets,
                vals,
                width=width * 0.9,
                color=POLICY_COLOR[pol],
                label=POLICY_LABEL[pol],
                edgecolor="white",
                linewidth=0.6,
            )
        if log_scale:
            ax.set_yscale("log")
            ax.set_yticks([0.2, 0.5, 1, 2, 5, 10, 20])
            ax.set_yticklabels(["0.2", "0.5", "1", "2", "5", "10", "20"])
            ax.yaxis.set_minor_formatter(NullFormatter())
        else:
            ax.set_ylim(0, 1.05)
        ax.set_xticks(xs)
        ax.set_xticklabels([CONDITION_LABELS[sc] for sc in CONDITION_SCENARIOS], fontsize=8.5)
        ax.set_ylabel(ylabel)
        ax.grid(axis="x", visible=False)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=5, bbox_to_anchor=(0.5, 1.05))
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def fig3_overload(summary: pd.DataFrame, out: Path) -> Path:
    scenario = "v40_r2"
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True)
    ys = list(range(len(ALL_POLICIES)))[::-1]
    panels = [("completion_rate", "完成率", "{:.1%}"), ("timeout_rate", "超时率", "{:.1%}")]
    for ax, (metric, title, fmt) in zip(axes, panels):
        vals = [_mean(summary, scenario, pol, metric) for pol in ALL_POLICIES]
        colors = [POLICY_COLOR["greedy_latency"] if pol == "greedy_latency" else NEUTRAL_GRAY for pol in ALL_POLICIES]
        ax.barh(ys, vals, height=0.62, color=colors)
        for y, v in zip(ys, vals):
            ax.text(v + 0.015, y, fmt.format(v), va="center", ha="left", fontsize=8.5, color=TEXT_SECONDARY)
        ax.set_xlim(0, 1.15)
        ax.set_title(title, color=TEXT_PRIMARY)
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels(ALL_POLICIES, color=TEXT_PRIMARY)
    fig.suptitle("极端过载场景 v40_r2（40 车 × 2.0 任务/车/s，10 seed 均值）", fontsize=11.5, y=1.0)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def fig4_tradeoff(summary: pd.DataFrame, out: Path) -> Path:
    scenarios = [("v40_r2", "极端过载 v40_r2"), ("cloud_weak", "云端弱 cloud_weak")]
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.2))
    # 每个子图的标签偏移（单位：点）与对齐，避免重叠/越界
    offsets = {
        "v40_r2": {
            "all_local": (6, 10, "left"),
            "all_edge": (-6, 10, "right"),
            "all_cloud": (0, -15, "center"),
            "random": (8, 2, "left"),
            "fifo_first_fit": (0, 11, "center"),
            "greedy_latency": (8, 8, "left"),
            "greedy_weighted": (0, 10, "center"),
            "greedy_energy": (-6, -15, "right"),
        },
        "cloud_weak": {
            "all_local": (6, 12, "left"),
            "all_edge": (8, 2, "left"),
            "all_cloud": (-8, 8, "right"),
            "random": (8, -2, "left"),
            "fifo_first_fit": (0, 11, "center"),
            "greedy_latency": (8, 4, "left"),
            "greedy_weighted": (-6, 10, "right"),
            "greedy_energy": (0, -16, "center"),
        },
    }
    limits = {
        "v40_r2": {"xticks": [1, 2, 5, 10], "xlim": (0.78, 13), "ylim": (40.5, 74)},
        "cloud_weak": {"xticks": [0.5, 1, 2, 5, 10, 20], "xlim": (0.5, 18), "ylim": (40.5, 62)},
    }
    for ax, (sc, title) in zip(axes, scenarios):
        for pol in ALL_POLICIES:
            x = _mean(summary, sc, pol, "avg_delay_s")
            y = _mean(summary, sc, pol, "total_energy_j") / 1000.0
            ax.scatter([x], [y], s=46, color=POLICY_COLOR["greedy_latency"], edgecolor="white", linewidth=1.2, zorder=3)
            dx, dy, ha = offsets[sc][pol]
            ax.annotate(
                pol,
                (x, y),
                xytext=(dx, dy),
                textcoords="offset points",
                fontsize=8,
                color=TEXT_PRIMARY,
                ha=ha,
                va="center",
            )
        lim = limits[sc]
        ax.set_xscale("log")
        ax.set_xticks(lim["xticks"])
        ax.set_xticklabels([f"{t:g}" for t in lim["xticks"]])
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set_xlim(*lim["xlim"])
        ax.set_ylim(*lim["ylim"])
        ax.set_xlabel("平均端到端时延 (s, 对数轴)")
        ax.set_title(title, color=TEXT_PRIMARY)
    axes[0].set_ylabel("总能耗 (kJ, 30 s)")
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def fig5_balance_cv(summary: pd.DataFrame, out: Path) -> Path:
    policies = ["greedy_latency", "all_edge", "fifo_first_fit", "random"]
    vehicles = [10, 20, 40]
    rates = [0.5, 1.0, 2.0]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.5), sharey=True)
    for ax, v in zip(axes, vehicles):
        for pol in policies:
            ys = [_mean(summary, f"v{v}_r{r:g}", pol, "rsu_utilization_cv") for r in rates]
            ax.plot(
                rates,
                ys,
                color=POLICY_COLOR[pol],
                marker=POLICY_MARKER[pol],
                markersize=6,
                linewidth=2,
                label=POLICY_LABEL[pol],
            )
        ax.set_xticks(rates)
        ax.set_xticklabels([f"{r:g}" for r in rates])
        ax.set_xlabel("到达率 (任务/车/s)")
        ax.set_title(f"{v} 辆车", color=TEXT_PRIMARY)
    axes[0].set_ylabel("RSU 利用率变异系数 CV")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=4, bbox_to_anchor=(0.5, 1.04))
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def generate_all(results_dir: str | Path = "results/phase4", output_dir: str | Path = "docs/figures") -> list[Path]:
    setup_style()
    results_dir = Path(results_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = pd.read_csv(results_dir / "summary.csv")
    producers = [
        ("fig1_delay_vs_load.png", fig1_delay_vs_load),
        ("fig2_condition_scenarios.png", fig2_condition_scenarios),
        ("fig3_overload_v40_r2.png", fig3_overload),
        ("fig4_tradeoff.png", fig4_tradeoff),
        ("fig5_balance_cv.png", fig5_balance_cv),
    ]
    paths = []
    for filename, fn in producers:
        paths.append(fn(summary, output_dir / filename))
        print(f"已生成: {output_dir / filename}")
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="生成论文图表")
    parser.add_argument("--results", default="results/phase4")
    parser.add_argument("--output", default="docs/figures")
    args = parser.parse_args()
    generate_all(args.results, args.output)


if __name__ == "__main__":
    main()
