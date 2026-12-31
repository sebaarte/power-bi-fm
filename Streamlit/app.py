"""Moneyballer — point d'entrée Streamlit.

Lancement depuis Streamlit : python -m streamlit run app.py
F9 : le dernier CSV de output_files du dépôt principal est proposé par défaut.
Stats Lab : F9 enrichi (dernière saison uniquement), simulation seule
ou complément et carrière sans saison dans deux sources distinctes.
"""

import streamlit as st

from moneyballer.config import TUNER_PREFIXES
from moneyballer.data.loader import is_lab_only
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
    stats_lab,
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
        raw, source_key = sidebar.render_source()

    if is_lab_only(raw):
        st.title("⚽ Moneyballer")
        stats_lab.render(raw)
        return

    with st.sidebar:
        ctx = sidebar.render_filters(raw, source_key)

    labels = state.VIEWS.copy()
    if any(c.startswith(TUNER_PREFIXES) for c in raw):
        labels.insert(1, state.VIEW_LAB)
    state.ensure_option(state.NAV_KEY, labels)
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
        state.VIEW_LAB: lambda: stats_lab.render(ctx.pop),
        state.VIEW_ANALYSE: lambda: analyse.render(ctx),
        state.VIEW_SHORTLIST: lambda: shortlist.render(ctx),
        state.VIEW_SQUAD: lambda: squad.render(ctx),
        state.VIEW_EVOLUTION: lambda: evolution.render(ctx),
        state.VIEW_FORMULAS: lambda: formulas.render(ctx),
        state.VIEW_SETTINGS: settings.render,
    }
    # Rendu paresseux : seul l'onglet ouvert est calculé
    tabs = st.tabs(labels, key=state.NAV_KEY, on_change="rerun")
    for tab, label in zip(tabs, labels):
        with tab:
            if tab.open:
                views[label]()
    state.show_flash()


if __name__ == "__main__":
    main()
