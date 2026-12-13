"""Petits composants HTML / helpers de widgets réutilisés par les vues."""

from html import escape

import matplotlib.pyplot as plt
import streamlit as st

from moneyballer.analysis import reliability
from moneyballer.charts.radar import figure_bytes


def section_title(text: str, margin_top: int | None = None) -> None:
    style = f" style='margin-top:{margin_top}px'" if margin_top is not None else ""
    st.markdown(
        f"<div class='section-title'{style}>{escape(text)}</div>",
        unsafe_allow_html=True,
    )


def player_tag(label: str, color: str) -> str:
    return (
        f"<span class='player-tag' style='background:{color}22; color:{color};"
        f" border:1px solid {color}55'>{escape(label)}</span>"
    )


def metric_card(label: str, value, font_size: int | None = None) -> str:
    style = f" style='font-size:{font_size}px'" if font_size else ""
    return (
        f"<div class='metric-card'><div class='metric-label'>{escape(label)}</div>"
        f"<div class='metric-value'{style}>{escape(str(value))}</div></div>"
    )


def reliability_badge(mins) -> str:
    label, color = reliability(mins)
    return player_tag(f"● {label} · {mins:.0f} min", color)


def show_figure(fig: plt.Figure, file_name: str, key: str, label: str = "⬇ PNG") -> None:
    """Affiche une figure matplotlib avec un bouton d'export PNG, puis la libère."""
    st.pyplot(fig)
    st.download_button(
        label,
        data=figure_bytes(fig),
        file_name=f"{file_name}.png",
        mime="image/png",
        key=key,
        on_click="ignore",
    )
    plt.close(fig)


def safe_name(text: str) -> str:
    """Nom de fichier sans caractères problématiques."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(text)).strip("_")
