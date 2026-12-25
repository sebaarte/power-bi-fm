"""Onglet Tableau : liste filtrable, synchronisée avec la sélection de joueurs."""

from functools import partial

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.analysis import age_bracket, pct_rank, stat_columns
from moneyballer.config import VALUE_COL, WAGE_COL
from moneyballer.ui import state

FIXED_COLS = [
    "Name",
    "Club",
    "Position",
    "Age",
    "Nat",
    "Mins",
    "Apps",
    VALUE_COL,
    WAGE_COL,
]
NO_TEMPLATE = "— Aucun —"
RANK_COL = "Rang"
PER_MILLION_COL = "Score / M€"
AGE_PCT_COL = "Pct. tranche d'âge"
ACTION_COL = "_analyse"


def render(ctx: state.Ctx, pct_mode: bool) -> None:
    pop = ctx.pop
    num_cols = stat_columns(pop)
    active = _formula_picker(ctx, num_cols)

    state.ensure_multi("tbl_extra_cols", num_cols)
    extra_cols = st.multiselect(
        "Colonnes supplémentaires", options=num_cols, key="tbl_extra_cols"
    )

    fixed = [c for c in FIXED_COLS if c in pop.columns]
    stat_cols = [c for c in extra_cols if c not in fixed]
    if active and active not in stat_cols:
        stat_cols = [active] + stat_cols
    all_cols = fixed + stat_cols

    df = pop[[c for c in all_cols if c in pop.columns]].copy()
    pct_cols = [c for c in stat_cols if pd.api.types.is_numeric_dtype(pop[c]) and c != active]
    if pct_mode:
        for c in pct_cols:
            df[c] = pct_rank(pop[c], pop[c]) * 100

    if active:
        df = _rank_by_formula(df, pop, active)
        all_cols = [RANK_COL] + all_cols + [PER_MILLION_COL, AGE_PCT_COL]

    view = _apply_table_filters(df, all_cols)
    uids = pop.loc[view.index, "UID"].tolist()
    selected = set(state.selection())
    checked = [i for i, uid in enumerate(uids) if uid in selected]
    # La colonne d'action reste hors des filtres et de l'export CSV.
    display = view.copy()
    display.insert(0, ACTION_COL, "🔎")
    # Streamlit refuse les Styler au-delà de la limite de cellules de pandas.
    styled = display
    if display.size <= pd.get_option("styler.render.max_elements"):
        styled = display.style.set_properties(
            subset=[ACTION_COL], **{"background-color": "#19384c", "color": "#86daff"}
        )
        if checked:
            styled.set_properties(
                subset=(view.index[checked], view.columns),
                **{"background-color": "#fffde7", "color": "#1a1a1a"},
            )

    # Au retour d'Analyse, Streamlit recrée la grille : restaurer les cases cochées.
    key = f"tbl_df_{hash(tuple(uids))}"
    event = st.dataframe(
        styled,
        key=key,
        hide_index=True,
        on_select=partial(_on_select, key, uids),
        selection_mode=["multi-row", "single-cell"],
        selection_default={"selection": {"rows": checked}},
        column_config=_column_config(pct_cols if pct_mode else [], active),
    )
    st.session_state["_tbl_prev_rows"] = event.selection.rows
    c_cap, c_dl = st.columns([4, 1], vertical_alignment="center")
    c_cap.caption(
        f"{len(view)} joueurs · Coche ou décoche une ligne pour modifier la comparaison."
    )
    c_dl.download_button(
        "⬇ Exporter CSV",
        data=view.to_csv(index=False, sep=";").encode("utf-8-sig"),
        file_name="moneyballer_tableau.csv",
        mime="text/csv",
        key="dl_table_csv",
        on_click="ignore",
    )


def _rank_by_formula(df: pd.DataFrame, pop: pd.DataFrame, active: str) -> pd.DataFrame:
    """Tri par formule, rang, score par M€ et percentile dans la tranche d'âge."""
    df = df.sort_values(active, ascending=False, na_position="last")
    df.insert(0, RANK_COL, np.arange(1, len(df) + 1))
    if VALUE_COL in pop.columns:
        value = pop.loc[df.index, VALUE_COL]
        df[PER_MILLION_COL] = pop.loc[df.index, active] / value.where(value > 0)
    if "Age" in pop.columns:
        brackets = pop["Age"].apply(age_bracket)
        pct = pop.groupby(brackets)[active].transform(lambda s: pct_rank(s, s)) * 100
        df[AGE_PCT_COL] = pct.loc[df.index]
    return df


def _column_config(pct_cols: list[str], active: str | None) -> dict:
    config = {
        c: st.column_config.NumberColumn(c, format="%.1f %%") for c in pct_cols
    }
    config[ACTION_COL] = st.column_config.TextColumn(
        "Analyse", width=85, pinned=True, alignment="center", help="Ouvrir dans Analyse"
    )
    config[VALUE_COL] = st.column_config.NumberColumn(VALUE_COL, format="%.1f M€")
    config[WAGE_COL] = st.column_config.NumberColumn(WAGE_COL, format="%.1f K€")
    if active:
        config[active] = st.column_config.ProgressColumn(
            active, min_value=0, max_value=100, format="%.0f"
        )
        config[PER_MILLION_COL] = st.column_config.NumberColumn(
            PER_MILLION_COL,
            format="%.1f",
            help="Points de score par million d'euros de valeur : rapport qualité/prix.",
        )
        config[AGE_PCT_COL] = st.column_config.NumberColumn(
            AGE_PCT_COL,
            format="%.0f %%",
            help="Percentile du score parmi les joueurs de la même tranche d'âge.",
        )
    return config


def _on_select(key: str, uids: list) -> None:
    """Ouvre la fiche par UID sans toucher aux cases de comparaison."""
    selection = st.session_state.get(key, {}).get("selection", {})
    cells = selection.get("cells", [])
    if cells:
        index, col = cells[0]
        if col == ACTION_COL and 0 <= index < len(uids):
            state.open_analysis(uids[index])
        return
    rows = list(selection.get("rows", []))
    prev = st.session_state.get("_tbl_prev_rows", [])
    added = [uids[i] for i in rows if i not in prev and i < len(uids)]
    removed = [uids[i] for i in prev if i not in rows and i < len(uids)]
    state.remove_from_selection(removed)
    state.add_to_selection(added)


def _apply_template(templates: dict) -> None:
    tpl = templates.get(st.session_state.get("tbl_template"))
    if tpl:
        st.session_state["tbl_extra_cols"] = [c["col"] for c in tpl["components"]]


def _formula_picker(ctx: state.Ctx, num_cols: list[str]) -> str | None:
    """Retourne la formule active ; « Appliquer » charge ses composantes en colonnes."""
    templates = {f["name"]: f for f in ctx.formulas if f["name"] in num_cols}
    if not templates:
        return None
    options = [NO_TEMPLATE] + list(templates)
    state.ensure_option("tbl_template", options)
    c_sel, c_btn = st.columns([4, 1], vertical_alignment="bottom")
    with c_sel:
        chosen = st.selectbox(
            "📋 Formule (tri, rang, qualité/prix)",
            options=options,
            key="tbl_template",
        )
    with c_btn:
        st.button(
            "Afficher ses stats",
            key="btn_apply_tbl_tpl",
            disabled=chosen == NO_TEMPLATE,
            on_click=_apply_template,
            args=(templates,),
            help="Ajoute les composantes de la formule en colonnes.",
        )
    return None if chosen == NO_TEMPLATE else chosen


def _column_filter(df: pd.DataFrame, col: str) -> tuple:
    if pd.api.types.is_numeric_dtype(df[col]):
        lo_key, hi_key = f"tbl_flo_{col}", f"tbl_fhi_{col}"
        state.ensure(lo_key, float(df[col].min()))
        state.ensure(hi_key, float(df[col].max()))
        c_lo, c_hi = st.columns(2)
        with c_lo:
            lo = st.number_input(f"{col} ≥", key=lo_key)
        with c_hi:
            hi = st.number_input(f"{col} ≤", key=hi_key)
        return ("num", lo, hi)
    text = st.text_input(f"{col} contient", key=f"tbl_ftxt_{col}", placeholder="…")
    return ("txt", text)


def _apply_table_filters(df: pd.DataFrame, all_cols: list[str]) -> pd.DataFrame:
    """Filtres d'affichage uniquement (ne modifient pas la population)."""
    present = [c for c in all_cols if c in df.columns]
    txt_cols = [c for c in present if not pd.api.types.is_numeric_dtype(df[c])]
    num_cols = [c for c in present if pd.api.types.is_numeric_dtype(df[c])]

    with st.expander("🔍 Filtres du tableau", expanded=False):
        name_q = st.text_input(
            "Recherche nom", key="tbl_name_search", placeholder="Contient…"
        )
        state.ensure_multi("tbl_filter_cols_sel", txt_cols + num_cols)
        filter_cols = st.multiselect(
            "Autres colonnes à filtrer",
            options=txt_cols + num_cols,
            key="tbl_filter_cols_sel",
        )
        filters = {c: _column_filter(df, c) for c in filter_cols}

    view = df
    if name_q and "Name" in view.columns:
        view = view[view["Name"].astype(str).str.contains(name_q, case=False, na=False)]
    for col, f in filters.items():
        if f[0] == "num":
            view = view[(view[col] >= f[1]) & (view[col] <= f[2])]
        elif f[1]:
            view = view[view[col].astype(str).str.contains(f[1], case=False, na=False)]
    return view
