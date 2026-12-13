"""Onglet Radar : radar individuel, ou un radar par formule dès 2 formules choisies."""

from html import escape

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.analysis import (
    best_index,
    build_radar_players,
    compute_refs,
    fmt_value,
    percentile_of,
    pct_rank,
    stat_columns,
)
from moneyballer.charts.radar import draw_radar, radar_labels
from moneyballer.config import (
    BEST_COLOR,
    LOWER_IS_BETTER,
    MEAN_COLOR,
    P95_COLOR,
    PLAYER_COLORS,
    SCORE_COL,
)
from moneyballer.data.metrics import (
    formula_components,
    reference_population,
    score_formula,
)
from moneyballer.ui import state
from moneyballer.ui.components import (
    metric_card,
    player_tag,
    safe_name,
    section_title,
    show_figure,
)

GRID_SIZES = [1, 2, 3, 4]
FORMULAS_KEY = "radar_formulas"
GRID_KEY = "radar_grid_cols"
COLS_KEY = "custom_radar_cols"
SCORE_KEY = "radar_score_col"
VALUES_KEY = "radar_show_values"
TOP_N = 5

INFO_COLS = [
    "Name",
    "Club",
    "Division",
    "Position",
    "Age",
    "Nat",
    "Mins",
    "Apps",
    "Wage",
    "Transfer Value",
    "Preferred Foot",
    "Personality",
]


def render(ctx: state.Ctx, players: list[dict], pct_mode: bool) -> None:
    num_cols = stat_columns(ctx.pop)
    formulas = {f["name"]: f for f in ctx.formulas}
    chosen, n_cols = _formula_selector(formulas)
    state.ensure(VALUES_KEY, True)
    show_values = st.checkbox("🔢 Valeurs sur les radars", key=VALUES_KEY)
    if len(chosen) >= 2:
        _render_dashboard(
            ctx, [formulas[n] for n in chosen], n_cols, players, pct_mode, show_values
        )
    else:
        formula = formulas[chosen[0]] if chosen else None
        _render_custom(ctx, num_cols, players, pct_mode, formula, show_values)


def _player_color(i: int) -> str:
    return PLAYER_COLORS[i % len(PLAYER_COLORS)]


def _apply_single_formula(formulas: dict) -> None:
    """Une seule formule : le radar individuel reprend ses composantes et sa métrique."""
    chosen = st.session_state[FORMULAS_KEY]
    if len(chosen) == 1:
        formula = formulas[chosen[0]]
        st.session_state[COLS_KEY] = [c["col"] for c in formula["components"]]
        st.session_state[SCORE_KEY] = formula["name"]


def _formula_selector(formulas: dict) -> tuple[list[str], int]:
    """0-1 formule : radar individuel ; 2+ : un radar par formule."""
    if not formulas:
        return [], 0
    names = list(formulas)
    state.ensure_multi(FORMULAS_KEY, names)

    c_sel, c_grid = st.columns([5, 1])
    with c_sel:
        chosen = st.multiselect(
            "📋 Formules",
            options=names,
            key=FORMULAS_KEY,
            on_change=_apply_single_formula,
            args=(formulas,),
            placeholder="Radar libre — ajoute une formule…",
            help=(
                "1 formule : radar individuel sur ses composantes. "
                "2 formules ou plus : un radar par formule."
            ),
        )

    n_cols = 0
    if len(chosen) >= 2:
        state.ensure(GRID_KEY, 2, lambda v: v in GRID_SIZES)
        with c_grid:
            n_cols = st.selectbox("Colonnes", options=GRID_SIZES, key=GRID_KEY)
    return chosen, n_cols


# ══════════════════════════════════════════════════════════════════
# MULTIPLES RADARS (un par formule)
# ══════════════════════════════════════════════════════════════════
def _render_dashboard(
    ctx: state.Ctx,
    formulas: list[dict],
    n_cols: int,
    players: list[dict],
    pct_mode: bool,
    show_values: bool,
) -> None:
    dashboard_legend(players)
    for start in range(0, len(formulas), n_cols):
        for slot, formula in zip(st.columns(n_cols), formulas[start : start + n_cols]):
            with slot:
                formula_card(
                    ctx.pop, formula, players, pct_mode, ctx.by_position, show_values
                )

    _scores_summary(ctx, formulas, players, pct_mode)


def dashboard_legend(players: list[dict]) -> None:
    items = [
        ("Moyenne", MEAN_COLOR, "dashed"),
        ("P95", P95_COLOR, "dashed"),
        ("Meilleur de la formule", BEST_COLOR, "solid"),
    ] + [(p["name"], _player_color(i), "solid") for i, p in enumerate(players)]
    html = "".join(
        f"<span class='legend-item'><span class='legend-line' "
        f"style='border-top:3px {style} {color}'></span>{escape(label)}</span>"
        for label, color, style in items
    )
    st.markdown(f"<div class='radar-legend'>{html}</div>", unsafe_allow_html=True)


def formula_card(
    pop: pd.DataFrame,
    formula: dict,
    players: list[dict],
    pct_mode: bool,
    by_position: bool,
    show_values: bool = False,
    key_prefix: str = "card",
) -> None:
    """Carte radar d'une formule : composantes en axes, joueurs vs références.

    La référence (moyenne, P95, meilleur, percentiles) est la population des
    postes de la formule si `by_position`.
    """
    name = formula["name"]
    comps = formula_components(formula)
    cols = [c["col"] for c in comps if c["col"] in pop.columns]
    inverted = {c["col"] for c in comps if c["invert"]}
    ref = reference_population(pop, formula, by_position)
    with st.container(border=True):
        st.markdown(
            f"<div class='card-title'>{escape(name)}</div>", unsafe_allow_html=True
        )
        if ref is not pop:
            st.caption(
                f"Réf. : {', '.join(formula['positions'])} · {len(ref)} joueurs"
            )
        if len(cols) < 3:
            st.warning("Au moins 3 composantes sont nécessaires pour tracer le radar.")
            return

        refs, best_name = compute_refs(ref, cols, pct_mode, name, inverted)
        radar_players = build_radar_players(
            players, ref, refs, cols, pct_mode, name, inverted
        )
        # Score recalculé sur la référence de la carte (joueur hors population inclus)
        for rp, p in zip(radar_players, players):
            rp["score"] = float(score_formula(ref, formula, p["row"].to_frame().T).iloc[0])
        fig = draw_radar(
            refs,
            best_name,
            radar_players,
            cols,
            radar_labels(cols, inverted),
            figsize=(6, 6),
            show_legend=False,
            show_values=show_values,
        )
        show_figure(fig, safe_name(name), key=f"dl_{key_prefix}_{safe_name(name)}")

        tags = [player_tag(f"⭐ {best_name} — {ref[name].max():.0f}", BEST_COLOR)]
        tags += [
            player_tag(f"{p['name']} — {p['score']:.0f}", _player_color(i))
            for i, p in enumerate(radar_players)
        ]
        st.markdown(" ".join(tags), unsafe_allow_html=True)


def _scores_summary(
    ctx: state.Ctx, formulas: list[dict], players: list[dict], pct_mode: bool
) -> None:
    """Tableau joueurs × formules (barres de progression)."""
    section_title("Synthèse des scores", margin_top=30)
    names = [f["name"] for f in formulas]
    refs = {
        f["name"]: reference_population(ctx.pop, f, ctx.by_position) for f in formulas
    }
    if pct_mode:
        rows = {
            "— Moyenne": {n: 50.0 for n in names},
            "— P95": {n: 95.0 for n in names},
        }
        rows |= {
            p["name"]: {n: pct_rank(refs[n][n], p["row"][n]) * 100 for n in names}
            for p in players
        }
        fmt = "%.1f %%"
    else:
        rows = {
            "— Moyenne": {n: refs[n][n].mean() for n in names},
            "— P95": {n: refs[n][n].quantile(0.95) for n in names},
        }
        rows |= {p["name"]: {n: float(p["row"][n]) for n in names} for p in players}
        fmt = "%.0f"

    st.dataframe(
        pd.DataFrame.from_dict(rows, orient="index")[names].rename_axis("Joueur"),
        column_config={
            n: st.column_config.ProgressColumn(n, min_value=0, max_value=100, format=fmt)
            for n in names
        },
    )


# ══════════════════════════════════════════════════════════════════
# RADAR INDIVIDUEL
# ══════════════════════════════════════════════════════════════════
def _inverted_axes(cols: list[str], formula: dict | None) -> set[str]:
    """Axes inversés : réglage de la formule pour ses composantes, sinon défaut."""
    from_formula = (
        {c["col"]: c["invert"] for c in formula_components(formula)} if formula else {}
    )
    return {c for c in cols if from_formula.get(c, c in LOWER_IS_BETTER)}


def _render_custom(
    ctx: state.Ctx,
    num_cols: list[str],
    players: list[dict],
    pct_mode: bool,
    formula: dict | None,
    show_values: bool,
) -> None:
    pop = ctx.pop
    state.ensure_multi(COLS_KEY, num_cols)
    radar_cols = st.multiselect(
        "Statistiques du radar (3 à 12)",
        options=num_cols,
        key=COLS_KEY,
    )
    state.ensure_option(SCORE_KEY, num_cols, default=SCORE_COL)
    score_col = st.selectbox(
        "🏆 Métrique meilleur joueur", options=num_cols, key=SCORE_KEY
    )

    if len(radar_cols) < 3:
        st.warning("Sélectionne au moins 3 dimensions pour afficher le radar.")
        return

    ref = pop
    if formula is not None and score_col == formula["name"]:
        ref = reference_population(pop, formula, ctx.by_position)
        if ref is not pop:
            st.caption(
                f"Réf. : {', '.join(formula['positions'])} · {len(ref)} joueurs"
            )
    inverted = _inverted_axes(radar_cols, formula)
    refs, best_name = compute_refs(ref, radar_cols, pct_mode, score_col, inverted)
    radar_players = build_radar_players(
        players, ref, refs, radar_cols, pct_mode, score_col, inverted
    )
    best_row = ref.loc[best_index(ref, score_col)]

    col_radar, col_stats = st.columns([2, 1])
    with col_radar:
        fig = draw_radar(
            refs,
            best_name,
            radar_players,
            radar_cols,
            radar_labels(radar_cols, inverted),
            show_values=show_values,
        )
        show_figure(fig, f"radar_{safe_name(score_col)}", key="dl_custom_radar")
    with col_stats:
        _top_panel(ref, score_col)
        _player_stats(ref, radar_players, radar_cols, pct_mode, inverted)

    if radar_players:
        _comparison_table(
            ref, radar_cols, score_col, best_name, best_row, radar_players, pct_mode, inverted
        )
        _general_info(pop, best_row, radar_players)


def _top_panel(ref: pd.DataFrame, score_col: str) -> None:
    """Top 5 de la métrique, avec ajout direct à la sélection."""
    section_title(f"Top {TOP_N} — {score_col}")
    ascending = score_col in LOWER_IS_BETTER
    top = ref.dropna(subset=[score_col]).sort_values(score_col, ascending=ascending)
    selected = set(state.selection())
    for rank, (_, row) in enumerate(top.head(TOP_N).iterrows(), start=1):
        uid = row["UID"]
        c_txt, c_btn = st.columns([5, 1], vertical_alignment="center")
        club = f" · {row['Club']}" if isinstance(row.get("Club"), str) else ""
        c_txt.markdown(
            metric_card(f"{rank}. {row['Name']}{club}", fmt_value(row[score_col]), font_size=18),
            unsafe_allow_html=True,
        )
        c_btn.button(
            "➕",
            key=f"btn_top_{uid}",
            help="Ajouter à la sélection",
            disabled=uid in selected,
            on_click=state.add_to_selection,
            args=([uid],),
        )


def _player_stats(
    ref: pd.DataFrame,
    radar_players: list[dict],
    cols: list[str],
    pct_mode: bool,
    inverted: set[str],
) -> None:
    if not radar_players:
        return
    section_title("Stats percentiles" if pct_mode else "Stats brutes (ajustées)")
    for i, p in enumerate(radar_players):
        st.markdown(
            player_tag(f"{p['name']} — {p['score']:.2f}", _player_color(i)),
            unsafe_allow_html=True,
        )
        if pct_mode:
            display = {
                c: f"{percentile_of(ref, c, p['raw'].get(c, np.nan), c in inverted):.1f} %"
                for c in cols
                if c in ref.columns
            }
        else:
            display = {c: f"{p['raw'].get(c, 0):.2f}" for c in cols}
        st.dataframe(
            pd.DataFrame({"Valeur": display}),
            height=min(280, 38 * len(cols) + 38),
        )


def _comparison_table(
    ref: pd.DataFrame,
    cols: list[str],
    score_col: str,
    best_name: str,
    best_row: pd.Series,
    radar_players: list[dict],
    pct_mode: bool,
    inverted: set[str],
) -> None:
    section_title("Tableau comparatif", margin_top=30)
    table_cols = cols + ([score_col] if score_col not in cols else [])

    def fmt(col: str, value: float) -> str:
        if pct_mode:
            return f"{percentile_of(ref, col, value, col in inverted):.1f} %"
        return f"{value:.2f}"

    rows = {
        "— Moyenne": {
            c: "50.0 %" if pct_mode else f"{ref[c].mean():.2f}" for c in table_cols
        },
        "— P95": {
            c: "95.0 %" if pct_mode else f"{ref[c].quantile(0.95):.2f}"
            for c in table_cols
        },
        f"⭐ {best_name}": {c: fmt(c, best_row[c]) for c in table_cols},
    }
    for p in radar_players:
        values = {c: p["raw"].get(c, 0) for c in cols}
        if score_col not in cols:
            values[score_col] = p["score"]
        rows[p["name"]] = {c: fmt(c, v) for c, v in values.items()}

    st.dataframe(pd.DataFrame.from_dict(rows, orient="index").rename_axis("Joueur"))


def _general_info(
    pop: pd.DataFrame, best_row: pd.Series, radar_players: list[dict]
) -> None:
    cols = [c for c in INFO_COLS if c in pop.columns]
    if not cols:
        return
    section_title("Infos générales", margin_top=30)
    best = {c: best_row[c] for c in cols}
    best["Name"] = f"⭐ {best_row['Name']}"
    rows = [best]
    for p in radar_players:
        matches = pop[pop["UID"] == p["id"]]
        if not matches.empty:
            rows.append(matches.iloc[0][cols].to_dict())
    st.dataframe(pd.DataFrame(rows), hide_index=True)
