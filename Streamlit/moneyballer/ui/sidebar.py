"""Barre latérale : source, filtres de population, options d'analyse et sélection."""

import os
from html import escape

import pandas as pd
import streamlit as st

from moneyballer.analysis import reliability, smooth_rates, stat_columns
from moneyballer.config import MAX_PLAYERS, SMOOTHING_K, VALUE_COL, WAGE_COL
from moneyballer.data.adjustments import apply_adjustments
from moneyballer.data.loader import (
    build_dataset,
    is_lab_only,
    load_from_path,
    load_from_upload,
    recent_exports,
)
from moneyballer.data.metrics import apply_formulas
from moneyballer.data.positions import POS_GRID, position_label
from moneyballer.storage import (
    load_adj_settings,
    load_custom_cols,
    load_searches,
    save_searches,
)
from moneyballer.ui import state
from moneyballer.ui.components import section_title

POS_ROW_LABELS = ["ST", "AM", "M", "WB/DM", "D", "GK"]
NO_ROLE = "— Aucun —"


def render_filters(df_raw: pd.DataFrame, source_key: str) -> state.Ctx:
    """Affiche les filtres de carrière et retourne le contexte partagé par les vues."""
    _saved_searches()
    _sync_adjustments(df_raw)
    df_adj = _adjusted_df(df_raw, source_key)
    if "custom_cols" not in st.session_state:
        st.session_state.custom_cols = load_custom_cols()
    formulas = st.session_state.custom_cols

    section_title("Filtres population")
    _position_selector()
    mins_max = int(df_adj["Mins"].max()) if "Mins" in df_adj.columns else 90
    state.ensure("min_mins", min(90, mins_max))
    state.clamp_range("min_mins", 0, mins_max)
    min_mins = (
        st.slider("Minutes minimum", 0, mins_max, step=90, key="min_mins")
        if mins_max > 0
        else 0
    )
    age_range = _age_slider(df_adj)
    rec = _recruitment_filters(df_adj, formulas)
    adv_filters = _advanced_filters(df_adj)

    section_title("Options d'analyse")
    by_position, smooth_k = _analysis_options()

    stats = df_adj[df_adj["Mins"] >= min_mins] if "Mins" in df_adj.columns else df_adj
    if smooth_k:
        stats = smooth_rates(stats, smooth_k)
    base = apply_formulas(stats.copy(), formulas, by_position)

    pop = _filter_population(stats, age_range, rec, adv_filters)
    pop = apply_formulas(pop.copy(), formulas, by_position)
    role, role_min = rec["role"]
    if role in pop.columns and role_min > 0:
        pop = pop[pop[role] >= role_min]

    section_title("Joueurs à comparer")
    if pop.empty:
        st.warning("Aucun joueur ne correspond aux filtres.")
        st.stop()
    computed = [f for f in formulas if f["name"] in pop.columns]
    ctx = state.Ctx(
        full=df_adj,
        base=base,
        pop=pop,
        selected=[],
        formulas=computed,
        by_position=by_position,
    )
    ctx.selected = _player_selector(ctx)
    st.caption(f"{len(pop)} joueurs dans la population de référence")
    return ctx


# ── Recherches sauvegardées ──────────────────────────────────────
def _searches() -> dict:
    if "saved_searches" not in st.session_state:
        st.session_state.saved_searches = load_searches()
    return st.session_state.saved_searches


def _save_search() -> None:
    name = st.session_state.get("search_name", "").strip()
    if not name:
        state.flash("Donne un nom à la recherche.", "⚠️")
        return
    searches = _searches()
    searches[name] = state.snapshot_state()
    if state.save_or_report(save_searches, searches, success=f"Recherche « {name} » enregistrée"):
        st.session_state["search_name"] = ""


def _load_search(name: str) -> None:
    snapshot = _searches().get(name)
    if snapshot is not None:
        state.restore_state(snapshot)
        state.flash(f"Recherche « {name} » chargée")


def _delete_search(name: str) -> None:
    searches = _searches()
    if searches.pop(name, None) is not None:
        state.save_or_report(save_searches, searches, success=f"Recherche « {name} » supprimée")


def _saved_searches() -> None:
    searches = _searches()
    with st.expander(f"💾 Recherches sauvegardées ({len(searches)})"):
        if searches:
            names = sorted(searches)
            state.ensure_option("search_pick", names)
            pick = st.selectbox("Recherche", names, key="search_pick")
            c_load, c_del = st.columns(2)
            c_load.button(
                "📂 Charger",
                key="btn_search_load",
                width="stretch",
                on_click=_load_search,
                args=(pick,),
                help="Restaure filtres, vue, sélection et réglages des graphiques.",
            )
            c_del.button(
                "🗑 Supprimer",
                key="btn_search_del",
                width="stretch",
                on_click=_delete_search,
                args=(pick,),
            )
        st.text_input("Nom", key="search_name", placeholder="ex : DC gauchers < 23 ans")
        st.button(
            "💾 Sauvegarder la recherche actuelle",
            key="btn_search_save",
            width="stretch",
            on_click=_save_search,
        )


# ── Source & ajustements ─────────────────────────────────────────
CONCAT_HELP = (
    "F9 : seule la saison la plus récente est retenue. Pour un même UID, le premier "
    "export de cette saison fait foi, même si des cellules sont vides. "
    "Sans saison : les totaux de carrière sont additionnés et les taux pondérés par "
    "les minutes. Les mesures du Tuner restent celles du premier bloc renseigné."
)


def _pick_source(
    path_label: str, upload_label: str, default_path: str, hint: str, idx: int
) -> tuple[str, object] | None:
    """(clé, source) d'un CSV ; un fichier importé prime sur le chemin."""
    path_key, auto_key = f"csv_path_{idx}", f"_csv_default_{idx}"
    ss = st.session_state
    # Un champ à clé conserve son ancienne valeur entre deux exports F9.
    if path_key not in ss or ss[path_key] == ss.get(auto_key):
        ss[path_key] = default_path
    ss[auto_key] = default_path
    csv_path = st.text_input(path_label, key=path_key)
    uploaded = st.file_uploader(upload_label, type=["csv"], key=f"csv_upload_{idx}")
    if uploaded is not None:
        return uploaded.file_id, uploaded
    if os.path.isfile(csv_path):
        return f"{csv_path}:{os.stat(csv_path).st_mtime_ns}", csv_path
    st.info(hint)
    return None


def render_source() -> tuple[pd.DataFrame, str]:
    st.markdown(
        "<h2 style='font-size:1.3rem'>⚙️ Configuration</h2>", unsafe_allow_html=True
    )
    # Par défaut : export le plus récent, puis le précédent
    exports = recent_exports()
    sources = []
    with st.expander("📂 Source de données", expanded=not exports):
        st.caption(
            "Le dernier CSV du dossier output_files est chargé à l’ouverture et à "
            "l’actualisation, sauf si tu choisis un autre chemin ou importes un fichier."
        )
        st.button("Actualiser les CSV", key="refresh_csv")
        st.caption(
            "Stats Lab : ouvre le F9 enrichi ou la simulation seule. Un complément sans "
            "saison se charge seul ou avec une carrière sans saison."
        )
        n_files = int(
            st.number_input(
                "Nombre de CSV",
                min_value=1,
                value=1,
                step=1,
                key="n_csv",
                help=CONCAT_HELP,
            )
        )
        for i in range(n_files):
            n = i + 1
            suffix = f" n°{n}" if n_files > 1 else ""
            src = _pick_source(
                f"Chemin du CSV{suffix}",
                f"… ou importer le CSV{suffix}",
                exports[i] if i < len(exports) else "",
                f"Indique le chemin du CSV{suffix} ou importe un fichier.",
                i,
            )
            if src is not None:
                sources.append(src)
            elif i == 0:
                st.stop()

    # Reconstruit seulement si les sources changent
    source_key = "|".join(key for key, _ in sources)
    if st.session_state.get("_src_key") != source_key:
        try:
            frames = [
                load_from_path(src) if isinstance(src, str) else load_from_upload(src)
                for _, src in sources
            ]
            df_raw = build_dataset(frames)
        except (ValueError, OSError, OverflowError) as e:
            st.error(f"Erreur chargement : {e}")
            st.stop()
        st.session_state._df_raw = df_raw
        st.session_state._src_rows = sum(len(f) for f in frames if not is_lab_only(f))
        st.session_state._lab_unmatched = (
            sum((~f["UID"].isin(df_raw["UID"])).sum() for f in frames if is_lab_only(f))
            if "season" not in df_raw and len(frames) > 1
            else 0
        )
        st.session_state._src_key = source_key

    df_raw = st.session_state._df_raw
    n_merged = st.session_state._src_rows - len(df_raw)
    files = ", ".join(
        os.path.basename(src) if isinstance(src, str) else src.name for _, src in sources
    )
    info = f"✅ {len(df_raw)} joueurs · {files}"
    if "season" in df_raw:
        seasons = df_raw["season"].dropna().unique()
        if len(seasons):
            info += f" · Saison retenue : {seasons[0]}"
    elif n_merged > 0:
        info += f" ({n_merged} fusionnés)"
    st.caption(info)
    if unmatched := st.session_state._lab_unmatched:
        st.warning(f"Stats Lab : {unmatched} UID absents de la carrière, non importés.")
    return df_raw, source_key


def _default_adj_df(df_raw: pd.DataFrame, clubs: list) -> pd.DataFrame:
    div_map = (
        df_raw.groupby("Club")["Division"].first().to_dict()
        if "Division" in df_raw.columns
        else {}
    )
    return pd.DataFrame(
        {
            "Club": clubs,
            "Ligue": [div_map.get(c, "") for c in clubs],
            "Possession": [0.5] * len(clubs),
        }
    )


def _sync_adjustments(df_raw: pd.DataFrame) -> None:
    """Initialise / complète st.session_state.adj_df et ligue_mod."""
    clubs = (
        sorted(df_raw["Club"].dropna().unique().tolist())
        if "Club" in df_raw.columns
        else []
    )
    if "adj_df" not in st.session_state:
        adj_df = _default_adj_df(df_raw, clubs)
        club_settings, ligue_mod = load_adj_settings()
        for club, rec in club_settings.items():
            m = adj_df["Club"] == club
            if m.any():
                adj_df.loc[m, "Possession"] = float(rec.get("Possession", 0.5))
        st.session_state.adj_df = adj_df
        st.session_state.ligue_mod = ligue_mod
        return

    existing = set(st.session_state.adj_df["Club"].tolist())
    new_clubs = [c for c in clubs if c not in existing]
    if new_clubs:
        st.session_state.adj_df = pd.concat(
            [st.session_state.adj_df, _default_adj_df(df_raw, new_clubs)],
            ignore_index=True,
        )
    if "ligue_mod" not in st.session_state:
        _, st.session_state.ligue_mod = load_adj_settings()


def _adjusted_df(df_raw: pd.DataFrame, source_key: str) -> pd.DataFrame:
    """df_raw ajusté, recalculé seulement si la source ou les réglages changent."""
    sig = (
        source_key,
        int(pd.util.hash_pandas_object(st.session_state.adj_df).sum()),
        hash(frozenset(st.session_state.ligue_mod.items())),
    )
    if "df_adj" not in st.session_state or st.session_state.get("_adj_sig") != sig:
        st.session_state.df_adj = apply_adjustments(
            df_raw, st.session_state.adj_df, st.session_state.ligue_mod
        )
        st.session_state._adj_sig = sig
    return st.session_state.df_adj


# ── Postes ───────────────────────────────────────────────────────
# Callbacks plutôt que st.rerun() : un rerun en pleine sidebar purgerait l'état
# des widgets pas encore affichés (vue, type de graphique…) et les réinitialiserait.
def _set_pos_mode(mode: str) -> None:
    st.session_state["pos_filter_mode"] = mode


def _reset_pos() -> None:
    st.session_state["pos_sel_combos"] = set()


def _toggle_pos(cell: tuple) -> None:
    st.session_state["pos_sel_combos"] ^= {cell}


def _position_selector() -> None:
    section_title("Poste")
    if "pos_filter_mode" not in st.session_state:
        st.session_state["pos_filter_mode"] = "OU"
    if "pos_sel_combos" not in st.session_state:
        st.session_state["pos_sel_combos"] = set()

    mode = st.session_state["pos_filter_mode"]
    c_or, c_and, c_reset = st.columns(3)
    for col, label, key in ((c_or, "OU", "btn_pos_or"), (c_and, "ET", "btn_pos_and")):
        with col:
            st.button(
                label,
                key=key,
                type="primary" if mode == label else "secondary",
                width="stretch",
                on_click=_set_pos_mode,
                args=(label,),
            )
    with c_reset:
        st.button("✕ Reset", key="btn_pos_reset", width="stretch", on_click=_reset_pos)

    selected = st.session_state["pos_sel_combos"]
    for row_label, row in zip(POS_ROW_LABELS, POS_GRID):
        cells = st.columns([0.7, 1, 1, 1])
        cells[0].markdown(
            f"<div style='font-size:10px;color:#666;text-align:right;"
            f"margin-top:6px;padding-right:4px'>{row_label}</div>",
            unsafe_allow_html=True,
        )
        for cell_col, cell in zip(cells[1:], row):
            with cell_col:
                if cell is None:
                    st.markdown(" ")
                    continue
                st.button(
                    position_label(*cell),
                    key=f"posbtn_{cell[0]}_{cell[1]}",
                    type="primary" if cell in selected else "secondary",
                    width="stretch",
                    on_click=_toggle_pos,
                    args=(cell,),
                )


# ── Âge & recrutement ────────────────────────────────────────────
def _age_slider(df: pd.DataFrame) -> tuple[int, int] | None:
    if "Age" not in df.columns or df["Age"].dropna().empty:
        return None
    lo, hi = int(df["Age"].min()), int(df["Age"].max())
    if lo == hi:
        return None
    state.clamp_range("age_range", lo, hi)
    st.session_state["age_range"] = tuple(int(v) for v in st.session_state["age_range"])
    return st.slider("Âge", lo, hi, key="age_range")


def _options(df: pd.DataFrame, col: str) -> list:
    if col not in df.columns:
        return []
    return sorted(df[col].dropna().astype(str).unique().tolist())


def _multi(label: str, df: pd.DataFrame, col: str, key: str) -> list:
    options = _options(df, col)
    state.ensure_multi(key, options)
    if not options:
        return []
    return st.multiselect(label, options, key=key, placeholder="Tous")


def _cost_input(label: str, key: str, df: pd.DataFrame, col: str):
    if col not in df.columns:
        return None
    state.ensure(key, None, lambda v: v is None or v >= 0)
    return st.number_input(
        label, min_value=0.0, step=0.5, key=key, placeholder="Illimité"
    )


def _recruitment_filters(df: pd.DataFrame, formulas: list[dict]) -> dict:
    with st.expander("🎯 Recrutement"):
        value_max = _cost_input("Valeur max (M€)", "rec_value_max", df, VALUE_COL)
        wage_max = _cost_input("Salaire max (K€/mois)", "rec_wage_max", df, WAGE_COL)
        filters = {
            "Division": _multi("Ligues", df, "Division", "rec_leagues"),
            "Club": _multi("Clubs", df, "Club", "rec_clubs"),
            "Nat": _multi("Nationalités", df, "Nat", "rec_nats"),
            "Preferred Foot": _multi("Pied", df, "Preferred Foot", "rec_feet"),
            "Home-Grown Status": _multi(
                "Formation", df, "Home-Grown Status", "rec_homegrown"
            ),
        }
        roles = [NO_ROLE] + [f["name"] for f in formulas]
        state.ensure_option("rec_role", roles)
        role = st.selectbox(
            "Score de rôle minimum",
            roles,
            key="rec_role",
            help="Garde les joueurs dont le score de la formule atteint le seuil.",
        )
        state.ensure("rec_role_min", 0)
        role_min = st.slider(
            "Seuil (/100)", 0, 100, step=5, key="rec_role_min", disabled=role == NO_ROLE
        )
    return {
        "costs": {VALUE_COL: value_max, WAGE_COL: wage_max},
        "categories": filters,
        "role": (role, role_min),
    }


# ── Filtres avancés ──────────────────────────────────────────────
def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _parse_bound(text, fallback: float, s_min: float, s_max: float) -> float:
    try:
        return _clamp(float(text), s_min, s_max)
    except (ValueError, TypeError):
        return fallback


def _on_bound_text(s_key, lo_key, hi_key, s_min, s_max) -> None:
    """Synchronise le slider après saisie d'une borne."""
    cur_lo, cur_hi = st.session_state[s_key]
    lo = _parse_bound(st.session_state[lo_key], cur_lo, s_min, s_max)
    hi = _parse_bound(st.session_state[hi_key], cur_hi, s_min, s_max)
    st.session_state[s_key] = (min(lo, hi), max(lo, hi))


def _on_slider(s_key, lo_key, hi_key) -> None:
    lo, hi = st.session_state[s_key]
    st.session_state[lo_key] = f"{lo:.6g}"
    st.session_state[hi_key] = f"{hi:.6g}"


def _range_filter(df: pd.DataFrame, col: str, pct_mode: bool) -> dict:
    """Slider + champs min/max synchronisés pour une colonne."""
    use_pct = pct_mode and col.lower() != "age"
    if use_pct:
        s_min, s_max, step = 0.0, 100.0, 1.0
    else:
        vals = df[col].dropna()
        s_min, s_max = float(vals.min()), float(vals.max())
        step = max((s_max - s_min) / 200, 0.01)

    s_key, lo_key, hi_key = f"adv_{col}", f"adv_lo_{col}", f"adv_hi_{col}"
    lo, hi = st.session_state.get(s_key, (s_min, s_max))
    st.session_state[s_key] = (_clamp(lo, s_min, s_max), _clamp(hi, s_min, s_max))
    cur_lo, cur_hi = st.session_state[s_key]
    if lo_key not in st.session_state:
        st.session_state[lo_key] = f"{cur_lo:.6g}"
    if hi_key not in st.session_state:
        st.session_state[hi_key] = f"{cur_hi:.6g}"

    st.markdown(
        f"<span style='font-size:12px;color:#aaa;letter-spacing:.08em'>"
        f"{escape(col)}</span>",
        unsafe_allow_html=True,
    )
    text_args = (s_key, lo_key, hi_key, s_min, s_max)
    c_lo, c_slider, c_hi = st.columns([1, 4, 1])
    with c_lo:
        st.text_input(
            "Min",
            key=lo_key,
            on_change=_on_bound_text,
            args=text_args,
            label_visibility="collapsed",
        )
    with c_slider:
        lo, hi = st.slider(
            col,
            s_min,
            s_max,
            key=s_key,
            step=float(f"{step:.3g}"),
            on_change=_on_slider,
            args=(s_key, lo_key, hi_key),
            label_visibility="collapsed",
        )
    with c_hi:
        st.text_input(
            "Max",
            key=hi_key,
            on_change=_on_bound_text,
            args=text_args,
            label_visibility="collapsed",
        )
    return {"lo": lo, "hi": hi, "pct": use_pct}


def _advanced_filters(df_adj: pd.DataFrame) -> dict:
    with st.expander("🔍 Filtres avancés", expanded=False):
        state.ensure("adv_pct_mode", False)
        pct_mode = st.checkbox(
            "Bornes en percentiles",
            key="adv_pct_mode",
            help="Les bornes portent sur le percentile dans la population filtrée.",
        )
        options = stat_columns(df_adj)
        state.ensure_multi("adv_filter_cols", options)
        cols = st.multiselect("Colonnes à filtrer", options=options, key="adv_filter_cols")
        filters = {}
        for col in cols:
            if df_adj[col].nunique() <= 1:
                st.caption(f"{col} : colonne vide ou constante, filtre ignoré.")
                continue
            filters[col] = _range_filter(df_adj, col, pct_mode)
        return filters


def _filter_population(
    df: pd.DataFrame, age_range, rec: dict, adv_filters: dict
) -> pd.DataFrame:
    pop = df
    combos = st.session_state.get("pos_sel_combos", set())
    if combos and "_pos_combos" in pop.columns:
        if st.session_state.get("pos_filter_mode", "OU") == "ET":
            pop = pop[pop["_pos_combos"].apply(lambda s: combos.issubset(s))]
        else:
            pop = pop[pop["_pos_combos"].apply(lambda s: bool(s & combos))]
    if age_range is not None:
        pop = pop[pop["Age"].between(*age_range)]
    for col, limit in rec["costs"].items():
        if limit is not None and col in pop.columns:
            pop = pop[pop[col] <= limit]
    for col, values in rec["categories"].items():
        if values:
            pop = pop[pop[col].astype(str).isin(values)]

    for col, f in adv_filters.items():
        if col not in pop.columns:
            continue
        if f["pct"]:
            pct = pop[col].rank(pct=True) * 100
            pop = pop[(pct >= f["lo"]) & (pct <= f["hi"])]
        else:
            pop = pop[(pop[col] >= f["lo"]) & (pop[col] <= f["hi"])]
    return pop


# ── Options d'analyse ────────────────────────────────────────────
def _analysis_options() -> tuple[bool, float]:
    state.ensure("by_position", True)
    by_position = st.checkbox(
        "📍 Rôles comparés au poste",
        key="by_position",
        help=(
            "Les scores et percentiles d'une formule associée à des postes sont "
            "calculés parmi les joueurs de ces postes uniquement."
        ),
    )
    state.ensure("smooth_on", False)
    smooth_on = st.checkbox(
        "🧮 Lisser les petits temps de jeu",
        key="smooth_on",
        help=(
            "Lissage bayésien des stats /90 et ratios : (valeur × minutes + "
            "moyenne × poids) / (minutes + poids). Évite les faux cracks à 300 minutes."
        ),
    )
    state.ensure("smooth_k", SMOOTHING_K)
    smooth_k = st.slider(
        "Poids de la moyenne (minutes)",
        60,
        2700,
        step=60,
        key="smooth_k",
        disabled=not smooth_on,
    )
    return by_position, (smooth_k if smooth_on else 0)


# ── Joueurs ──────────────────────────────────────────────────────
def _player_selector(ctx: state.Ctx) -> list:
    pop = ctx.pop
    labels = pop["Name"].astype(str)
    if "Club" in pop.columns:
        labels = labels + " — " + pop["Club"].fillna("").astype(str)
    names = dict(zip(pop["UID"].tolist(), labels))
    options = sorted(names, key=names.get)
    state.ensure_multi(state.SELECTED_KEY, options)
    selected = st.multiselect(
        f"Sélectionner jusqu'à {MAX_PLAYERS} joueurs",
        options=options,
        format_func=names.get,
        max_selections=MAX_PLAYERS,
        key=state.SELECTED_KEY,
    )
    for uid in selected:
        row = pop.loc[pop["UID"] == uid].iloc[0]
        label, color = reliability(row.get("Mins"))
        c_name, c_open, c_star = st.columns([6, 1, 1], vertical_alignment="center")
        c_name.markdown(
            f"<span title='{label} ({row.get('Mins', 0):.0f} min)' "
            f"style='color:{color}'>●</span> {escape(str(row['Name']))}",
            unsafe_allow_html=True,
        )
        c_open.button(
            "🔎",
            key=f"btn_open_{uid}",
            help="Ouvrir dans l'analyse",
            on_click=state.open_analysis,
            args=(uid,),
        )
        c_star.button(
            "⭐" if state.in_shortlist(uid) else "☆",
            key=f"btn_star_{uid}",
            help="Ajouter / retirer de la shortlist",
            on_click=state.toggle_shortlist,
            args=(uid, state.player_info(row)),
        )
    if selected:
        st.button(
            "✕ Vider la sélection",
            key="btn_clear_sel",
            width="stretch",
            on_click=state.clear_selection,
        )
    return selected
