"""Onglet Scatter : nuage de points interactif."""

from functools import partial

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.analysis import stat_columns
from moneyballer.charts.scatter import UID_IDX, draw_scatter, pareto_minimizes_x
from moneyballer.config import INTERNAL_COLS, SCORE_COL, STATS_COLS, VALUE_COL
from moneyballer.ui import state
from moneyballer.ui.filters import display_filters

CHART_KEY = "scatter_chart"
NO_COLOR = "—"
CATEGORY_COLORS = ["Division", "Preferred Foot", "Home-Grown Status"]

# st.plotly_chart ne transmet ni le zoom ni le clic droit.
_scatter_events = st.components.v2.component(
    "scatter_events",
    js="""
    export default function({data, setTriggerValue}) {
        let chart;
        function hover(event) {
            const uid = event.points[0]?.customdata?.[data.uidIndex];
            if (uid) chart.dataset.hoveredUid = uid;
            else unhover();
        }
        function unhover() {
            delete chart.dataset.hoveredUid;
        }
        function preventSelection(event) {
            // Plotly commence une sélection dès le mousedown, même avec le bouton droit.
            if (event.button === 2) event.stopPropagation();
        }
        function shortlist(event) {
            const hovered = chart.dataset.hoveredUid;
            if (!hovered) return;
            event.preventDefault();
            setTriggerValue("shortlist", hovered);
        }
        function save(event) {
            if (!Object.keys(event).some(key => /^[xy]axis\\.(range|autorange)/.test(key))) return;
            unhover();
            const {xaxis, yaxis} = chart.layout;
            setTriggerValue("zoom", [xaxis, yaxis].map(axis => axis.autorange ? null : axis.range));
        }
        function disconnect() {
            chart?.removeListener?.("plotly_relayout", save);
            chart?.removeListener?.("plotly_hover", hover);
            chart?.removeListener?.("plotly_unhover", unhover);
            chart?.removeEventListener("mousedown", preventSelection, true);
            chart?.removeEventListener("contextmenu", shortlist);
        }
        function connect() {
            if (chart?.isConnected) return;
            const next = document.querySelector(`.st-key-${data.key} .js-plotly-plot`);
            if (!next?.on) return;
            disconnect();
            chart = next;
            chart.on("plotly_relayout", save);
            chart.on("plotly_hover", hover);
            chart.on("plotly_unhover", unhover);
            chart.addEventListener("mousedown", preventSelection, true);
            chart.addEventListener("contextmenu", shortlist);
        }
        const observer = new MutationObserver(connect);
        observer.observe(document.body, {childList: true, subtree: true});
        connect();
        return () => {
            observer.disconnect();
            disconnect();
        };
    }
    """,
)


@st.fragment
def _interactions(visible: pd.DataFrame) -> None:
    # Un zoom ne doit pas recalculer les formules ni redessiner le graphique.
    event = _scatter_events(
        key="scatter_listener",
        data={"key": CHART_KEY, "uidIndex": UID_IDX},
        on_zoom_change=lambda: None,
        on_shortlist_change=lambda: None,
    )
    if event.zoom is not None:
        st.session_state["_scatter_zoom"] = event.zoom
    if event.shortlist is not None:
        # L'UID circule en texte pour préserver les identifiants 64 bits.
        matches = visible[visible["UID"].astype(str) == event.shortlist]
        if matches.empty:
            st.warning("Ce joueur ne figure plus parmi les points affichés.")
            return
        row = matches.iloc[0]
        state.add_to_shortlist(row["UID"], state.player_info(row))
        if row["UID"] in state.selection():
            st.rerun()
        state.show_flash()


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

    visible = display_filters(
        pop,
        [c for c in pop if c not in INTERNAL_COLS and c != "Name"],
        "scatter",
        "🔍 Filtres des points",
        "Les bornes portent sur les valeurs brutes ajustées. Seul le Scatter est filtré : "
        "les percentiles restent calculés sur la population de la barre latérale.",
    )
    if visible.empty:
        st.info("Aucun joueur ne correspond aux filtres des points.")
        return
    valid = np.isfinite(visible[x_col]) & np.isfinite(visible[y_col])
    if not valid.any():
        st.info("Aucun point à afficher pour ces axes.")
        return
    if not valid.all():
        visible = visible.loc[valid]
    with st.container(horizontal=True, vertical_alignment="center"):
        focus = st.button(
            "↗ Coin supérieur droit",
            help="Zoomer sur les valeurs supérieures aux médianes des deux axes.",
        )
        reset = st.button("Vue complète")
        st.caption(f"Points affichés : {len(visible)} sur {len(pop)}")

    fig = draw_scatter(
        visible,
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
        focus_top_right=focus,
        percentile_ref=pop,
    )
    axes = (st.session_state.get("_src_key"), x_col, y_col, pct_mode)
    axes_changed = st.session_state.get("_scatter_axes") != axes
    if reset or axes_changed:
        st.session_state["_scatter_axes"] = axes
        st.session_state.pop("_scatter_zoom", None)
    # Réappliquer le cadrage même si seul un zoom manuel a changé côté navigateur.
    if focus or reset or axes_changed:
        st.session_state["_scatter_revision"] = st.session_state.get("_scatter_revision", 0) + 1
    fig.update_layout(uirevision=st.session_state["_scatter_revision"])
    if focus:
        st.session_state["_scatter_zoom"] = (fig.layout.xaxis.range, fig.layout.yaxis.range)
    elif zoom := st.session_state.get("_scatter_zoom"):
        fig.update_xaxes(range=zoom[0])
        fig.update_yaxes(range=zoom[1])
    st.plotly_chart(
        fig,
        key=CHART_KEY,
        config={"doubleClick": "autosize"},
        on_select=partial(_on_select, CHART_KEY),
        selection_mode=("points", "box", "lasso"),
    )
    _interactions(visible)
    st.caption(
        "Clic gauche : ouvrir dans Analyse · Clic droit : ajouter à la shortlist · "
        "Lasso ou rectangle : ajouter à la comparaison."
    )
