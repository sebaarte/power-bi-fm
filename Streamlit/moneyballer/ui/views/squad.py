"""Vue Effectif : titulaires de mon club par rôle, postes faibles et meilleures cibles."""

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.analysis import pct_rank
from moneyballer.data.metrics import reference_population, role_mask
from moneyballer.scouting import club_starters, role_formulas
from moneyballer.ui import state
from moneyballer.ui.components import section_title


def _status(pct: float) -> str:
    if pd.isna(pct):
        return "⚪ Personne"
    if pct < 50:
        return "🔴 Faible"
    if pct < 75:
        return "🟠 Correct"
    return "🟢 Solide"


def render(ctx: state.Ctx) -> None:
    clubs = sorted(ctx.full["Club"].dropna().astype(str).unique().tolist())
    saved = state.my_club()
    state.ensure(state.MY_CLUB_KEY, saved if saved in clubs else None, lambda v: v is None or v in clubs)
    club = st.selectbox(
        "🏟️ Mon club",
        clubs,
        key=state.MY_CLUB_KEY,
        on_change=state.save_my_club,
        placeholder="Choisir ton club…",
    )
    if club is None:
        st.info("Choisis ton club pour analyser ton effectif par rôle.")
        return

    roles = [f for f in ctx.formulas if f.get("positions")]
    if not roles:
        st.info("Associe des postes aux formules (vue 🧮 Formules) pour définir des rôles.")
        return

    base = ctx.base
    starters = club_starters(base, club, roles)
    # Cibles : joueurs de la population filtrée, notés sur la même référence que le titulaire
    targets = base[base["UID"].isin(ctx.pop["UID"]) & (base["Club"] != club)]
    rows = []
    for f in roles:
        name = f["name"]
        ref = reference_population(base, f, ctx.by_position)
        starter = starters.get(name)
        s_score = float(starter[name]) if starter is not None else np.nan
        s_pct = pct_rank(ref[name], s_score) * 100 if starter is not None else np.nan
        pool = targets[role_mask(targets, f["positions"])]
        best = pool.loc[pool[name].idxmax()] if not pool.empty else None
        rows.append(
            {
                "Rôle": name,
                "Postes": ", ".join(f["positions"]),
                "État": _status(s_pct),
                "Titulaire": starter["Name"] if starter is not None else "—",
                "Minutes": starter["Mins"] if starter is not None else np.nan,
                "Score": s_score,
                "Percentile": s_pct,
                "Meilleure cible": best["Name"] if best is not None else "—",
                "Club cible": best.get("Club") if best is not None else "—",
                "Score cible": float(best[name]) if best is not None else np.nan,
                "_target": best["UID"] if best is not None else None,
            }
        )
    table = pd.DataFrame(rows)
    table["Gain"] = table["Score cible"] - table["Score"]
    table = table.sort_values("Percentile", na_position="first").reset_index(drop=True)

    section_title(f"Rôles de {club}")
    progress = {
        c: st.column_config.ProgressColumn(c, min_value=0, max_value=100, format=fmt)
        for c, fmt in (("Score", "%.0f"), ("Percentile", "%.0f %%"), ("Score cible", "%.0f"))
    }
    progress["Gain"] = st.column_config.NumberColumn(
        "Gain", format="%+.0f", help="Score de la meilleure cible − score du titulaire"
    )
    st.dataframe(table.drop(columns="_target"), hide_index=True, column_config=progress)
    st.caption(
        "Titulaire : joueur du club au poste du rôle avec le plus de minutes. "
        "Percentile parmi tous les joueurs du rôle (minutes minimum de la sidebar). "
        "Cibles : population filtrée de la sidebar, hors de ton club."
    )

    targets_ids = [t for t in table["_target"].tolist() if t is not None]
    if targets_ids:
        labels = {t: f"{r['Meilleure cible']} ({r['Rôle']})" for t, r in zip(table["_target"], table.to_dict("records")) if t is not None}
        c_pick, c_open, c_add = st.columns([3, 1, 1], vertical_alignment="bottom")
        state.ensure_option("squad_pick", targets_ids)
        pick = c_pick.selectbox("Cible", targets_ids, format_func=labels.get, key="squad_pick")
        c_open.button(
            "🔎 Analyser", key="btn_squad_open", on_click=state.open_analysis, args=(pick,),
            width="stretch",
        )
        c_add.button(
            "➕ Comparer", key="btn_squad_add", on_click=state.add_to_selection, args=([pick],),
            width="stretch",
        )

    _squad_list(ctx, club)


def _squad_list(ctx: state.Ctx, club: str) -> None:
    squad = ctx.base[ctx.base["Club"] == club]
    section_title(f"Effectif ({len(squad)} joueurs au-dessus des minutes minimum)", margin_top=30)
    if squad.empty:
        st.caption("Aucun joueur du club ne dépasse les minutes minimum.")
        return
    records = []
    for _, row in squad.sort_values("Mins", ascending=False).iterrows():
        scores = [
            (f["name"], float(row[f["name"]]))
            for f in role_formulas(row, ctx.formulas)
            if pd.notna(row.get(f["name"]))
        ]
        role, score = max(scores, key=lambda s: s[1]) if scores else ("—", np.nan)
        records.append(
            {
                "Joueur": row["Name"],
                "Postes": row.get("Position", ""),
                "Âge": row.get("Age"),
                "Minutes": row.get("Mins"),
                "Meilleur rôle": role,
                "Score": score,
            }
        )
    st.dataframe(
        pd.DataFrame(records),
        hide_index=True,
        column_config={
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f")
        },
    )
