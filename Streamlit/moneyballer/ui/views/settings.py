"""Vue Réglages : possession par club et modificateur par ligue."""

import streamlit as st

from moneyballer.ui.views import modifier, possession


def render() -> None:
    tab_poss, tab_mod = st.tabs(["⚽ Possession par club", "🔧 Modificateur par ligue"])
    with tab_poss:
        possession.render()
    with tab_mod:
        modifier.render()
