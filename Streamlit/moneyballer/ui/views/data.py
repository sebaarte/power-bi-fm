"""Vue Data : radar, scatter et tableau sur la population filtrée."""

import pandas as pd
import streamlit as st

from moneyballer.config import STATS_COLS
from moneyballer.ui import state
from moneyballer.ui.views import radar, scatter, table

CHART_RADAR = "📡 Radar"
CHART_SCATTER = "📊 Scatter"
CHART_TABLE = "📋 Tableau"
CHARTS = [CHART_RADAR, CHART_SCATTER, CHART_TABLE]


def render(ctx: state.Ctx) -> None:
    _info_bar(ctx.pop)

    missing = [c for c in STATS_COLS if c not in ctx.pop.columns]
    if missing:
        st.error(f"Colonnes manquantes : {', '.join(missing)}")
        return

    state.ensure("pct_mode", False)
    pct_mode = st.checkbox(
        "📐 Mode percentile (recalculé sur la population filtrée)", key="pct_mode"
    )
    players = ctx.players()

    state.ensure_option("chart_type", CHARTS)
    chart_type = st.radio(
        "Type de graphique",
        CHARTS,
        horizontal=True,
        key="chart_type",
        label_visibility="collapsed",
    )
    if chart_type == CHART_RADAR:
        radar.render(ctx, players, pct_mode)
    elif chart_type == CHART_SCATTER:
        scatter.render(ctx, players, pct_mode)
    else:
        table.render(ctx, pct_mode)


def _info_bar(pop: pd.DataFrame) -> None:
    combos = st.session_state.get("pos_sel_combos", set())
    pos_str = ""
    if combos:
        mode = st.session_state.get("pos_filter_mode", "OU")
        pos_str = f" · Poste ({mode}) : " + ", ".join(
            (p if s is None else f"{p}({s})") for p, s in sorted(combos)
        )
    st.markdown(
        f"<p style='color:#555; font-size:13px; margin-top:4px'>"
        f"{len(pop)} joueurs · Ajustements par club{pos_str}"
        f"</p>",
        unsafe_allow_html=True,
    )
