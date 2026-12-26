"""Filtres locaux du tableau et du nuage de points."""

import re

import pandas as pd
import streamlit as st

from moneyballer.ui import state


def display_filters(
    df: pd.DataFrame,
    columns: list[str],
    prefix: str,
    title: str,
    hint: str = "",
    *,
    regex: bool = False,
) -> pd.DataFrame:
    """Restreint l'affichage sans modifier la population de référence."""
    def contains(values: pd.Series, text: str) -> pd.Series:
        try:
            return values.astype(str).str.contains(text, case=False, na=False, regex=regex)
        except re.error as exc:
            st.warning(f"Expression invalide pour {values.name} : {exc}")
            return pd.Series(False, index=df.index)

    present = [c for c in columns if c in df.columns]
    options = sorted(present, key=lambda c: pd.api.types.is_numeric_dtype(df[c]))
    cols_key = f"{prefix}_filter_cols_sel"
    state.ensure_multi(cols_key, options)
    mask = pd.Series(True, index=df.index)
    with st.expander(title, key=f"{prefix}_filters_open", on_change="rerun"):
        if hint:
            st.caption(hint)
        name = st.text_input(
            "Recherche nom", key=f"{prefix}_name_search", placeholder="Contient…"
        )
        if name and "Name" in df:
            mask &= contains(df["Name"], name)
        filters = st.multiselect("Autres colonnes à filtrer", options, key=cols_key)
        for col in filters:
            values = df[col]
            if pd.api.types.is_numeric_dtype(values):
                if values.isna().all():
                    st.caption(f"{col} : aucune valeur disponible.")
                    mask &= False
                    continue
                lo_key, hi_key = f"{prefix}_flo_{col}", f"{prefix}_fhi_{col}"
                state.ensure(lo_key, float(values.min()))
                state.ensure(hi_key, float(values.max()))
                left, right = st.columns(2)
                lo = left.number_input(f"{col} ≥", key=lo_key)
                hi = right.number_input(f"{col} ≤", key=hi_key)
                mask &= values.between(lo, hi)
            else:
                text = st.text_input(
                    f"{col} contient", key=f"{prefix}_ftxt_{col}", placeholder="…"
                )
                if text:
                    mask &= contains(values, text)
    return df.loc[mask] if name or filters else df
