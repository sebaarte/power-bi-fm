"""Onglet Scatter : nuage de points interactif."""

from functools import partial

import streamlit as st

from moneyballer.analysis import stat_columns
from moneyballer.charts.scatter import UID_IDX, draw_scatter, pareto_minimizes_x
from moneyballer.config import SCORE_COL, STATS_COLS, VALUE_COL
from moneyballer.ui import state

CHART_KEY = "scatter_chart"
NO_COLOR = "—"
CATEGORY_COLORS = ["Division", "Preferred Foot", "Home-Grown Status"]


def _on_select(key: str) -> None:
    """Un clic ouvre la fiche ; une sélection de zone reste une comparaison."""
    selection = st.session_state.get(key, {}).get("selection", {})
    uids = []
    for point in selection.get("points", []):
        data = point.get("customdata")
        if data and len(data) > UID_IDX:
            uids.append(int(data[UID_IDX]))
    # Un joueur peut figurer sur plusieurs traces (population, Pareto, sélection).
    unique = list(dict.fromkeys(uids))
    if len(unique) == 1 and not (selection.get("box") or selection.get("lasso")):
        state.open_analysis(unique[0])
    elif unique:
        state.add_to_selection(unique)


def render(ctx: state.Ctx, players: list[dict], pct_mode: bool) -> None:
    pop = ctx.pop
    cols = [c for c in stat_columns(pop) if c != "Mins"]
    state.ensure_option("scatter_x", cols, STATS_COLS[0])
    state.ensure_option("scatter_y", cols, SCORE_COL)

    c_x, c_y = st.columns(2)
    with c_x:
        x_col = st.selectbox("Axe X", options=cols, key="scatter_x")
    with c_y:
        y_col = st.selectbox("Axe Y", options=cols, key="scatter_y")

    color_options = (
        [NO_COLOR] + [c for c in CATEGORY_COLORS if c in pop.columns] + cols
    )
    state.ensure_option("scatter_color", color_options)
    for key in ("scatter_size", "scatter_reliability", "scatter_pareto", "show_outliers"):
        state.ensure(key, False)
    state.ensure("outlier_k", 1.5)

    c_color, c_opts, c_out = st.columns([2, 2, 2])
    with c_color:
        color_by = st.selectbox("🎨 Couleur", color_options, key="scatter_color")
    with c_opts:
        size_by = st.checkbox("⚪ Taille ∝ minutes", key="scatter_size")
        rel = st.checkbox(
            "🌫️ Transparence selon la fiabilité",
            key="scatter_reliability",
            help="Plus un joueur a peu de minutes, plus son point est transparent.",
        )
        minimize_x = pareto_minimizes_x(x_col)
        pareto = st.checkbox(
            "📈 Frontière de Pareto",
            key="scatter_pareto",
            help=(
                f"Joueurs qu'aucun autre ne bat à la fois sur Y (plus haut) et sur X "
                f"({'plus bas' if minimize_x else 'plus haut'}). "
                f"Idéal avec X = {VALUE_COL} pour repérer les bonnes affaires."
            ),
        )
    with c_out:
        show_outliers = st.checkbox("🔍 Détecter les outliers", key="show_outliers")
        outlier_k = st.slider(
            "Sensibilité (× IQR)",
            min_value=0.5,
            max_value=3.0,
            step=0.1,
            key="outlier_k",
            disabled=not show_outliers,
            help="1.5 = outliers classiques · 3.0 = extrêmes seulement",
        )

    fig = draw_scatter(
        pop,
        x_col,
        y_col,
        players,
        pct_mode,
        show_outliers,
        outlier_k,
        color_by=None if color_by == NO_COLOR else color_by,
        size_by_minutes=size_by,
        reliability_opacity=rel,
        pareto=pareto,
        minimize_x=minimize_x,
    )
    st.plotly_chart(
        fig,
        key=CHART_KEY,
        on_select=partial(_on_select, CHART_KEY),
        selection_mode=("points", "box", "lasso"),
    )
    st.caption(
        "Clique sur un point pour ouvrir le joueur dans Analyse. "
        "Utilise le lasso ou le rectangle pour ajouter des joueurs à la comparaison."
    )
