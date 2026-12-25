"""Vue Analyse : profil complet d'un joueur (rôles, percentiles, similaires, fiche)."""

from functools import partial
from xml.etree.ElementTree import ParseError

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from PIL import Image

from moneyballer.charts.card import draw_player_card
from moneyballer.charts.pizza import draw_pizza
from moneyballer.charts.radar import figure_bytes
from moneyballer.config import SCORE_COL, VALUE_COL, WAGE_COL
from moneyballer.data.faces import portrait_path
from moneyballer.data.metrics import reference_population
from moneyballer.scouting import (
    analysis_stats,
    club_starters,
    formula_score_of,
    pizza_items,
    player_positions,
    position_peers,
    profile_categories,
    role_formulas,
    role_standing,
    similar_players,
    strengths_weaknesses,
)
from moneyballer.ui import state
from moneyballer.ui.components import (
    metric_card,
    player_tag,
    reliability_badge,
    safe_name,
    section_title,
    show_figure,
)
from moneyballer.ui.views.radar import GRID_SIZES, dashboard_legend, formula_card

GRID_KEY = "analysis_grid_cols"
PCT_KEY = "analysis_pct_mode"
STARTER_KEY = "analysis_vs_starter"
SIMILAR_TABLE_KEY = "analysis_similar"
N_SIMILAR = 10
INFO_CARDS = [
    ("Club", "Club"),
    ("Division", "Ligue"),
    ("Position", "Postes"),
    ("Age", "Âge"),
    ("Nat", "Nationalité"),
    ("Mins", "Minutes"),
    (VALUE_COL, "Valeur"),
    (WAGE_COL, "Salaire"),
]


def render(ctx: state.Ctx) -> None:
    pop = ctx.pop
    labels = pop["Name"].astype(str)
    if "Club" in pop.columns:
        labels = labels + " — " + pop["Club"].fillna("").astype(str)
    names = dict(zip(pop["UID"].tolist(), labels))
    # Joueur ouvert depuis la shortlist ou l'effectif mais exclu par les filtres
    requested = st.session_state.get(state.ANALYSIS_KEY)
    if requested is not None and requested not in names and ctx.row(requested) is not None:
        names[requested] = f"{ctx.label(requested)} (hors filtres)"
    options = sorted(names, key=names.get)

    default = next((u for u in ctx.selected if u in names), None)
    state.ensure(state.ANALYSIS_KEY, default, lambda v: v is None or v in names)
    state.ensure(GRID_KEY, 2, lambda v: v in GRID_SIZES)
    state.ensure(PCT_KEY, True, lambda v: isinstance(v, bool))
    state.ensure(STARTER_KEY, True, lambda v: isinstance(v, bool))

    c_player, c_grid = st.columns([5, 1])
    with c_player:
        uid = st.selectbox(
            "🔎 Joueur",
            options=options,
            key=state.ANALYSIS_KEY,
            format_func=names.get,
            placeholder="Choisir un joueur par son nom…",
        )
    with c_grid:
        n_cols = st.selectbox("Colonnes", options=GRID_SIZES, key=GRID_KEY)
    club = state.my_club()
    c_pct, c_starter = st.columns(2)
    pct_mode = c_pct.checkbox(
        "📐 Mode percentile (recalculé sur la population filtrée)", key=PCT_KEY
    )
    vs_starter = bool(club) and c_starter.checkbox(
        f"🏟️ Comparer au titulaire de {club}",
        key=STARTER_KEY,
        help="Superpose sur chaque rôle le titulaire de ton club à ce poste (plus de minutes).",
    )

    if uid is None:
        st.info(
            "Sélectionne un joueur de la population filtrée pour afficher son analyse."
        )
        return

    row, in_pop = _player_row(ctx, uid)
    _header(row, uid, in_pop)

    roles = role_formulas(row, ctx.formulas)
    roles.sort(key=lambda f: row[f["name"]] if pd.notna(row[f["name"]]) else -1, reverse=True)
    starters = club_starters(ctx.base, club, roles) if vs_starter else {}
    starters = {k: s for k, s in starters.items() if s["UID"] != uid}

    if not roles:
        st.info(
            f"Aucun rôle associé aux postes du joueur "
            f"({', '.join(sorted(player_positions(row))) or '—'}). "
            "Associe des postes aux formules dans la vue 🧮 Formules."
        )
    else:
        _roles(ctx, row, uid, roles, starters, n_cols, pct_mode, club)

    unassigned = [f["name"] for f in ctx.formulas if not f.get("positions")]
    if unassigned:
        st.caption(
            "Formules sans poste associé, jamais proposées comme rôle : "
            + ", ".join(unassigned)
        )

    peers = position_peers(pop, row, ctx.by_position)
    stats = analysis_stats(row, ctx.formulas, pop.columns)
    items = pizza_items(peers, row, profile_categories(row, pop.columns))
    strengths, weaknesses = strengths_weaknesses(peers, row, stats)
    _profile(row, uid, peers, items, strengths, weaknesses)
    _similar(ctx, row, uid, stats, roles)
    _card_export(ctx, row, uid, roles, items, strengths, weaknesses)


def _player_row(ctx: state.Ctx, uid) -> tuple[pd.Series, bool]:
    """Ligne du joueur ; hors population, ses scores de rôle sont calculés à part."""
    match = ctx.pop[ctx.pop["UID"] == uid]
    if not match.empty:
        return match.iloc[0], True
    row = ctx.row(uid).copy()
    for f in ctx.formulas:
        row[f["name"]] = formula_score_of(ctx.pop, f, row, ctx.by_position)
    return row, False


def _fmt(value) -> str:
    if isinstance(value, float) and np.isnan(value):
        return "—"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.1f}"
    return str(value)


def _header(row: pd.Series, uid, in_pop: bool) -> None:
    portrait, details = st.columns([1, 6], vertical_alignment="center")
    with portrait:
        try:
            path = portrait_path(uid)
            if path is None:
                st.caption("Portrait indisponible")
            else:
                with Image.open(path) as image:
                    st.image(image, width=144)
        except (OSError, ParseError) as exc:
            st.warning(f"Portrait illisible : {exc}")

    cards = [(label, row[col]) for col, label in INFO_CARDS if col in row.index]
    for start in range(0, len(cards), 4):
        for slot, (label, value) in zip(details.columns(4), cards[start : start + 4]):
            if label == "Valeur":
                value = state.fmt_millions(value)
            elif label == "Salaire":
                value = "—" if pd.isna(value) else f"{value:.0f} K€/m"
            slot.markdown(
                metric_card(label, _fmt(value), font_size=16), unsafe_allow_html=True
            )

    c_badge, c_star, c_add = st.columns([3, 1, 1], vertical_alignment="center")
    badge = reliability_badge(row.get("Mins", 0))
    if not in_pop:
        badge += " " + player_tag("Hors population filtrée", "#888888")
    c_badge.markdown(badge, unsafe_allow_html=True)
    starred = state.in_shortlist(uid)
    c_star.button(
        "⭐ Dans la shortlist" if starred else "☆ Ajouter à la shortlist",
        key=f"btn_an_star_{uid}",
        on_click=state.toggle_shortlist,
        args=(uid, state.player_info(row)),
        width="stretch",
    )
    c_add.button(
        "➕ Comparer",
        key=f"btn_an_add_{uid}",
        help="Ajouter à la sélection (radar, scatter, tableau)",
        disabled=not in_pop or uid in state.selection(),
        on_click=state.add_to_selection,
        args=([uid],),
        width="stretch",
    )


def _roles(ctx, row, uid, roles, starters, n_cols, pct_mode, club) -> None:
    section_title(f"Rôles ({len(roles)})")
    player = {
        "id": uid,
        "name": row["Name"],
        "row": row,
        "score": float(row.get(SCORE_COL, 0.0)),
    }
    legend = [player] + ([{"name": f"Titulaire de {club}"}] if starters else [])
    dashboard_legend(legend)
    for start in range(0, len(roles), n_cols):
        batch = roles[start : start + n_cols]
        for slot, formula in zip(st.columns(n_cols), batch):
            players = [player]
            starter = starters.get(formula["name"])
            if starter is not None:
                players.append(
                    {
                        "id": starter["UID"],
                        "name": f"{starter['Name']} (titulaire)",
                        "row": starter,
                        "score": 0.0,
                    }
                )
            with slot:
                formula_card(
                    ctx.pop,
                    formula,
                    players,
                    pct_mode,
                    ctx.by_position,
                    key_prefix=f"an_{uid}",
                )
    _roles_summary(ctx, row, roles, starters)


def _roles_summary(ctx: state.Ctx, row: pd.Series, roles: list[dict], starters: dict) -> None:
    """Score, percentile, rang et percentile dans la tranche d'âge pour chaque rôle."""
    section_title("Synthèse des rôles", margin_top=30)
    data = {}
    for formula in roles:
        name = formula["name"]
        ref = reference_population(ctx.pop, formula, ctx.by_position)
        standing = role_standing(ref, name, float(row[name]), row.get("Age"))
        entry = {
            "Score": float(row[name]),
            "Percentile": standing["Percentile"],
            "Rang": standing["Rang"],
            "Pct. tranche d'âge": standing["Pct. tranche"],
            "Tranche": standing["Tranche"] or "—",
            "Postes": ", ".join(formula["positions"]),
        }
        starter = starters.get(name)
        if starters:
            if starter is not None:
                s_score = formula_score_of(ctx.pop, formula, starter, ctx.by_position)
                entry["Titulaire"] = starter["Name"]
                entry["Score titulaire"] = s_score
                entry["Écart"] = entry["Score"] - s_score
            else:
                entry["Titulaire"] = "—"
        data[name] = entry
    progress = {
        c: st.column_config.ProgressColumn(c, min_value=0, max_value=100, format=fmt)
        for c, fmt in (
            ("Score", "%.0f"),
            ("Percentile", "%.0f %%"),
            ("Pct. tranche d'âge", "%.0f %%"),
            ("Score titulaire", "%.0f"),
        )
    }
    progress["Écart"] = st.column_config.NumberColumn("Écart", format="%+.0f")
    st.dataframe(
        pd.DataFrame.from_dict(data, orient="index").rename_axis("Rôle"),
        column_config=progress,
    )
    if ctx.by_position:
        st.caption("Percentile et rang calculés parmi les joueurs des postes du rôle.")


def _profile(row, uid, peers, items, strengths, weaknesses) -> None:
    section_title("Profil percentile", margin_top=30)
    st.caption(f"Percentiles parmi {len(peers)} joueurs partageant au moins un poste.")
    c_pizza, c_sw = st.columns([3, 2])
    with c_pizza:
        if items:
            show_figure(
                draw_pizza(items),
                f"pizza_{safe_name(row['Name'])}",
                key=f"dl_pizza_{uid}",
            )
        else:
            st.info("Aucune statistique de profil disponible.")
    with c_sw:
        for title, entries, color in (
            ("💪 Forces", strengths, "#00e676"),
            ("⚠️ Faiblesses", weaknesses, "#ff4d4d"),
        ):
            section_title(title)
            if not entries:
                st.caption("—")
            for stat, pct in entries:
                st.markdown(
                    f"{player_tag(f'P{pct:.0f}', color)} {stat}", unsafe_allow_html=True
                )


def _on_similar_select(key: str, uids: list) -> None:
    event = st.session_state.get(key)
    rows = (event or {}).get("selection", {}).get("rows", [])
    state.add_to_selection([uids[i] for i in rows if i < len(uids)])


def _similar(ctx, row, uid, stats: dict, roles: list[dict]) -> None:
    section_title("🧬 Joueurs similaires", margin_top=30)
    state.ensure("sim_max_age", None)
    state.ensure("sim_max_value", None)
    state.ensure("sim_same_pos", True)
    c_age, c_value, c_pos = st.columns(3)
    max_age = c_age.number_input(
        "Âge max", min_value=14, max_value=45, step=1, key="sim_max_age", placeholder="Tous"
    )
    max_value = c_value.number_input(
        "Valeur max (M€)", min_value=0.0, step=0.5, key="sim_max_value", placeholder="Illimitée"
    )
    same_pos = c_pos.checkbox("Même poste uniquement", key="sim_same_pos")

    candidates = position_peers(ctx.pop, row, True) if same_pos else ctx.pop
    candidates = candidates[candidates["UID"] != uid]
    if max_age is not None and "Age" in candidates.columns:
        candidates = candidates[candidates["Age"] <= max_age]
    if max_value is not None and VALUE_COL in candidates.columns:
        candidates = candidates[candidates[VALUE_COL] <= max_value]
    if candidates.empty or not stats:
        st.caption("Aucun candidat avec ces critères.")
        return

    # Percentiles calculés sur toute la population : comparables à ceux du joueur
    similarity = similar_players(ctx.pop, row, stats).loc[candidates.index]
    top = candidates.loc[similarity.nlargest(N_SIMILAR).index]
    table = pd.DataFrame(
        {
            "Joueur": top["Name"],
            "Club": top.get("Club"),
            "Âge": top.get("Age"),
            "Postes": top.get("Position"),
            "Valeur": top.get(VALUE_COL),
            "Similarité": similarity.loc[top.index],
        }
    )
    main_role = roles[0]["name"] if roles else None
    if main_role:
        table[main_role] = top[main_role]
    key = f"{SIMILAR_TABLE_KEY}_{uid}"
    st.dataframe(
        table,
        key=key,
        hide_index=True,
        on_select=partial(_on_similar_select, key, top["UID"].tolist()),
        selection_mode="multi-row",
        column_config={
            "Similarité": st.column_config.ProgressColumn(
                "Similarité", min_value=0, max_value=100, format="%.0f %%"
            ),
            "Valeur": st.column_config.NumberColumn("Valeur", format="%.1f M€"),
            **(
                {
                    main_role: st.column_config.ProgressColumn(
                        main_role, min_value=0, max_value=100, format="%.0f"
                    )
                }
                if main_role
                else {}
            ),
        },
    )
    st.caption(
        f"Distance entre profils percentiles sur {len(stats)} stats (rôles + profil). "
        "Coche une ligne pour ajouter le joueur à la sélection."
    )


def _card_export(ctx, row, uid, roles, items, strengths, weaknesses) -> None:
    section_title("📄 Fiche joueur", margin_top=30)
    if st.button("Générer la fiche (PNG / PDF)", key=f"btn_card_{uid}"):
        role_rows = []
        for f in roles:
            ref = reference_population(ctx.pop, f, ctx.by_position)
            standing = role_standing(ref, f["name"], float(row[f["name"]]))
            role_rows.append(
                {"name": f["name"], "score": float(row[f["name"]]), "pct": standing["Percentile"]}
            )
        details = " · ".join(
            part
            for part in (
                f"{row.get('Mins', 0):.0f} min",
                f"Valeur {state.fmt_millions(row.get(VALUE_COL, np.nan))}",
                str(row.get("Nat", "")),
                str(row.get("Preferred Foot", "")),
            )
            if part
        )
        fig = draw_player_card(
            {
                "name": str(row["Name"]),
                "subtitle": f"{row.get('Club', '')} · {row.get('Division', '')} · "
                f"{_fmt(row.get('Age'))} ans · {row.get('Position', '')}",
                "details": details,
            },
            items,
            role_rows,
            strengths,
            weaknesses,
        )
        st.session_state["_player_card"] = (
            uid,
            figure_bytes(fig, "png"),
            figure_bytes(fig, "pdf"),
        )
        plt.close(fig)
    card = st.session_state.get("_player_card")
    if card and card[0] == uid:
        name = safe_name(row["Name"])
        c_png, c_pdf = st.columns(2)
        c_png.download_button(
            "⬇ PNG", card[1], f"fiche_{name}.png", "image/png",
            key=f"dl_card_png_{uid}", on_click="ignore", width="stretch",
        )
        c_pdf.download_button(
            "⬇ PDF", card[2], f"fiche_{name}.pdf", "application/pdf",
            key=f"dl_card_pdf_{uid}", on_click="ignore", width="stretch",
        )
