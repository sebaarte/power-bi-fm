"""Vue Formules : création et édition des scores personnalisés."""

import pandas as pd
import streamlit as st

from moneyballer.analysis import stat_columns
from moneyballer.config import LOWER_IS_BETTER
from moneyballer.data.metrics import (
    formula_components,
    reference_population,
    score_formula,
)
from moneyballer.data.positions import POSITION_LABELS
from moneyballer.storage import save_custom_cols
from moneyballer.ui import state
from moneyballer.ui.components import section_title

NEW = "new"
POSITIONS_HELP = (
    "Postes du rôle : la vue 🔎 Analyse propose ce rôle aux joueurs qui occupent "
    "l'un de ces postes, et les scores sont comparés à ces joueurs si l'option "
    "« Rôles comparés au poste » est active."
)
INVERT_HELP = "Une valeur basse est meilleure (ex. Poss Lost/90) : le percentile est inversé."


def _k(tag: str, field: str) -> str:
    return f"ff_{tag}_{field}"


def _formulas() -> list[dict]:
    return st.session_state.custom_cols


def render(ctx: state.Ctx) -> None:
    section_title("Formules personnalisées")
    st.caption(
        "Une formule combine plusieurs statistiques en un score sur 100 : moyenne "
        "pondérée des percentiles de chaque statistique (inversés pour celles où "
        "plus bas = mieux). Les formules sont disponibles dans le radar, le scatter "
        "et le tableau ; les postes associés en font un rôle dans la vue 🔎 Analyse."
    )
    base_cols = set(ctx.full.columns)
    stat_options = stat_columns(ctx.full)
    if _formulas():
        section_title("Formules existantes")
        for i, formula in enumerate(_formulas()):
            _render_existing(i, formula, ctx, stat_options, base_cols)
    section_title("Nouvelle formule")
    _formula_form(NEW, ctx, stat_options, base_cols)


# ── Liste ────────────────────────────────────────────────────────
def _render_existing(
    i: int, formula: dict, ctx: state.Ctx, stat_options: list, base_cols: set
) -> None:
    editing = st.session_state.get(f"editing_{i}", False)
    positions = formula.get("positions", [])
    title = f"**{formula['name']}**" + (f" · {', '.join(positions)}" if positions else "")
    with st.expander(title, expanded=editing):
        if editing:
            _formula_form(f"e{i}", ctx, stat_options, base_cols, index=i)
            return
        if formula["name"] in base_cols:
            st.warning(
                "⚠️ Ce nom est aussi celui d'une colonne de statistiques : la formule "
                "n'est pas calculée pour ne pas l'écraser. Renomme-la."
            )
        comps = formula_components(formula)
        st.dataframe(
            pd.DataFrame(
                {
                    "Statistique": [c["col"] for c in comps],
                    "Poids": [c["weight"] for c in comps],
                    "Sens": ["↓ plus bas = mieux" if c["invert"] else "↑" for c in comps],
                }
            ),
            hide_index=True,
        )
        st.caption("Postes : " + (", ".join(positions) or "—"))
        last = len(_formulas()) - 1
        buttons = [
            ("✏️ Modifier", "edit", _start_edit, (i,), False),
            ("📄 Dupliquer", "dup", _duplicate, (i,), False),
            ("⬆", "up", _move, (i, -1), i == 0),
            ("⬇", "down", _move, (i, 1), i == last),
            ("🗑 Supprimer", "del", _delete, (i,), False),
        ]
        for col, (label, tag, fn, args, disabled) in zip(
            st.columns([2, 2, 1, 1, 2]), buttons
        ):
            col.button(
                label,
                key=f"btn_cc_{tag}_{i}",
                on_click=fn,
                args=args,
                disabled=disabled,
                width="stretch",
            )


def _stop_edits() -> None:
    """Les index changent : on ferme toute édition en cours."""
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith("editing_"):
            st.session_state[key] = False
        if isinstance(key, str) and key.startswith("ff_e"):
            del st.session_state[key]


def _save_all(formulas: list[dict], success: str) -> bool:
    st.session_state.custom_cols = formulas
    return state.save_or_report(save_custom_cols, formulas, success=success)


def _start_edit(i: int) -> None:
    _stop_edits()
    tag = f"e{i}"
    formula = _formulas()[i]
    ss = st.session_state
    ss[_k(tag, "name")] = formula["name"]
    ss[_k(tag, "cols")] = [c["col"] for c in formula["components"]]
    ss[_k(tag, "pos")] = [p for p in formula.get("positions", []) if p in POSITION_LABELS]
    for comp in formula_components(formula):
        ss[_k(tag, f"w_{comp['col']}")] = comp["weight"]
        ss[_k(tag, f"inv_{comp['col']}")] = comp["invert"]
    ss[f"editing_{i}"] = True


def _cancel_edit(i: int) -> None:
    st.session_state[f"editing_{i}"] = False
    _clear_form(f"e{i}")


def _clear_form(tag: str) -> None:
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(f"ff_{tag}_"):
            del st.session_state[key]


def _delete(i: int) -> None:
    _stop_edits()
    formulas = list(_formulas())
    removed = formulas.pop(i)
    _save_all(formulas, f"🗑 Formule « {removed['name']} » supprimée")


def _duplicate(i: int) -> None:
    _stop_edits()
    formulas = list(_formulas())
    names = {f["name"] for f in formulas}
    copy = {
        **formulas[i],
        "components": [dict(c) for c in formulas[i]["components"]],
        "positions": list(formulas[i].get("positions", [])),
    }
    name = f"{copy['name']} (copie)"
    n = 2
    while name in names:
        name = f"{copy['name']} (copie {n})"
        n += 1
    copy["name"] = name
    formulas.insert(i + 1, copy)
    _save_all(formulas, f"📄 « {name} » créée")


def _move(i: int, delta: int) -> None:
    _stop_edits()
    formulas = list(_formulas())
    j = i + delta
    if 0 <= j < len(formulas):
        formulas[i], formulas[j] = formulas[j], formulas[i]
        _save_all(formulas, "Ordre des formules mis à jour")


# ── Formulaire création / édition ────────────────────────────────
def _draft(tag: str) -> dict:
    ss = st.session_state
    cols = ss.get(_k(tag, "cols"), [])
    return {
        "name": ss.get(_k(tag, "name"), "").strip(),
        "components": [
            {
                "col": c,
                "weight": float(ss.get(_k(tag, f"w_{c}"), 1.0)),
                "invert": bool(ss.get(_k(tag, f"inv_{c}"), c in LOWER_IS_BETTER)),
            }
            for c in cols
        ],
        "positions": list(ss.get(_k(tag, "pos"), [])),
    }


def _errors(draft: dict, base_cols: set, index: int | None) -> list[str]:
    errors = []
    if not draft["name"]:
        errors.append("Donne un nom à la formule.")
    elif draft["name"] in base_cols:
        errors.append(
            f"« {draft['name']} » est déjà une colonne de statistiques : choisis un autre nom."
        )
    elif any(
        f["name"] == draft["name"] for j, f in enumerate(_formulas()) if j != index
    ):
        errors.append(f"Une formule « {draft['name']} » existe déjà.")
    if not draft["components"]:
        errors.append("Choisis au moins une statistique.")
    elif sum(c["weight"] for c in draft["components"]) <= 0:
        errors.append("La somme des poids doit être positive.")
    return errors


def _save_form(tag: str, index: int | None, base_cols: set) -> None:
    draft = _draft(tag)
    errors = _errors(draft, base_cols, index)
    if errors:
        state.flash(errors[0], "⚠️")
        return
    formulas = list(_formulas())
    if index is None:
        formulas.append(draft)
        if _save_all(formulas, f"✓ Formule « {draft['name']} » créée"):
            _clear_form(tag)
    else:
        formulas[index] = draft
        if _save_all(formulas, f"✓ Formule « {draft['name']} » enregistrée"):
            _cancel_edit(index)


def _formula_form(
    tag: str,
    ctx: state.Ctx,
    stat_options: list,
    base_cols: set,
    index: int | None = None,
) -> None:
    state.ensure(_k(tag, "name"), "")
    st.text_input("Nom de la formule", key=_k(tag, "name"), placeholder="ex : Box-to-box")
    state.ensure_multi(_k(tag, "cols"), stat_options)
    cols = st.multiselect("Statistiques à combiner", stat_options, key=_k(tag, "cols"))
    state.ensure_multi(_k(tag, "pos"), POSITION_LABELS)
    st.multiselect(
        "Postes du rôle", POSITION_LABELS, key=_k(tag, "pos"), help=POSITIONS_HELP
    )

    if cols:
        section_title("Poids et sens")
        grid = st.columns(min(3, len(cols)))
        for n, col in enumerate(cols):
            with grid[n % len(grid)]:
                w_key, inv_key = _k(tag, f"w_{col}"), _k(tag, f"inv_{col}")
                state.ensure(w_key, 1.0)
                st.number_input(col, min_value=0.0, step=0.1, format="%.3g", key=w_key)
                state.ensure(inv_key, col in LOWER_IS_BETTER)
                st.checkbox("↓ plus bas = mieux", key=inv_key, help=INVERT_HELP)

    draft = _draft(tag)
    errors = _errors(draft, base_cols, index)
    if draft["name"] or draft["components"]:
        for error in errors:
            st.caption(f"⚠️ {error}")
    if draft["components"] and sum(c["weight"] for c in draft["components"]) > 0:
        _preview(ctx, draft)

    c_save, c_cancel = st.columns(2)
    c_save.button(
        "✅ Créer la formule" if index is None else "✅ Enregistrer",
        key=f"btn_ff_save_{tag}",
        disabled=bool(errors),
        on_click=_save_form,
        args=(tag, index, base_cols),
    )
    if index is not None:
        c_cancel.button(
            "✗ Annuler", key=f"btn_ff_cancel_{tag}", on_click=_cancel_edit, args=(index,)
        )


def _preview(ctx: state.Ctx, draft: dict) -> None:
    """Top 5 de la population filtrée avec la formule en cours d'édition."""
    ref = reference_population(ctx.pop, draft, ctx.by_position)
    scores = score_formula(ref, draft, ref)
    top = scores.nlargest(5)
    rows = ref.loc[top.index]
    preview = pd.DataFrame(
        {
            "Joueur": rows["Name"],
            "Club": rows["Club"] if "Club" in rows.columns else "",
            "Postes": rows["Position"] if "Position" in rows.columns else "",
            "Score": top,
        }
    )
    section_title(f"Aperçu — top 5 sur {len(ref)} joueurs de référence")
    st.dataframe(
        preview,
        hide_index=True,
        column_config={
            "Score": st.column_config.ProgressColumn(
                "Score", min_value=0, max_value=100, format="%.0f"
            )
        },
    )
