"""Lecture, fusion et préparation des exports CSV FM27."""

import os
import re
from collections.abc import Sequence

import numpy as np
import pandas as pd
import streamlit as st

from moneyballer.config import (
    EXPORT_DIR,
    LAB_IDENTITY,
    SCORE_COL,
    TUNER_PREFIXES,
    VALUE_COL,
    WAGE_COL,
)
from moneyballer.data.metrics import add_calculated_cols, defensive_actions_90
from moneyballer.data.positions import parse_position

# Export FM27 → noms utilisés par l'app
CSV_RENAME = {
    "HdrsW/90": "Hdrs W/90",
    "UniqueId": "UID",
    "Playerteam#1": "Name",
    "Nation of Birth": "Nat",
    "Minutes": "Mins",
    "Rating": "Av Rat",
    "Goals": "Gls",
    "Goals per 90 minutes": "Gls/90",
    "Assists": "Ast",
    "Goals Conceded": "Conc",
    "Fouls": "Fls",
    "Fouls Against": "FA",
    "Tck C": "Tck W",
    "Clearances": "Clear",
    "Key": "K Pas",
    "KP/90": "K Ps/90",
    "PsP": "Pr Passes",
    "MLG": "Gl Mst",
    "Shots From Outside The Box Per 90 minutes": "Shots Outside Box/90",
}
# Doublon d'ID + % arrondis à l'entier, recalculés dans add_calculated_cols
CSV_DROP = ["Unique ID", "Pas %", "Conv %", "Shot %", "OP-Cr %", "Tck R", "Cr C/A"]

NON_NUMERIC_COLS = frozenset(
    {
        "Dist/90",  # recalculé dans add_calculated_cols
        "season",
        "Name",
        "Position",
        "Club",
        "Division",
        "Nat",
        "2nd Nat",
        "Inf",
        "Height",
        "Weight",
        "Personality",
        "Media Handling",
        "Wage",
        "Transfer Value",
        "Asking Price",
        "Preferred Foot",
        "Home-Grown Status",
    }
)
# Colonnes numériques qui décrivent le joueur sans être des statistiques
NUMERIC_ATTRIBUTE_COLS = frozenset({"UID", "Age"})

# Totaux additionnés lors de la fusion de deux lignes de même UID ; les autres
# stats (/90, %, note) sont moyennées pondérées par les minutes, ce qui revient
# à les recalculer sur les totaux additionnés.
TOTAL_COLS = frozenset(
    {
        "Mins",
        "Starts",
        "Apps",
        "Yel",
        "Red",
        "PoM",
        "Pens",
        "Pens S",
        "Pens Faced",
        "Pens Saved",
        "Gls",
        "Ast",
        "Conc",
        "Fls",
        "FA",
        "xG",
        "xG-OP",
        "NP-xG",
        "xA",
        "xGP",
        "Clean Sheets",
        "Hdrs",
        "Hdrs A",
        "Tck W",
        "Tck A",
        "K Tck",
        "Shots",
        "ShT",
        "Shts Blckd",
        "Goals From Outside The Box",
        "Svt",
        "Svh",
        "Svp",
        "Pr Passes",
        "Pres C",
        "Pres A",
        "Ps C",
        "Pas A",
        "K Pas",
        "OP-KP",
        "OP-Crs C",
        "OP-Crs A",
        "Cr C",
        "Cr A",
        "Off",
        "Gl Mst",
        "Itc",
        "Clear",
        "CCC",
        "Blk",
        "Drb",
        "Distance",
    }
)
# Ratios FM recalculés sur les totaux fusionnés : col → (numérateur, dénominateur, échelle)
RATIO_COLS = {
    "Mins/Gl": ("Mins", "Gls", 1),
    "xG/shot": ("xG", "Shots", 1),
    "Pen/R": ("Pens S", "Pens", 100),
    "Pens Saved Ratio": ("Pens Saved", "Pens Faced", 100),
}

_READ_OPTS = {
    "sep": ";",
    "decimal": ".",
    "low_memory": False,
    "dtype": {c: "string" for c in ("UniqueId", "Unique ID", "UID", "season")},
}
LEGACY_MATCH_START = (
    "Matches", "Minutes", "EventMatches", "EventMinutes", "ControlMatches", "ControlMinutes"
)


def _f9_match_columns(columns: pd.Index) -> dict[str, str]:
    """Isole le bloc F9 avant que Minutes, Goals… ne soient renommés comme stats natives."""
    if "CapturedMatches" in columns:
        # La vue FM détermine quels doublons ont été omis, y compris en fin de bloc.
        block = columns[columns.get_loc("CapturedMatches") :]
        if (
            len(block) < 2
            or block[1] not in {"Minutes", "EventMatches"}
            or not {"ControlMatches", "NativeMatches", "TrackedMinutes"}.issubset(block)
        ):
            return {}
        names = ["Matches", *block[1:]]
    else:
        # Ancien export non préfixé, à taille fixe et collisions suffixées.
        if len(columns) < 331 or columns[-1] != "EventResolvedPasses":
            return {}
        block = columns[-331:]
        names = [c.removesuffix(" (match)") for c in block]
        if tuple(names[: len(LEGACY_MATCH_START)]) != LEGACY_MATCH_START:
            return {}
    renamed = [f"ME_{c}" for c in names]
    if len(set(names)) != len(names) or set(renamed).intersection(columns):
        raise ValueError("Bloc de match F9 ambigu : vérifie les noms de colonnes.")
    return dict(zip(block, renamed))


def is_lab_only(df: pd.DataFrame) -> bool:
    """Complément brut, simulation ou F9 restreint, sans statistiques de carrière."""
    return any(c.startswith("ME_") for c in df) and all(
        c in LAB_IDENTITY or c.startswith(TUNER_PREFIXES) for c in df
    )


def recent_exports() -> list[str]:
    """Chemins des CSV du dossier d'export, du plus récent au plus ancien."""
    if not EXPORT_DIR.is_dir():
        return []
    files = [p for p in EXPORT_DIR.iterdir() if p.suffix.lower() == ".csv" and p.is_file()]
    return [str(p) for p in sorted(files, key=lambda p: p.stat().st_mtime_ns, reverse=True)]


def _fmt_money(x: int) -> str:
    if x >= 1_000_000:
        return f"{round(x / 1_000_000, 2):g}M"
    if x >= 1_000:
        return f"{round(x / 1_000, 1):g}K"
    return str(x)


def _decode_transfer_value(v) -> tuple[float, float] | None:
    """(min, max) en € ; exporté en min × 10^9 + max, -1 si inconnu."""
    v = pd.to_numeric(v, errors="coerce")
    if pd.isna(v) or v < 0:
        return None
    lo, hi = divmod(int(v), 10**9)
    return (hi, hi) if lo in (0, hi) else (lo, hi)


def _fmt_transfer_value(v) -> str:
    bounds = _decode_transfer_value(v)
    if bounds is None:
        return "—"
    lo, hi = bounds
    return _fmt_money(hi) if lo == hi else f"{_fmt_money(lo)}-{_fmt_money(hi)}"


def transfer_value_millions(v) -> float:
    """Milieu de la fourchette de valeur, en M€ (NaN si inconnue)."""
    bounds = _decode_transfer_value(v)
    return np.nan if bounds is None else (bounds[0] + bounds[1]) / 2 / 1e6


_MONEY_RE = re.compile(r"([\d.,]+)\s*([KkMm]?)")
_PERIOD_TO_MONTH = {"p/w": 52 / 12, "p/m": 1.0, "p/a": 1 / 12, "p/y": 1 / 12}


def wage_thousands_per_month(text) -> float:
    """'€1.1K - €1.8K p/m' → 1.45 (milieu de la fourchette, en K€ par mois)."""
    if not isinstance(text, str):
        return np.nan
    amounts = [
        float(num.replace(",", "")) * {"k": 1e3, "m": 1e6}.get(unit.lower(), 1.0)
        for num, unit in _MONEY_RE.findall(text)
    ]
    if not amounts:
        return np.nan
    period = next((p for p in _PERIOD_TO_MONTH if p in text), "p/m")
    return sum(amounts) / len(amounts) * _PERIOD_TO_MONTH[period] / 1e3


def _ensure_uid(df: pd.DataFrame) -> pd.DataFrame:
    """Identifiant joueur entier ; à défaut d'UID exporté, hash nom + nationalité."""
    if "UID" not in df.columns:
        keys = df[[c for c in ("Name", "Nat") if c in df.columns]].astype(str)
        df["UID"] = pd.util.hash_pandas_object(keys, index=False).astype("int64")
    df["UID"] = df["UID"].astype("int64")
    return df


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Renomme et convertit le CSV brut."""
    df = df.rename(columns=_f9_match_columns(df.columns))
    df.rename(columns=CSV_RENAME, inplace=True)
    if "UID" not in df.columns:
        df.rename(columns={"Unique ID": "UID"}, inplace=True)
    df.drop(columns=[c for c in CSV_DROP if c in df.columns], inplace=True)
    if any(c.startswith(TUNER_PREFIXES) for c in df):
        if "UID" not in df or not df["UID"].astype(str).str.fullmatch(r"-?\d+").all():
            raise ValueError("Chaque ligne du Tuner doit avoir un UniqueId entier.")
        df["UID"] = df["UID"].astype("int64")
        keys = ["UID", "season"] if "season" in df else ["UID"]
        if is_lab_only(df) and df.duplicated(keys).any():
            raise ValueError("Stats Lab attend une seule ligne par UniqueId.")

    for km_col in ("Distance", "Dist/90"):
        if km_col in df.columns:
            df[km_col] = (
                df[km_col].astype(str).str.replace("km", "", regex=False).str.strip()
            )

    for col in df.columns:
        if col.startswith(TUNER_PREFIXES):
            if pd.api.types.is_numeric_dtype(df[col]):
                continue
            try:
                df[col] = pd.to_numeric(df[col])
            except ValueError as exc:
                raise ValueError(f"{col} : valeur numérique attendue ({exc}).") from exc
        elif col not in NON_NUMERIC_COLS:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    # Apps exporté en champ de bits : titularisations << 16 | entrées en jeu
    if "Apps" in df.columns:
        df["Apps"] = df["Apps"] // 65536 + df["Apps"] % 65536
    if "OP-KP/90" in df.columns and "OP-KP" not in df.columns:
        df["OP-KP"] = df["OP-KP/90"] * df.get("Mins", 0) / 90
    if "xSv %" in df.columns:
        df["xSv %"] = df["xSv %"] / 100
    return _ensure_uid(df)


def _enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute postes, valeur/salaire numériques, score défensif et colonnes calculées."""
    df = df.copy()
    if "Transfer Value" in df.columns:
        df[VALUE_COL] = df["Transfer Value"].apply(transfer_value_millions)
        df["Transfer Value"] = df["Transfer Value"].apply(_fmt_transfer_value)
    if "Wage" in df.columns:
        df[WAGE_COL] = df["Wage"].apply(wage_thousands_per_month)
    if "Position" in df.columns:
        df["_pos_combos"] = df["Position"].apply(parse_position)

    df[SCORE_COL] = defensive_actions_90(df)
    return add_calculated_cols(df)


def _merge_career(frames: Sequence[pd.DataFrame]) -> pd.DataFrame:
    """Concatène des exports nettoyés et fusionne les lignes de même UID.

    Totaux additionnés, autres stats moyennées pondérées par les minutes,
    ratios FM recalculés, attributs (club, âge, valeur…) repris du premier
    export qui les renseigne.
    """
    df = pd.concat(frames, ignore_index=True, sort=False)
    stats = [
        c
        for c in df.select_dtypes("number").columns
        if c not in NON_NUMERIC_COLS and c not in NUMERIC_ATTRIBUTE_COLS
    ]
    if "UID" in df.columns and df["UID"].duplicated().any():
        dup = df["UID"].duplicated(keep=False)
        rows = df[dup]
        uid = rows["UID"]
        groups = rows.groupby(uid, sort=False)
        merged = groups.first()

        totals = [c for c in stats if c in TOTAL_COLS]
        if totals:
            merged[totals] = groups[totals].sum()

        rates = [c for c in stats if c not in TOTAL_COLS]
        if rates:
            mins = (
                rows["Mins"].fillna(0)
                if "Mins" in rows.columns
                else pd.Series(1.0, index=rows.index)
            )
            # Une valeur absente d'un export ne pèse pas dans la moyenne
            vals = rows[rates]
            weights = vals.notna().mul(mins, axis=0).groupby(uid, sort=False).sum()
            weighted = vals.mul(mins, axis=0).groupby(uid, sort=False).sum()
            merged[rates] = (weighted / weights.replace(0, np.nan)).fillna(
                groups[rates].mean()
            )

        for col, (num, den, scale) in RATIO_COLS.items():
            if {col, num, den} <= set(merged.columns):
                merged[col] = (
                    merged[num] * scale / merged[den].replace(0, np.nan)
                ).fillna(0)

        merged = merged.drop(columns="UID", errors="ignore").reset_index()
        df = pd.concat([df[~dup], merged[df.columns]], ignore_index=True)

    # Colonnes absentes de l'un des exports
    df[stats] = df[stats].fillna(0)
    return df


def _season_year(label: str) -> int:
    match = re.fullmatch(r"(\d{4}|\d{2})(?:\s*[-/]\s*(\d{4}|\d{2}))?", label)
    if match is None:
        raise ValueError(f"Saison F9 non reconnue : {label}. Importe une seule saison.")
    start, end = match.groups()
    year = int(start) + (2000 if len(start) == 2 else 0)
    if end and not str(year + 1).endswith(end):
        raise ValueError(f"Saison F9 incohérente : {label}. Vérifie les années de l’export.")
    return year


def _latest_f9(frames: Sequence[pd.DataFrame]) -> pd.DataFrame:
    """Un F9 est un instantané, jamais un lot de minutes à additionner."""
    if any("season" not in frame for frame in frames):
        raise ValueError(
            "Saison absente : importe le F9 enrichi seul ou utilise des CSV de même saison."
        )
    seasons = [frame["season"].astype("string").str.strip() for frame in frames]
    labels = set(pd.concat(seasons).dropna().unique()) - {""}
    if len(frames) == 1 and len(labels) == 1 and seasons[0].isin(labels).all():
        return frames[0].drop_duplicates("UID", ignore_index=True)
    if not labels:
        if len(frames) > 1:
            raise ValueError("Saisons F9 inconnues : importe un seul CSV.")
        return frames[0].copy()
    if len(labels) > 1:
        years = {label: _season_year(label) for label in labels}
        latest = max(years.values())
        labels = {label for label, year in years.items() if year == latest}
    current = []
    for frame, season in zip(frames, seasons):
        mask = season.isin(labels)
        if mask.any():
            current.append(frame.loc[mask])
    # Le premier relevé de cette saison fait foi, même s'il a des trous.
    return pd.concat(current, ignore_index=True).drop_duplicates("UID", ignore_index=True)


def merge_exports(frames: Sequence[pd.DataFrame]) -> pd.DataFrame:
    """Sépare les instantanés F9 des exports historiques sans saison."""
    if any("season" in frame for frame in frames):
        return _latest_f9(frames)

    career = []
    blocks = {prefix: [] for prefix in TUNER_PREFIXES}
    for frame in frames:
        cols = [c for c in frame if c.startswith(TUNER_PREFIXES)]
        if not cols:
            career.append(frame)
            continue
        if len(frames) == 1 and not frame["UID"].duplicated().any():
            return frame.copy()
        if is_lab_only(frame):
            if set(frame) - {"UID", *cols}:
                raise ValueError("Importe la simulation ou le F9 restreint sans la carrière.")
        else:
            career.append(frame.drop(columns=cols))
        for prefix, parts in blocks.items():
            fields = [c for c in cols if c.startswith(prefix)]
            if fields:
                parts.append(frame[["UID", *fields]])

    if not career:
        raise ValueError("Importe un seul complément Stats Lab ou ajoute un export de carrière.")
    df = _merge_career(career)
    for parts in blocks.values():
        if not parts:
            continue
        # Un bloc est un instantané : ne pas compléter ses trous depuis une autre période.
        snapshot = pd.concat(parts, ignore_index=True)
        snapshot = snapshot.dropna(how="all", subset=snapshot.columns[1:])
        snapshot = snapshot.drop_duplicates("UID")
        df = df.merge(snapshot, how="left", on="UID", validate="one_to_one")
    return df


def build_dataset(frames: Sequence[pd.DataFrame]) -> pd.DataFrame:
    """Fusionne un ou plusieurs exports nettoyés puis les enrichit."""
    merged = merge_exports(frames)
    return merged if is_lab_only(merged) else _enrich(merged)


def _read_csv(src) -> pd.DataFrame:
    try:
        return pd.read_csv(src, encoding="utf-8-sig", **_READ_OPTS)
    except UnicodeDecodeError:
        if hasattr(src, "seek"):
            src.seek(0)
        return pd.read_csv(src, encoding="latin-1", **_READ_OPTS)


def load_from_path(path: str) -> pd.DataFrame:
    """Export nettoyé, à passer à build_dataset."""
    return _load_version(path, os.stat(path).st_mtime_ns)


@st.cache_data
def _load_version(path: str, mtime_ns: int) -> pd.DataFrame:
    return _clean(_read_csv(path))


def load_from_upload(f) -> pd.DataFrame:
    """Export importé nettoyé, à passer à build_dataset."""
    return _clean(_read_csv(f))
