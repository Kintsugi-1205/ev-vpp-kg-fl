"""Visualize final EV-VPP knowledge graph and learned episode embeddings."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import pandas as pd
import torch
from matplotlib.lines import Line2D
from sklearn.decomposition import PCA

from kg_model.data import EpisodeKGDataset, load_kg_data
from kg_model.models import EpisodeKGModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]
KG_DIR = PROJECT_ROOT / "data" / "kg"
OUTPUT_DIR = PROJECT_ROOT / "output_viz" / "kg_model"

NODE_COLORS = {
    "Episode": "#2F6BFF",
    "Charger": "#1F9D55",
    "Zone": "#E0A106",
    "TimeSlot": "#8B5CF6",
    "TariffPeriod": "#EF4444",
    "ChargerType": "#14B8A6",
    "SOCLevel": "#F97316",
    "Weather": "#64748B",
    "DayType": "#06B6D4",
    "FlexibilityClass": "#A855F7",
}

SCENARIO_COLORS = {
    "Commercial": "#2F6BFF",
    "Highway": "#1F9D55",
    "Office": "#E0A106",
    "Residential": "#EF4444",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Visualize EV-VPP KG and model embeddings.")
    parser.add_argument(
        "--model",
        choices=["centralized", "federated"],
        default="federated",
        help="Model checkpoint used for embedding visualization.",
    )
    parser.add_argument("--max-episodes", type=int, default=60, help="Episode nodes sampled for KG topology plot.")
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def sample_episode_nodes(attrs: pd.DataFrame, max_episodes: int, seed: int) -> list[str]:
    rng = np.random.default_rng(seed)
    samples = []
    per_group = max(1, max_episodes // max(1, attrs["Scenario"].nunique() * 2))
    for _, group in attrs.groupby(["Scenario", "Flexible_Label"], sort=True):
        node_ids = group["node_id"].to_numpy()
        take = min(per_group, len(node_ids))
        if take > 0:
            samples.extend(rng.choice(node_ids, size=take, replace=False).tolist())

    if len(samples) < max_episodes:
        remaining = attrs[~attrs["node_id"].isin(samples)]["node_id"].to_numpy()
        take = min(max_episodes - len(samples), len(remaining))
        if take > 0:
            samples.extend(rng.choice(remaining, size=take, replace=False).tolist())
    return samples[:max_episodes]


def build_subgraph(nodes: pd.DataFrame, edges: pd.DataFrame, episode_nodes: list[str]) -> nx.MultiDiGraph:
    episode_edges = edges[edges["source"].isin(episode_nodes)].copy()
    selected_chargers = episode_edges.loc[episode_edges["target_type"] == "Charger", "target"].unique()
    charger_zone_edges = edges[
        (edges["source"].isin(selected_chargers))
        & (edges["source_type"] == "Charger")
        & (edges["relation"] == "located_in")
    ].copy()
    selected_edges = pd.concat([episode_edges, charger_zone_edges], ignore_index=True).drop_duplicates(
        ["source", "relation", "target"]
    )

    selected_node_ids = set(selected_edges["source"]).union(set(selected_edges["target"])).union(episode_nodes)
    selected_nodes = nodes[nodes["node_id"].isin(selected_node_ids)]

    graph = nx.MultiDiGraph()
    for _, row in selected_nodes.iterrows():
        graph.add_node(row["node_id"], node_type=row["node_type"])
    for _, row in selected_edges.iterrows():
        if row["source"] in graph and row["target"] in graph:
            graph.add_edge(row["source"], row["target"], relation=row["relation"])
    return graph


def draw_kg_topology(model_name: str, max_episodes: int, seed: int) -> Path:
    nodes = pd.read_csv(KG_DIR / "nodes.csv")
    edges = pd.read_csv(KG_DIR / "edges.csv")
    attrs = pd.read_csv(KG_DIR / "episode_node_attributes.csv")
    episode_nodes = sample_episode_nodes(attrs, max_episodes=max_episodes, seed=seed)
    graph = build_subgraph(nodes, edges, episode_nodes)

    pos = nx.spring_layout(graph, seed=seed, k=0.55, iterations=120)
    node_types = nx.get_node_attributes(graph, "node_type")
    node_colors = [NODE_COLORS.get(node_types.get(node, ""), "#94A3B8") for node in graph.nodes]
    node_sizes = [230 if node_types.get(node) == "Episode" else 105 for node in graph.nodes]

    plt.figure(figsize=(18, 13))
    nx.draw_networkx_edges(
        graph,
        pos,
        arrows=True,
        arrowstyle="-|>",
        arrowsize=8,
        alpha=0.20,
        width=0.8,
        edge_color="#475569",
        connectionstyle="arc3,rad=0.04",
    )
    nx.draw_networkx_nodes(
        graph,
        pos,
        node_color=node_colors,
        node_size=node_sizes,
        linewidths=0.8,
        edgecolors="#0F172A",
        alpha=0.92,
    )

    labels = {
        node: node.replace("Episode_", "Ep_")
        for node in graph.nodes
        if node_types.get(node) != "Episode" or len(graph.nodes) <= 100
    }
    nx.draw_networkx_labels(graph, pos, labels=labels, font_size=6, font_family="sans-serif")

    legend_handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            label=node_type,
            markerfacecolor=color,
            markeredgecolor="#0F172A",
            markersize=8,
        )
        for node_type, color in NODE_COLORS.items()
        if node_type in set(node_types.values())
    ]
    plt.legend(handles=legend_handles, loc="upper left", frameon=True, fontsize=9)
    plt.title(
        f"EV-VPP Final Knowledge Graph ({model_name}, sampled {len(episode_nodes)} episodes)",
        fontsize=15,
        pad=14,
    )
    plt.axis("off")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{model_name}_final_kg_graph.png"
    plt.tight_layout()
    plt.savefig(output_path, dpi=220)
    plt.close()
    return output_path


def model_checkpoint(model_name: str) -> Path:
    filename = "centralized_kg_model.pt" if model_name == "centralized" else "federated_kg_model.pt"
    return OUTPUT_DIR / filename


@torch.no_grad()
def draw_episode_embeddings(model_name: str) -> Path | None:
    checkpoint = model_checkpoint(model_name)
    if not checkpoint.exists():
        print(f"[visualize] skip embedding plot, checkpoint not found: {checkpoint}")
        return None

    bundle = load_kg_data()
    dataset = EpisodeKGDataset(bundle, np.arange(len(bundle.frame)))
    model = EpisodeKGModel(
        numeric_dim=bundle.numeric_dim,
        relation_cardinalities=bundle.relation_cardinalities,
    )
    model.load_state_dict(torch.load(checkpoint, map_location="cpu"))
    model.eval()

    outputs = model(dataset.numeric, dataset.relations)
    embeddings = outputs["embedding"].cpu().numpy()
    coords = PCA(n_components=2, random_state=42).fit_transform(embeddings)

    frame = bundle.frame.copy()
    frame["x"] = coords[:, 0]
    frame["y"] = coords[:, 1]

    plt.figure(figsize=(12, 9))
    for scenario, group in frame.groupby("Scenario", sort=True):
        flexible = group[group["Flexible_Label"] == 1]
        non_flexible = group[group["Flexible_Label"] == 0]
        color = SCENARIO_COLORS.get(scenario, "#64748B")
        plt.scatter(
            non_flexible["x"],
            non_flexible["y"],
            s=34,
            color=color,
            alpha=0.45,
            marker="o",
            label=f"{scenario} NonFlexible",
        )
        if not flexible.empty:
            plt.scatter(
                flexible["x"],
                flexible["y"],
                s=72,
                color=color,
                alpha=0.90,
                marker="^",
                edgecolors="#111827",
                linewidths=0.6,
                label=f"{scenario} Flexible",
            )

    plt.title(f"EV-VPP Episode Embeddings ({model_name} KG model)", fontsize=14)
    plt.xlabel("PC1")
    plt.ylabel("PC2")
    plt.grid(alpha=0.18)
    plt.legend(loc="best", fontsize=8, ncol=2)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{model_name}_episode_embedding_map.png"
    plt.tight_layout()
    plt.savefig(output_path, dpi=220)
    plt.close()
    return output_path


def main() -> None:
    args = parse_args()
    graph_path = draw_kg_topology(args.model, args.max_episodes, args.seed)
    embedding_path = draw_episode_embeddings(args.model)
    print(f"[visualize] wrote {graph_path}")
    if embedding_path:
        print(f"[visualize] wrote {embedding_path}")


if __name__ == "__main__":
    main()
