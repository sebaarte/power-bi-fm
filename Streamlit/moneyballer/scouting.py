"""Outils de scouting : profils percentiles, similarité, effectif, évolution."""

import numpy as np
import pandas as pd

from moneyballer.analysis import age_bracket, pct_rank
from moneyballer.config import (
    GK_PIZZA_CATEGORIES,
    LOWER_IS_BETTER,
    PIZZA_CATEGORIES,
)
from moneyballer.data.metrics import (
    inverted_cols,
    reference_population,
    role_mask,
    score_formula,
)
from moneyballer.data.positions import combo_labels


def player_positions(row: pd.Series) -> set[str]:
    return combo_labels(row.get("_pos_combos", frozenset()) or frozenset())


def is_goalkeeper(row: pd.Series) -> bool:
    return "GK" in player_positions(row)


def position_peers(pop: pd.DataFrame, row: pd.Series, by_position: bool) -> pd.DataFrame:
    """Joueurs partageant au moins un poste avec le joueur (ou toute la population)."""
    if by_position:
        mask = role_mask(pop, player_positions(row))
        if mask.any():
            return pop[mask]
    return pop


def role_formulas(row: pd.Series, formulas: list[dict]) -> list[dict]:
    """Formules dont les postes croisent ceux du joueur."""
    positions = player_positions(row)
    return [f for f in formulas if positions & set(f.get("positions", []))]


def profile_categories(row: pd.Series, columns) -> dict[str, list[str]]:
    """Catégories du graphique pizza présentes dans les données."""
    cats = GK_PIZZA_CATEGORIES if is_goalkeeper(row) else PIZZA_CATEGORIES
    present = set(columns)
    out = {cat: [s for s in stats if s in present] for cat, stats in cats.items()}
    return {cat: stats for cat, stats in out.items() if stats}


def stat_percentile(ref: pd.DataFrame, row: pd.Series, stat: str, invert=None) -> float:
    """Percentile 0-100 orienté « plus haut = mieux »."""
    if invert is None:
        invert = stat in LOWER_IS_BETTER
    value = row.get(stat, np.nan)
    if pd.isna(value):
        return np.nan
    return pct_rank(ref[stat], float(value), invert) * 100


def pizza_items(ref: pd.DataFrame, row: pd.Series, categories: dict) -> list[dict]:
    items = []
    for cat, stats in categories.items():
        for stat in stats:
            pct = stat_percentile(ref, row, stat)
            items.append(
                {
                    "category": cat,
                    "stat": f"{stat} ↓" if stat in LOWER_IS_BETTER else stat,
                    "pct": pct,
                    "text": "—" if pd.isna(pct) else f"{pct:.0f}",
                }
            )
    return items


def strengths_weaknesses(
    ref: pd.DataFrame, row: pd.Series, stats_invert: dict[str, bool], n: int = 5
) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """(n meilleurs, n moins bons percentiles) parmi les stats {stat: inversée}."""
    pcts = {
        stat: stat_percentile(ref, row, stat, invert)
        for stat, invert in stats_invert.items()
        if stat in ref.columns
    }
    ranked = sorted(
        ((s, p) for s, p in pcts.items() if pd.notna(p)), key=lambda sp: sp[1], reverse=True
    )
    n = min(n, len(ranked) // 2) if len(ranked) < 2 * n else n
    return ranked[:n], ranked[::-1][:n]


def analysis_stats(row: pd.Series, formulas: list[dict], columns) -> dict[str, bool]:
    """Stats décrivant le joueur : composantes de ses rôles + catégories pizza."""
    stats: dict[str, bool] = {}
    for f in role_formulas(row, formulas):
        inv = inverted_cols(f)
        for comp in f["components"]:
            stats.setdefault(comp["col"], comp["col"] in inv)
    for cat_stats in profile_categories(row, columns).values():
        for s in cat_stats:
            stats.setdefault(s, s in LOWER_IS_BETTER)
    return {s: inv for s, inv in stats.items() if s in set(columns)}


def similar_players(
    pop: pd.DataFrame, row: pd.Series, stats_invert: dict[str, bool]
) -> pd.Series:
    """Similarité (0-100) de chaque joueur au profil percentile du joueur cible."""
    stats = [s for s in stats_invert if s in pop.columns]
    if not stats or pop.empty:
        return pd.Series(dtype=float)
    matrix = np.column_stack(
        [pct_rank(pop[s], pop[s].values, stats_invert[s]) for s in stats]
    )
    target = np.array(
        [pct_rank(pop[s], float(row.get(s, np.nan)), stats_invert[s]) for s in stats]
    )
    diff = np.nan_to_num(matrix - target, nan=0.5)
    distance = np.sqrt((diff**2).mean(axis=1))
    return pd.Series((1 - distance) * 100, index=pop.index)


def role_standing(ref: pd.DataFrame, name: str, value: float, age=None) -> dict:
    """Percentile, rang et percentile dans la tranche d'âge d'un score de rôle."""
    scores = ref[name].dropna()
    out = {
        "Percentile": pct_rank(scores, value) * 100 if len(scores) else np.nan,
        "Rang": f"{int((scores > value).sum()) + 1} / {len(scores)}",
        "Tranche": None,
        "Pct. tranche": np.nan,
    }
    bracket = age_bracket(age) if age is not None else None
    if bracket and "Age" in ref.columns:
        same = ref.loc[ref["Age"].apply(age_bracket) == bracket, name].dropna()
        if len(same):
            out["Tranche"] = bracket
            out["Pct. tranche"] = pct_rank(same, value) * 100
    return out


def formula_score_of(
    pop: pd.DataFrame, formula: dict, row: pd.Series, by_position: bool
) -> float:
    """Score d'un joueur (même hors population) par rapport à la référence de la formule."""
    ref = reference_population(pop, formula, by_position)
    return float(score_formula(ref, formula, row.to_frame().T).iloc[0])


def club_starters(base: pd.DataFrame, club: str, formulas: list[dict]) -> dict:
    """{formule: titulaire} : joueur du club au poste du rôle ayant le plus de minutes."""
    squad = base[base["Club"] == club] if "Club" in base.columns else base.iloc[0:0]
    starters = {}
    for f in formulas:
        if not f.get("positions") or squad.empty:
            continue
        candidates = squad[role_mask(squad, f["positions"])]
        if not candidates.empty:
            starters[f["name"]] = candidates.loc[candidates["Mins"].idxmax()]
    return starters


def evolution_table(
    old: pd.DataFrame, new: pd.DataFrame, metric: str, uids=None
) -> pd.DataFrame:
    """Avant / après / écart d'une métrique pour les joueurs présents dans les deux exports."""
    info = [c for c in ("UID", "Name", "Club", "Age", "Mins") if c in new.columns]
    left = new[info].copy()
    left["Après"] = new[metric]
    right = pd.DataFrame({"UID": old["UID"], "Avant": old[metric]})
    track_mins = metric != "Mins" and "Mins" in old.columns and "Mins" in new.columns
    if track_mins:
        right["Mins avant"] = old["Mins"]
    out = left.merge(right, on="UID")
    if uids is not None:
        out = out[out["UID"].isin(uids)]
    out["Δ"] = out["Après"] - out["Avant"]
    out["Δ %"] = out["Δ"] / out["Avant"].abs().replace(0, np.nan) * 100
    if track_mins:
        out["Δ min"] = out["Mins"] - out.pop("Mins avant")
    return out
