"""Vue Possession : possession moyenne par club."""

import pandas as pd
import streamlit as st

from moneyballer.storage import save_adj_settings
from moneyballer.ui import state
from moneyballer.ui.components import section_title


def _pending() -> dict:
    """Possessions modifiées mais pas encore enregistrées : {club: possession}."""
    if "poss_pending" not in st.session_state:
        st.session_state.poss_pending = {}
    return st.session_state.poss_pending


def _refresh() -> None:
    """Recrée l'éditeur à partir des valeurs à jour puis relance."""
    st.session_state._poss_gen = st.session_state.get("_poss_gen", 0) + 1
    st.rerun()


def _editor_data(adj_df: pd.DataFrame, sel: list, editor_key: str) -> pd.DataFrame:
    """Tableau passé à l'éditeur, avec les modifications en attente.

    Figé tant que l'éditeur conserve sa saisie : changer ses données changerait
    l'identité du widget et effacerait les cellules en cours de modification.
    """
    cached = st.session_state.get("_poss_base")
    if editor_key in st.session_state and cached and cached[0] == editor_key:
        return cached[1]
    view = adj_df[adj_df["Ligue"].fillna("").isin(sel)] if sel else adj_df
    view = view.sort_values(["Ligue", "Club"])[["Club", "Ligue", "Possession"]].copy()
    view["Possession"] = view["Club"].map(_pending()).fillna(view["Possession"])
    st.session_state._poss_base = (editor_key, view)
    return view


def render() -> None:
    section_title("Possession par club / ligue")
    st.caption(
        "Possession moyenne de l'équipe (0.50 = 50 %). "
        "Utilisée pour normaliser les stats défensives /90."
    )
    adj_df = st.session_state.adj_df
    pending = _pending()
    ligues = sorted(adj_df["Ligue"].fillna("").unique().tolist())
    state.ensure_multi("poss_ligues", ligues)
    sel = st.multiselect(
        "Ligues",
        options=ligues,
        key="poss_ligues",
        placeholder="Toutes les ligues",
        format_func=lambda lg: lg or "(sans ligue)",
    )
    gen = st.session_state.get("_poss_gen", 0)
    editor_key = f"poss_editor_{gen}_{len(adj_df)}_{'|'.join(sel)}"
    base = _editor_data(adj_df, sel, editor_key)
    edited = st.data_editor(
        base.copy(),
        key=editor_key,
        column_config={
            "Club": st.column_config.TextColumn("Club", disabled=True),
            "Ligue": st.column_config.TextColumn("Ligue", disabled=True),
            "Possession": st.column_config.NumberColumn(
                "Possession", min_value=0.01, max_value=1.0, step=0.01, format="%.2f"
            ),
        },
        hide_index=True,
        num_rows="fixed",
    )

    committed = dict(zip(adj_df["Club"], adj_df["Possession"].round(4)))
    for club, poss in zip(edited["Club"], edited["Possession"].round(4)):
        if pd.isna(poss) or poss == committed.get(club):
            pending.pop(club, None)
        else:
            pending[club] = float(poss)
    if pending:
        st.caption(f"✏️ {len(pending)} club(s) modifié(s), non enregistré(s).")

    c_save, c_cancel, c_reset = st.columns([3, 1, 1])
    with c_save:
        if st.button(
            "💾 Enregistrer les possessions", key="btn_save_poss", disabled=not pending
        ):
            mask = adj_df["Club"].isin(pending)
            adj_df.loc[mask, "Possession"] = adj_df.loc[mask, "Club"].map(pending)
            n_saved = len(pending)
            pending.clear()
            state.save_or_report(
                save_adj_settings,
                adj_df,
                st.session_state.ligue_mod,
                success=f"Possession de {n_saved} club(s) enregistrée",
            )
            _refresh()
    with c_cancel:
        if st.button(
            "↩️ Annuler",
            key="btn_cancel_poss",
            disabled=not pending,
            help="Abandonne toutes les modifications non enregistrées.",
        ):
            pending.clear()
            _refresh()
    with c_reset:
        if st.button(
            "🔄 Reset",
            key="btn_reset_poss",
            help="Remet à 0.50 la possession des clubs affichés (à enregistrer).",
        ):
            for club in base["Club"]:
                if committed.get(club) == 0.5:
                    pending.pop(club, None)
                else:
                    pending[club] = 0.5
            _refresh()
