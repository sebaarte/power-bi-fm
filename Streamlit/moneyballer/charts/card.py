"""Fiche joueur exportable (PNG / PDF)."""

import matplotlib.pyplot as plt
import numpy as np

from moneyballer.charts.pizza import draw_pizza
from moneyballer.charts.radar import BG

TEXT = "#e0e0e0"
MUTED = "#888888"


def draw_player_card(
    header: dict,
    pizza_items: list[dict],
    roles: list[dict],
    strengths: list[tuple[str, float]],
    weaknesses: list[tuple[str, float]],
) -> plt.Figure:
    """header : {name, subtitle, details} ; roles : [{name, score, pct}]."""
    fig = plt.figure(figsize=(11.7, 8.3))
    fig.patch.set_facecolor(BG)
    fig.text(0.04, 0.95, header["name"], fontsize=24, fontweight="bold", color="#ffffff")
    fig.text(0.04, 0.915, header["subtitle"], fontsize=11, color=TEXT)
    fig.text(0.04, 0.885, header["details"], fontsize=9, color=MUTED)

    grid = fig.add_gridspec(2, 2, left=0.04, right=0.97, top=0.84, bottom=0.06,
                            width_ratios=[1.15, 1], hspace=0.35, wspace=0.25)
    if pizza_items:
        draw_pizza(pizza_items, ax=fig.add_subplot(grid[:, 0], projection="polar"))

    ax_roles = fig.add_subplot(grid[0, 1])
    _roles_bars(ax_roles, roles)

    ax_text = fig.add_subplot(grid[1, 1])
    ax_text.axis("off")
    _text_list(ax_text, 0.0, "FORCES", strengths, "#00e676")
    _text_list(ax_text, 0.52, "FAIBLESSES", weaknesses, "#ff4d4d")
    return fig


def _roles_bars(ax, roles: list[dict]) -> None:
    ax.set_facecolor(BG)
    ax.set_title("SCORES DE RÔLE (/100)", loc="left", color=MUTED, fontsize=10)
    if not roles:
        ax.axis("off")
        ax.text(0, 0.5, "Aucun rôle associé à ses postes", color=MUTED)
        return
    roles = roles[:8]
    # Hauteur fixe des barres, même avec peu de rôles
    slots = max(len(roles), 6)
    y = np.arange(slots - 1, slots - 1 - len(roles), -1)
    scores = [r["score"] for r in roles]
    ax.barh(y, [100] * len(roles), color="#1a1a28", height=0.6)
    ax.barh(y, scores, color="#00bfff", height=0.6)
    for yi, r in zip(y, roles):
        ax.text(2, yi, r["name"], va="center", color="#ffffff", fontsize=9, fontweight="bold")
        ax.text(98, yi, f"{r['score']:.0f}  ·  P{r['pct']:.0f}", va="center", ha="right",
                color=TEXT, fontsize=8)
    ax.set_xlim(0, 100)
    ax.set_ylim(-0.5, slots - 0.5)
    ax.set_yticks([])
    ax.set_xticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)


def _text_list(ax, x: float, title: str, items, color: str) -> None:
    ax.text(x, 1.0, title, color=color, fontsize=10, fontweight="bold", va="top")
    for i, (stat, pct) in enumerate(items):
        ax.text(x, 0.86 - i * 0.13, f"{stat}", color=TEXT, fontsize=9, va="top")
        ax.text(x + 0.42, 0.86 - i * 0.13, f"P{pct:.0f}", color=color, fontsize=9,
                va="top", ha="right")
