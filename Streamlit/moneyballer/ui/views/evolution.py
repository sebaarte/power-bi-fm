"""Vue Évolution : progression des joueurs entre deux exports."""

import json
import os
from datetime import datetime
from functools import partial

import pandas as pd
import streamlit as st

from moneyballer.analysis import smooth_rates, stat_columns
from moneyballer.config import SCORE_COL
from moneyballer.data.adjustments import apply_adjustments
from moneyballer.data.loader import build_dataset, is_lab_only, load_from_path, recent_exports
from moneyballer.data.metrics import apply_formulas
from moneyballer.scouting import evolution_table
from moneyballer.ui import state
from moneyballer.ui.components import section_title

UP = "📈 Progressions"
DOWN = "📉 Régressions"
TOP_N = 30
TABLE_KEY = "evo_table"


@st.cache_data(show_spinner="Préparation de l'export…", max_entries=8)
def _export_dataset(
    path: str,
    mtime: float,
    adj_df: pd.DataFrame,
    ligue_mod: tuple,
    min_mins: int,
    smooth_k: float,
    formulas_json: str,
    by_position: bool,
) -> pd.DataFrame:
    """Export ajusté, filtré par minutes, lissé et noté comme la population courante."""
    df = build_dataset([load_from_path(path)])
    if is_lab_only(df):
        raise ValueError("Choisis deux exports de carrière, sans simulation ni complément Stats Lab.")
    df = apply_adjustments(df, adj_df, dict(ligue_mod))
    if "Mins" in df.columns:
        df = df[df["Mins"] >= min_mins]
    if smooth_k:
        df = smooth_rates(df, smooth_k)
    return apply_formulas(df.copy(), json.loads(formulas_json), by_position)


def _label(path: str) -> str:
    stamp = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d/%m/%Y %H:%M")
    return f"{os.path.basename(path)} ({stamp})"


def _on_select(key: str, uids: list) -> None:
    event = st.session_state.get(key)
    rows = (event or {}).get("selection", {}).get("rows", [])
    state.add_to_selection([uids[i] for i in rows if i < len(uids)])


def render(ctx: state.Ctx) -> None:
    exports = recent_exports()
    if len(exports) < 2:
        st.info(
            "Il faut au moins deux exports CSV dans le dossier output_files pour "
            "comparer l'évolution des joueurs."
        )
        return

    state.ensure_option("evo_new", exports, exports[0])
    state.ensure_option("evo_old", exports, exports[1])
    c_old, c_new = st.columns(2)
    old_path = c_old.selectbox("Export de départ", exports, key="evo_old", format_func=_label)
    new_path = c_new.selectbox("Export d'arrivée", exports, key="evo_new", format_func=_label)
    if old_path == new_path:
        st.warning("Choisis deux exports différents.")
        return

    ss = st.session_state
    args = (
        ss.adj_df,
        tuple(sorted(ss.ligue_mod.items())),
        int(ss.get("min_mins", 0)),
        float(ss.get("smooth_k", 0)) if ss.get("smooth_on") else 0.0,
        json.dumps(ss.custom_cols, sort_keys=True),
        ctx.by_position,
    )
    try:
        old = _export_dataset(old_path, os.path.getmtime(old_path), *args)
        new = _export_dataset(new_path, os.path.getmtime(new_path), *args)
    except ValueError as exc:
        st.error(str(exc))
        return

    formula_names = [f["name"] for f in ctx.formulas if f["name"] in new.columns]
    metrics = formula_names + [
        c for c in stat_columns(new) if c in old.columns and c not in formula_names
    ]
    default = formula_names[0] if formula_names else SCORE_COL
    state.ensure_option("evo_metric", metrics, default)
    state.ensure_option("evo_direction", [UP, DOWN])
    c_metric, c_dir = st.columns([3, 2])
    metric = c_metric.selectbox("Métrique", metrics, key="evo_metric")
    direction = c_dir.radio("Tri", [UP, DOWN], key="evo_direction", horizontal=True)

    table = evolution_table(old, new, metric, uids=ctx.pop["UID"])
    if table.empty:
        st.info("Aucun joueur de la population filtrée n'est présent dans les deux exports.")
        return

    config = {
        "Δ": st.column_config.NumberColumn("Δ", format="%+.2f"),
        "Δ %": st.column_config.NumberColumn("Δ %", format="%+.0f %%"),
        "Δ min": st.column_config.NumberColumn("Δ min", format="%+.0f"),
        "Avant": st.column_config.NumberColumn("Avant", format="%.2f"),
        "Après": st.column_config.NumberColumn("Après", format="%.2f"),
    }
    display = ["Name", "Club", "Age", "Mins", "Avant", "Après", "Δ", "Δ %", "Δ min"]

    selected = table[table["UID"].isin(ctx.selected)]
    if not selected.empty:
        section_title("Joueurs sélectionnés")
        st.dataframe(
            selected[[c for c in display if c in selected.columns]],
            hide_index=True,
            column_config=config,
        )

    ranked = table.sort_values("Δ", ascending=direction == DOWN).head(TOP_N)
    section_title(f"{direction} — {metric} (top {TOP_N} sur {len(table)} joueurs)")
    key = f"{TABLE_KEY}_{hash((metric, direction, old_path, new_path))}"
    st.dataframe(
        ranked[[c for c in display if c in ranked.columns]],
        key=key,
        hide_index=True,
        column_config=config,
        on_select=partial(_on_select, key, ranked["UID"].tolist()),
        selection_mode="multi-row",
    )
    st.caption(
        "Joueurs de la population filtrée présents dans les deux exports, avec le "
        "minimum de minutes dans chacun. Les scores de formule sont recalculés sur "
        "chaque export. Coche une ligne pour ajouter le joueur à la sélection."
    )
