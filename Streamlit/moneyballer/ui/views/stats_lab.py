"""Statistiques brutes du Tuner, en simulation autonome ou jointes à la carrière."""

import pandas as pd
import streamlit as st

from moneyballer.config import LAB_IDENTITY, TUNER_PREFIXES
from moneyballer.ui import state

MATCHES = ["ME_NativeMatches", "ME_Matches"]
DEFAULTS = [
    "ME_Minutes",
    "ME_TrackedMinutes",
    "ME_DistanceM",
    "ME_Sprints",
    "ME_PassCompletionPct",
    "ME_EventShots",
    "ME_NativeXG",
]


def native_coverage(df: pd.DataFrame) -> pd.Series:
    """Part des matchs du joueur disposant de statistiques natives."""
    native, total = df["ME_NativeMatches"], df["ME_Matches"]
    return native / total.where((total > 0) & native.between(0, total))


def _label(column: str) -> str:
    return "CapturedMatches" if column == "ME_Matches" else column.removeprefix("ME_")


def render(df: pd.DataFrame) -> None:
    st.subheader("🔬 Stats Lab")
    identity = [c for c in LAB_IDENTITY if c in df]
    counts = [c for c in MATCHES if c in df]
    metrics = [c for c in df if c.startswith(TUNER_PREFIXES) and c not in counts]
    st.caption(
        f"{len(df)} joueurs · {len(metrics) + len(counts)} mesures du Tuner. "
        "Aucun ajustement ni lissage. Une cellule vide ne vaut pas zéro."
    )
    if counts == MATCHES:
        st.caption(
            "Couverture native : NativeMatches / CapturedMatches pour chaque joueur. "
            "Sans total positif ou sans décompte natif valide, le taux reste vide."
        )

    search = st.text_input("Nom, UID, club, poste ou saison", key="lab_search").strip()
    chosen = []
    if metrics:
        defaults = [c for c in DEFAULTS if c in metrics]
        state.ensure_multi("lab_metrics", metrics, defaults or metrics[:5])
        chosen = st.multiselect(
            "Mesures à afficher",
            metrics,
            key="lab_metrics",
            format_func=_label,
            placeholder="Toutes les mesures",
        )
    view = df[identity + counts + (chosen or metrics)].copy()
    view["UID"] = view["UID"].astype(str)
    if search:
        match = pd.Series(False, index=view.index)
        for col in identity:
            match |= view[col].astype("string").str.contains(
                search, case=False, regex=False, na=False
            )
        view = view[match]
    if view.empty:
        st.info("Aucun joueur trouvé. Modifie la recherche ou les filtres de population.")
        return

    config = {identity[0]: st.column_config.TextColumn(pinned=True)}
    if counts == MATCHES:
        view.insert(len(identity), "Couverture", native_coverage(view))
        config["Couverture"] = st.column_config.ProgressColumn(
            "Couverture native", min_value=0, max_value=1, format="percent"
        )
    if "ME_Matches" in view:
        view = view.sort_values("ME_Matches", ascending=False, kind="stable")
    view.rename(columns=_label, inplace=True)
    st.dataframe(view, hide_index=True, column_config=config, placeholder="")
    # Retrouver l'ordre du bloc d'origine pour réimporter un export complet.
    selected = set(counts + (chosen or metrics))
    export = view[identity + [_label(c) for c in df if c in selected]]
    st.download_button(
        "⬇ Exporter les mesures en CSV",
        data=export.to_csv(index=False, sep=";").encode("utf-8-sig"),
        file_name="moneyballer_stats_lab.csv",
        mime="text/csv",
        on_click="ignore",
    )
