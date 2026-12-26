"""Moneyballer — point d'entrée Streamlit.

Lancement : streamlit run app.py
"""

import streamlit as st

from moneyballer.ui import sidebar, state
from moneyballer.ui.style import inject_global_css
from moneyballer.ui.views import (
    analyse,
    data,
    evolution,
    formulas,
    settings,
    shortlist,
    squad,
)


def main() -> None:
    st.set_page_config(
        page_title="Moneyballer",
        page_icon="⚽",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_css()
    state.keep_alive()
    state.show_flash()

    with st.sidebar:
        ctx = sidebar.render()

    state.ensure_option(state.NAV_KEY, state.VIEWS)
    state.ensure_option("chart_type", state.CHARTS)
    previous = state.track_navigation()
    with st.container(horizontal=True, vertical_alignment="center"):
        st.button(
            "← Back",
            disabled=previous is None,
            help=f"Revenir à {previous}" if previous else "Aucun écran précédent",
            on_click=state.go_back,
        )
        st.markdown(
            "<h1 style='font-size:2.2rem; padding:0; margin:0'>⚽ Moneyballer</h1>",
            unsafe_allow_html=True,
        )
    views = {
        state.VIEW_DATA: lambda: data.render(ctx),
        state.VIEW_ANALYSE: lambda: analyse.render(ctx),
        state.VIEW_SHORTLIST: lambda: shortlist.render(ctx),
        state.VIEW_SQUAD: lambda: squad.render(ctx),
        state.VIEW_EVOLUTION: lambda: evolution.render(ctx),
        state.VIEW_FORMULAS: lambda: formulas.render(ctx),
        state.VIEW_SETTINGS: settings.render,
    }
    # Rendu paresseux : seul l'onglet ouvert est calculé
    tabs = st.tabs(state.VIEWS, key=state.NAV_KEY, on_change="rerun")
    for tab, label in zip(tabs, state.VIEWS):
        with tab:
            if tab.open:
                views[label]()
    state.show_flash()


if __name__ == "__main__":
    main()
