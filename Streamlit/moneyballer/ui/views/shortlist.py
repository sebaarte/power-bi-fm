"""Vue Shortlist : joueurs suivis, groupés par postes filtrés lors de l'ajout."""

from html import escape

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.config import SHORTLIST_STATUSES, VALUE_COL
from moneyballer.data.positions import POSITION_LABELS
from moneyballer.scouting import role_formulas
from moneyballer.storage import save_shortlist
from moneyballer.ui import state
from moneyballer.ui.components import section_title

ROW = state.SHORTLIST_ROW_PREFIX
COLUMNS = [3, 2, 1.7, 1.7, 2.6, 0.55, 0.55]
HEADERS = ["Joueur", "Meilleur rôle", "Statut", "Tags", "Notes", "", ""]


def _best_role(ctx: state.Ctx, row: pd.Series | None) -> tuple[str, float]:
    if row is None:
        return "—", np.nan
    scores = [
        (f["name"], float(row[f["name"]]))
        for f in role_formulas(row, ctx.formulas)
        if f["name"] in row.index and pd.notna(row[f["name"]])
    ]
    return max(scores, key=lambda s: s[1]) if scores else ("—", np.nan)


def _group_order(label: str) -> tuple:
    """Groupes dans l'ordre du terrain, « Sans filtre » en dernier."""
    if label == state.NO_POSITION_FILTER:
        return (1, 0, label)
    first = label.split(", ")[0]
    rank = POSITION_LABELS.index(first) if first in POSITION_LABELS else len(POSITION_LABELS)
    return (0, rank, label)


def _save_field(entry_key: str, field: str, widget_key: str) -> None:
    sl = state.shortlist()
    if entry_key in sl:
        sl[entry_key][field] = st.session_state.get(widget_key) or ""
        state.save_or_report(save_shortlist, sl, success="Shortlist enregistrée")


def render(ctx: state.Ctx) -> None:
    shortlist = state.shortlist()
    section_title(f"Shortlist ({len(shortlist)})")
    if not shortlist:
        st.info(
            "Ta shortlist est vide : ajoute des joueurs avec ☆ dans la sidebar "
            "ou dans la vue 🔎 Analyse."
        )
        return

    state.ensure_multi("sl_status", SHORTLIST_STATUSES)
    state.ensure("sl_tag", "")
    c_status, c_tag = st.columns([3, 2])
    statuses = c_status.multiselect(
        "Statut", SHORTLIST_STATUSES, key="sl_status", placeholder="Tous"
    )
    tag = c_tag.text_input("Tag contient", key="sl_tag", placeholder="ex : prêt, U21…")
    st.caption(
        "Joueurs groupés selon les postes cochés dans la sidebar au moment de leur "
        "ajout. Statut, tags et notes s'enregistrent automatiquement."
    )

    groups: dict[str, list] = {}
    for key, entry in shortlist.items():
        if statuses and entry.get("status") not in statuses:
            continue
        if tag and tag.lower() not in str(entry.get("tags", "")).lower():
            continue
        groups.setdefault(state.shortlist_group(entry), []).append((key, entry))
    if not groups:
        st.info("Aucun joueur ne correspond à ces filtres.")
        return

    pop_uids = set(ctx.pop["UID"].tolist())
    export = []
    for label in sorted(groups, key=_group_order):
        entries = groups[label]
        with st.expander(f"📍 {label} ({len(entries)})", expanded=True):
            _header()
            for key, entry in entries:
                export.append(_player_row(ctx, key, entry, label))
            in_pop = [e["uid"] for _, e in entries if e["uid"] in pop_uids]
            st.button(
                f"➕ Comparer ce groupe ({len(in_pop)})",
                key=f"btn_sl_cmp_{label}",
                disabled=not in_pop,
                on_click=state.add_to_selection,
                args=(in_pop,),
                help="Ajoute à la sélection les joueurs présents dans la population filtrée.",
            )

    st.download_button(
        "⬇ Exporter la shortlist (CSV)",
        data=pd.DataFrame(export).to_csv(index=False, sep=";").encode("utf-8-sig"),
        file_name="shortlist.csv",
        mime="text/csv",
        key="dl_shortlist",
        on_click="ignore",
    )


def _header() -> None:
    for col, title in zip(st.columns(COLUMNS), HEADERS):
        col.markdown(
            f"<span style='font-size:11px;color:#888;letter-spacing:.08em;"
            f"text-transform:uppercase'>{title}</span>",
            unsafe_allow_html=True,
        )


def _player_row(ctx: state.Ctx, key: str, entry: dict, group: str) -> dict:
    """Ligne éditable d'un joueur ; retourne ses données pour l'export."""
    uid = entry["uid"]
    row = ctx.row(uid)
    role, score = _best_role(ctx, row)
    name = entry.get("name") or (row["Name"] if row is not None else str(uid))
    if row is not None:
        details = " · ".join(
            str(v)
            for v in (
                row.get("Club", ""),
                f"{row.get('Age'):.0f} ans" if pd.notna(row.get("Age")) else "",
                row.get("Position", ""),
                state.fmt_millions(row.get(VALUE_COL, np.nan)),
            )
            if v
        )
    else:
        details = f"{entry.get('club', '')} · absent de l'export chargé"

    c_name, c_role, c_status, c_tags, c_notes, c_open, c_del = st.columns(
        COLUMNS, vertical_alignment="center"
    )
    c_name.markdown(
        f"**{escape(name)}**<br><span style='font-size:12px;color:#888'>"
        f"{escape(details)}</span>",
        unsafe_allow_html=True,
    )
    c_role.markdown(f"{escape(role)} · **{score:.0f}**" if pd.notna(score) else "—")

    fields = {}
    for col, field, widget in (
        (c_status, "status", "selectbox"),
        (c_tags, "tags", "text"),
        (c_notes, "notes", "text"),
    ):
        wkey = f"{ROW}{field}_{key}"
        current = entry.get(field, SHORTLIST_STATUSES[0] if field == "status" else "")
        if widget == "selectbox":
            state.ensure(wkey, current, lambda v: v in SHORTLIST_STATUSES)
            col.selectbox(
                "Statut",
                SHORTLIST_STATUSES,
                key=wkey,
                label_visibility="collapsed",
                on_change=_save_field,
                args=(key, field, wkey),
            )
        else:
            state.ensure(wkey, current)
            col.text_input(
                field.capitalize(),
                key=wkey,
                label_visibility="collapsed",
                placeholder="Tags (séparés par des virgules)" if field == "tags" else "Notes",
                on_change=_save_field,
                args=(key, field, wkey),
            )
        fields[field] = entry.get(field, "")

    c_open.button(
        "🔎",
        key=f"btn_{ROW}open_{key}",
        help="Ouvrir dans l'analyse",
        disabled=row is None,
        on_click=state.open_analysis,
        args=(uid,),
    )
    c_del.button(
        "🗑",
        key=f"btn_{ROW}del_{key}",
        help="Retirer de la shortlist",
        on_click=state.remove_from_shortlist,
        args=(key,),
    )
    return {
        "Groupe (postes)": group,
        "Joueur": name,
        "Détails": details,
        "Meilleur rôle": role,
        "Score rôle": None if pd.isna(score) else round(score),
        "Statut": fields["status"],
        "Tags": fields["tags"],
        "Notes": fields["notes"],
        "Ajouté le": entry.get("added", ""),
    }
