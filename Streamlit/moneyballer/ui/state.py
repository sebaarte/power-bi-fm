"""État de session partagé : persistance des widgets, sélection, messages, contexte."""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.config import MAX_PLAYERS, SCORE_COL, SHORTLIST_STATUSES
from moneyballer.data.positions import POSITION_LABELS, position_label
from moneyballer.storage import (
    StorageError,
    load_app_settings,
    load_shortlist,
    save_app_settings,
    save_shortlist,
)

# ── Navigation ───────────────────────────────────────────────────
NAV_KEY = "view_tab"
VIEW_DATA = "📊 Data"
VIEW_ANALYSE = "🔎 Analyse"
VIEW_SHORTLIST = "⭐ Shortlist"
VIEW_SQUAD = "🏟️ Effectif"
VIEW_EVOLUTION = "📈 Évolution"
VIEW_FORMULAS = "🧮 Formules"
VIEW_SETTINGS = "⚙️ Réglages"
VIEWS = [
    VIEW_DATA,
    VIEW_ANALYSE,
    VIEW_SHORTLIST,
    VIEW_SQUAD,
    VIEW_EVOLUTION,
    VIEW_FORMULAS,
    VIEW_SETTINGS,
]

SELECTED_KEY = "selected_ids"
ANALYSIS_KEY = "analysis_player"

# ── Persistance des widgets ──────────────────────────────────────
# Streamlit efface l'état d'un widget dès qu'un run ne l'affiche pas (autre
# onglet, autre mode). Réaffecter la valeur en début de run la conserve.
# Seuls des widgets dont la valeur est modifiable par l'API sont listés
# (jamais de boutons, uploads, data_editor ni tableaux sélectionnables).
VIEW_KEYS = frozenset(
    {
        # Data
        "chart_type",
        "pct_mode",
        "radar_formulas",
        "radar_grid_cols",
        "custom_radar_cols",
        "radar_score_col",
        "radar_show_values",
        "scatter_x",
        "scatter_y",
        "show_outliers",
        "outlier_k",
        "scatter_color",
        "scatter_size",
        "scatter_reliability",
        "scatter_pareto",
        "tbl_template",
        "tbl_extra_cols",
        "tbl_name_search",
        "tbl_filter_cols_sel",
        # Analyse
        ANALYSIS_KEY,
        "analysis_grid_cols",
        "analysis_pct_mode",
        "analysis_vs_starter",
        "sim_max_age",
        "sim_max_value",
        "sim_same_pos",
        # Autres vues
        "sl_status",
        "sl_tag",
        "evo_old",
        "evo_new",
        "evo_metric",
        "evo_direction",
        "my_club",
        "poss_ligues",
    }
)
VIEW_PREFIXES = ("tbl_flo_", "tbl_fhi_", "tbl_ftxt_", "ff_")

# Filtres de la sidebar (toujours affichés), sauvegardés avec les recherches
SIDEBAR_KEYS = frozenset(
    {
        "pos_sel_combos",
        "pos_filter_mode",
        "min_mins",
        "age_range",
        "rec_value_max",
        "rec_wage_max",
        "rec_leagues",
        "rec_clubs",
        "rec_nats",
        "rec_feet",
        "rec_homegrown",
        "rec_role",
        "rec_role_min",
        "adv_filter_cols",
        "adv_pct_mode",
        "by_position",
        "smooth_on",
        "smooth_k",
        SELECTED_KEY,
    }
)
SIDEBAR_PREFIXES = ("adv_",)
# Réglages propres à l'utilisateur, pas à une recherche
SEARCH_EXCLUDED = frozenset({"my_club", "poss_ligues"})


def keep_alive() -> None:
    """À appeler en tout début de run, avant tout widget."""
    ss = st.session_state
    for key in list(ss.keys()):
        if isinstance(key, str) and (key in VIEW_KEYS or key.startswith(VIEW_PREFIXES)):
            ss[key] = ss[key]


def ensure(key: str, default, valid=None) -> None:
    """Initialise un widget (sans paramètre de valeur par défaut) ou corrige sa valeur."""
    ss = st.session_state
    if key not in ss or (valid is not None and not valid(ss[key])):
        ss[key] = default


def ensure_option(key: str, options: list, default=None) -> None:
    """Valeur d'un selectbox/radio toujours présente dans les options."""
    if not options:
        return
    fallback = default if default in options else options[0]
    ensure(key, fallback, lambda v: v in options)


def ensure_multi(key: str, options, default=()) -> None:
    """Retire d'un multiselect les valeurs qui ne sont plus proposées."""
    allowed = set(options)
    current = st.session_state.get(key, list(default))
    st.session_state[key] = [v for v in current if v in allowed]


def clamp_range(key: str, lo: float, hi: float, default=None) -> None:
    """Borne un slider (valeur simple ou intervalle) à [lo, hi]."""
    ss = st.session_state
    value = ss.get(key, default if default is not None else (lo, hi))
    if isinstance(value, (tuple, list)):
        a, b = (min(max(float(v), lo), hi) for v in value)
        ss[key] = (min(a, b), max(a, b))
    else:
        ss[key] = min(max(type(lo)(value), lo), hi)


# ── Messages ─────────────────────────────────────────────────────
def flash(message: str, icon: str = "✅") -> None:
    """Message affiché en toast au prochain affichage (survit à un rerun)."""
    st.session_state.setdefault("_flash", []).append((message, icon))


def show_flash() -> None:
    for message, icon in st.session_state.pop("_flash", []):
        st.toast(message, icon=icon)


def save_or_report(save_fn, *args, success: str | None = None) -> bool:
    try:
        save_fn(*args)
    except StorageError as e:
        flash(str(e), "❌")
        return False
    if success:
        flash(success)
    return True


# ── Sélection de joueurs (callbacks) ─────────────────────────────
def selection() -> list:
    return list(st.session_state.get(SELECTED_KEY, []))


def add_to_selection(uids) -> None:
    sel = selection()
    skipped = 0
    for uid in uids:
        if uid in sel:
            continue
        if len(sel) >= MAX_PLAYERS:
            skipped += 1
            continue
        sel.append(uid)
    st.session_state[SELECTED_KEY] = sel
    if skipped:
        flash(f"Sélection limitée à {MAX_PLAYERS} joueurs.", "⚠️")


def remove_from_selection(uids) -> None:
    drop = set(uids)
    st.session_state[SELECTED_KEY] = [u for u in selection() if u not in drop]


def clear_selection() -> None:
    st.session_state[SELECTED_KEY] = []


def open_analysis(uid) -> None:
    st.session_state[ANALYSIS_KEY] = uid
    st.session_state[NAV_KEY] = VIEW_ANALYSE


# ── Shortlist ────────────────────────────────────────────────────
def shortlist() -> dict:
    if "shortlist" not in st.session_state:
        st.session_state.shortlist = load_shortlist()
    return st.session_state.shortlist


def in_shortlist(uid) -> bool:
    return str(uid) in shortlist()


SHORTLIST_ROW_PREFIX = "slrow_"
NO_POSITION_FILTER = "Sans filtre"


def filter_positions() -> list[str]:
    """Postes cochés dans la grille de la sidebar, dans l'ordre du terrain."""
    labels = {position_label(*c) for c in st.session_state.get("pos_sel_combos", set())}
    return [p for p in POSITION_LABELS if p in labels]


def shortlist_group(entry: dict) -> str:
    """Groupe d'un joueur : postes filtrés au moment de son ajout."""
    return ", ".join(entry.get("positions") or []) or NO_POSITION_FILTER


def remove_from_shortlist(key) -> None:
    """Retire un joueur de la shortlist et oublie l'état de ses champs."""
    key = str(key)
    entry = shortlist().pop(key, None)
    if entry is None:
        return
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith(SHORTLIST_ROW_PREFIX) and k.endswith(f"_{key}"):
            del st.session_state[k]
    save_or_report(
        save_shortlist,
        shortlist(),
        success=f"{entry.get('name') or 'Joueur'} retiré de la shortlist",
    )


def toggle_shortlist(uid, info: dict) -> None:
    """Ajoute (statut « À suivre », postes du filtre courant) ou retire un joueur."""
    sl = shortlist()
    key = str(uid)
    if key in sl:
        remove_from_shortlist(key)
        return
    sl[key] = {
        "uid": int(uid),
        "name": info.get("name", ""),
        "club": info.get("club", ""),
        "status": SHORTLIST_STATUSES[0],
        "tags": "",
        "notes": "",
        "added": date.today().isoformat(),
        "positions": filter_positions(),
    }
    save_or_report(
        save_shortlist,
        sl,
        success=f"⭐ {info.get('name', 'Joueur')} ajouté à la shortlist "
        f"({shortlist_group(sl[key])})",
    )


def player_info(row: pd.Series) -> dict:
    return {"name": str(row.get("Name", "")), "club": str(row.get("Club", ""))}


# ── Mon club ─────────────────────────────────────────────────────
MY_CLUB_KEY = "my_club"


def app_settings() -> dict:
    if "_app_settings" not in st.session_state:
        st.session_state._app_settings = load_app_settings()
    return st.session_state._app_settings


def my_club() -> str | None:
    return app_settings().get(MY_CLUB_KEY)


def save_my_club() -> None:
    """Callback du sélecteur de club : mémorise le club entre les sessions."""
    settings = app_settings()
    settings[MY_CLUB_KEY] = st.session_state.get(MY_CLUB_KEY)
    save_or_report(save_app_settings, settings, success=f"Mon club : {settings[MY_CLUB_KEY]}")


# ── Recherches sauvegardées ──────────────────────────────────────
def _encode(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, tuple):
        return {"__tuple__": [_encode(v) for v in value]}
    if isinstance(value, (set, frozenset)):
        return {"__set__": [_encode(v) for v in value]}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    return value


def _decode(value):
    if isinstance(value, dict) and "__tuple__" in value:
        return tuple(_decode(v) for v in value["__tuple__"])
    if isinstance(value, dict) and "__set__" in value:
        return {_decode(v) for v in value["__set__"]}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def _searchable(key) -> bool:
    if not isinstance(key, str) or key in SEARCH_EXCLUDED or key.startswith("ff_"):
        return False
    return (
        key in VIEW_KEYS
        or key in SIDEBAR_KEYS
        or key == NAV_KEY
        or key.startswith(VIEW_PREFIXES + SIDEBAR_PREFIXES)
    )


def snapshot_state() -> dict:
    """Filtres, vue et réglages des graphiques, sérialisables en JSON."""
    ss = st.session_state
    return {k: _encode(ss[k]) for k in ss.keys() if _searchable(k)}


def restore_state(snapshot: dict) -> None:
    """Callback : réapplique un état sauvegardé (les vues revalident les valeurs)."""
    for key, value in snapshot.items():
        if _searchable(key):
            st.session_state[key] = _decode(value)


# ── Contexte partagé par les vues ────────────────────────────────
@dataclass
class Ctx:
    full: pd.DataFrame  # tous les joueurs ajustés, sans formule
    base: pd.DataFrame  # minutes min. + lissage + formules : référence globale
    pop: pd.DataFrame  # population filtrée + formules
    selected: list
    formulas: list[dict]  # formules calculées
    by_position: bool

    def row(self, uid) -> pd.Series | None:
        """Ligne d'un joueur : population filtrée, sinon base, sinon export complet."""
        for df in (self.pop, self.base, self.full):
            match = df[df["UID"] == uid]
            if not match.empty:
                return match.iloc[0]
        return None

    def label(self, uid) -> str:
        row = self.row(uid)
        if row is None:
            return str(uid)
        club = row.get("Club")
        return f"{row['Name']} — {club}" if isinstance(club, str) and club else row["Name"]

    def players(self) -> list[dict]:
        """Joueurs sélectionnés présents dans la population (homonymes distingués)."""
        rows = [
            (uid, self.pop[self.pop["UID"] == uid]) for uid in self.selected
        ]
        rows = [(uid, r.iloc[0]) for uid, r in rows if not r.empty]
        names = [r["Name"] for _, r in rows]
        return [
            {
                "id": uid,
                "name": (
                    f"{r['Name']} ({r.get('Club', '')})"
                    if names.count(r["Name"]) > 1
                    else r["Name"]
                ),
                "row": r,
                "score": float(r.get(SCORE_COL, 0.0)),
            }
            for uid, r in rows
        ]

    def formula(self, name: str) -> dict | None:
        return next((f for f in self.formulas if f["name"] == name), None)


def fmt_millions(v) -> str:
    return "—" if pd.isna(v) else f"{v:.1f} M€"
