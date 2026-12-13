"""Graphique « pizza » en percentiles, groupé par catégories."""

import textwrap

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

from moneyballer.charts.radar import BG
from moneyballer.config import CATEGORY_COLORS


def draw_pizza(items: list[dict], ax=None, figsize=(7, 7.4)) -> plt.Figure:
    """items : [{category, stat, pct (0-100), text}] dans l'ordre d'affichage."""
    if ax is None:
        fig = plt.figure(figsize=figsize)
        ax = fig.add_subplot(projection="polar")
    fig = ax.figure
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    ax.set_theta_offset(np.pi / 2)
    ax.set_theta_direction(-1)

    categories = list(dict.fromkeys(it["category"] for it in items))
    colors = {
        cat: CATEGORY_COLORS[i % len(CATEGORY_COLORS)] for i, cat in enumerate(categories)
    }
    n = len(items)
    angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
    width = 2 * np.pi / n * 0.94
    pcts = np.array([it["pct"] for it in items], dtype=float)

    ax.bar(angles, np.full(n, 100), width=width, color="#1a1a28", edgecolor="#2a2a3a")
    ax.bar(
        angles,
        np.nan_to_num(pcts),
        width=width,
        color=[colors[it["category"]] for it in items],
        alpha=0.85,
        edgecolor=BG,
        linewidth=1.5,
    )
    for angle, pct, it in zip(angles, pcts, items):
        if np.isnan(pct):
            continue
        ax.text(
            angle,
            max(pct - 12, 10),
            it["text"],
            ha="center",
            va="center",
            fontsize=8,
            fontweight="bold",
            color="#ffffff",
            bbox=dict(boxstyle="round,pad=0.2", fc=BG, ec="none", alpha=0.6),
        )

    ax.set_xticks(angles)
    ax.set_xticklabels(
        [textwrap.fill(it["stat"], 14) for it in items], color="#aaaaaa", size=7.5
    )
    ax.tick_params(axis="x", pad=10)
    ax.set_yticks([25, 50, 75])
    ax.set_yticklabels([])
    ax.yaxis.grid(color="#2a2a3a", linestyle="--", linewidth=0.6)
    ax.xaxis.grid(False)
    ax.spines["polar"].set_visible(False)
    ax.set_ylim(0, 100)
    ax.legend(
        handles=[Patch(color=colors[c], label=c) for c in categories],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.06),
        ncol=min(len(categories), 3),
        facecolor="#16161e",
        edgecolor="#2a2a3a",
        labelcolor="#e0e0e0",
        fontsize=8,
    )
    return fig
