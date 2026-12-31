"""Percentiles, normalisation des radars et indicateurs de scouting."""

import numpy as np
import pandas as pd

from moneyballer.config import (
    AGE_BRACKETS,
    COST_COLS,
    INTERNAL_COLS,
    LOWER_IS_BETTER,
    RELIABILITY_MINS,
    SCORE_COL,
    TUNER_PREFIXES,
)
from moneyballer.data.adjustments import NEU_COLS


def stat_columns(df: pd.DataFrame) -> list[str]:
    """Colonnes numériques exploitables comme statistiques."""
    return [
        c for c in df.select_dtypes(include="number").columns if c not in INTERNAL_COLS
    ]


def pct_rank(ref, values, invert: bool = False):
    """Percentile (0-1) de chaque valeur dans la distribution ref.

    Rang moyen : part des valeurs de ref strictement inférieures + moitié des
    égalités (une colonne constante donne 0.5). invert : plus bas = mieux.
    Retourne le même type que values (Series, ndarray ou float) ; NaN conservés.
    """
    ref_v = np.sort(pd.to_numeric(pd.Series(ref), errors="coerce").dropna().values)
    is_series = isinstance(values, pd.Series)
    is_scalar = np.ndim(values) == 0
    vals = np.atleast_1d(np.asarray(values, dtype=float))
    if len(ref_v) == 0:
        out = np.full(len(vals), np.nan)
    else:
        left = np.searchsorted(ref_v, vals, side="left")
        right = np.searchsorted(ref_v, vals, side="right")
        out = (left + right) / 2 / len(ref_v)
        out[np.isnan(vals)] = np.nan
    if invert:
        out = 1 - out
    if is_series:
        return pd.Series(out, index=values.index)
    return float(out[0]) if is_scalar else out


def percentile_of(pop: pd.DataFrame, col: str, value: float, invert=False) -> float:
    """Percentile (0-100) d'une valeur dans la population."""
    return pct_rank(pop[col], value, invert) * 100


def best_index(pop: pd.DataFrame, score_col: str):
    sc = score_col if score_col in pop.columns else SCORE_COL
    scores = pop[sc].dropna()
    # Score entièrement NaN : repli sur la première ligne
    if scores.empty:
        return pop.index[0]
    return scores.idxmin() if sc in LOWER_IS_BETTER else scores.idxmax()


def _normalized(pop: pd.DataFrame, col: str, pct_mode: bool, invert: bool):
    s = pop[col]
    if pct_mode:
        return pct_rank(s, s, invert)
    lo, hi = s.min(), s.max()
    norm = (s - lo) / (hi - lo if hi != lo else 1)
    return 1 - norm if invert else norm


def compute_refs(
    pop: pd.DataFrame,
    cols: list,
    pct_mode: bool = False,
    score_col: str = SCORE_COL,
    inverted=frozenset(),
) -> tuple[dict, str]:
    """({col: {min, max, mean, p95, best}}, nom du meilleur joueur selon score_col).

    Les axes de `inverted` sont retournés : plus bas = plus loin du centre.
    """
    refs = {}
    best_idx = best_index(pop, score_col)
    for col in cols:
        if col not in pop.columns:
            refs[col] = {"min": 0, "max": 1, "mean": 0.5, "p95": 0.95, "best": 0}
            continue
        norm = _normalized(pop, col, pct_mode, col in inverted)
        refs[col] = {
            "min": pop[col].min(),
            "max": pop[col].max(),
            "mean": 0.5 if pct_mode else float(norm.mean()),
            "p95": 0.95 if pct_mode else float(norm.quantile(0.95)),
            "best": float(norm.loc[best_idx]),
        }
    return refs, pop.loc[best_idx, "Name"]


def player_values(
    row: pd.Series,
    pop: pd.DataFrame,
    refs: dict,
    cols: list,
    pct_mode: bool = False,
    inverted=frozenset(),
) -> np.ndarray:
    """Valeurs normalisées 0-1 d'un joueur sur chaque axe."""
    vals = []
    for col in cols:
        invert = col in inverted
        if col not in row.index or pd.isna(row[col]):
            if col.startswith(TUNER_PREFIXES):
                vals.append(np.nan)
            else:
                vals.append(0.5 if pct_mode else 0.0)
            continue
        v = float(row[col])
        if pct_mode:
            vals.append(pct_rank(pop[col], v, invert))
            continue
        r = refs[col]
        rng = r["max"] - r["min"]
        norm = float(np.clip((v - r["min"]) / rng if rng != 0 else 0.0, 0, 1))
        vals.append(1 - norm if invert else norm)
    return np.array(vals)


def fmt_value(v: float) -> str:
    """Valeur brute compacte pour les annotations."""
    if pd.isna(v):
        return "—"
    return f"{v:.0f}" if abs(v) >= 100 else f"{v:.3g}"


def build_radar_players(
    players: list[dict],
    pop: pd.DataFrame,
    refs: dict,
    cols: list,
    pct_mode: bool,
    score_col: str,
    inverted=frozenset(),
) -> list[dict]:
    """Prépare les joueurs d'un radar : valeurs normalisées, brutes, textes et score."""
    out = []
    for p in players:
        row = p["row"]
        values = player_values(row, pop, refs, cols, pct_mode, inverted)
        raw = {c: float(row[c]) for c in cols if c in row.index}
        score = row.get(score_col, np.nan)
        if pd.isna(score) and not score_col.startswith(TUNER_PREFIXES):
            score = p["score"]
        texts = [
            f"{v * 100:.0f}" if pct_mode and pd.notna(v) else fmt_value(raw.get(c, np.nan))
            for c, v in zip(cols, values)
        ]
        out.append(
            {
                "id": p.get("id"),
                "name": p["name"],
                "values": values,
                "raw": raw,
                "texts": texts,
                "score": float(score),
            }
        )
    return out


def reliability(mins: float) -> tuple[str, str]:
    """(libellé, couleur) de la fiabilité des stats selon les minutes."""
    low, high = RELIABILITY_MINS
    if pd.isna(mins) or mins < low:
        return "Fiabilité faible", "#ff4d4d"
    if mins < high:
        return "Fiabilité moyenne", "#f0a500"
    return "Fiabilité bonne", "#00e676"


def age_bracket(age: float) -> str | None:
    if pd.isna(age):
        return None
    for max_age, label in AGE_BRACKETS:
        if age <= max_age:
            return label
    return AGE_BRACKETS[-1][1]


def rate_columns(df: pd.DataFrame) -> list[str]:
    """Stats exprimées par 90 min ou en ratio (lissables selon les minutes)."""
    return [
        c
        for c in stat_columns(df)
        if c not in COST_COLS
        and not c.startswith(TUNER_PREFIXES)
        and ("/90" in c or "%" in c or c in NEU_COLS)
    ]


def smooth_rates(df: pd.DataFrame, k: float) -> pd.DataFrame:
    """Lissage bayésien : (valeur × minutes + moyenne × k) / (minutes + k).

    La moyenne est pondérée par les minutes ; un joueur avec peu de minutes est
    ramené vers elle, un titulaire garde quasiment sa valeur.
    """
    if k <= 0 or "Mins" not in df.columns or df.empty:
        return df
    df = df.copy()
    cols = rate_columns(df)
    mins = df["Mins"].clip(lower=0).astype(float)
    if mins.sum() == 0:
        return df
    values = df[cols].astype(float)
    means = values.mul(mins, axis=0).sum() / mins.sum()
    df[cols] = values.mul(mins, axis=0).add(means * k, axis=1).div(mins + k, axis=0)
    return df


def pareto_mask(x: np.ndarray, y: np.ndarray, minimize_x: bool = True) -> np.ndarray:
    """Points non dominés : aucun autre n'a un meilleur X et un meilleur Y à la fois."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    mask = np.zeros(len(x), dtype=bool)
    finite = np.flatnonzero(np.isfinite(x) & np.isfinite(y))
    if len(finite) == 0:
        return mask
    xs = x[finite] if minimize_x else -x[finite]
    # À X égal, le meilleur Y d'abord
    order = finite[np.lexsort((-y[finite], xs))]
    best_y = -np.inf
    for i in order:
        if y[i] > best_y:
            mask[i] = True
            best_y = y[i]
    return mask
