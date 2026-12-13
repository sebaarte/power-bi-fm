"""Persistance JSON des réglages utilisateur.

Les écritures sont atomiques (fichier temporaire puis remplacement) et lèvent
StorageError en cas d'échec, pour que l'interface puisse le signaler.
"""

import json
import os
from pathlib import Path

import pandas as pd

from moneyballer.config import (
    ADJ_SETTINGS_FILE,
    APP_SETTINGS_FILE,
    CUSTOM_COLS_FILE,
    SEARCHES_FILE,
    SHORTLIST_FILE,
)


class StorageError(Exception):
    """Échec d'écriture d'un fichier de réglages."""


def _read_json(path: Path):
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError) as e:
        tmp.unlink(missing_ok=True)
        raise StorageError(f"Impossible d'enregistrer {path.name} : {e}") from e


def load_adj_settings() -> tuple[dict, dict]:
    """Retourne (club_settings, ligue_mod).

    club_settings : {club: {Club, Ligue, Possession}}
    ligue_mod     : {ligue: modificateur}
    """
    data = _read_json(ADJ_SETTINGS_FILE)
    if data is None:
        return {}, {}
    try:
        # Ancien format : liste plate Club/Possession/Modificateur
        if isinstance(data, list):
            return {r["Club"]: r for r in data if "Club" in r}, {}
        club_settings = {
            r["Club"]: r for r in data.get("possessions", []) if "Club" in r
        }
        ligue_mod = {
            r["Ligue"]: float(r["Modificateur"])
            for r in data.get("modificateurs", [])
            if "Ligue" in r
        }
        return club_settings, ligue_mod
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}, {}


def save_adj_settings(adj_df: pd.DataFrame, ligue_mod: dict) -> None:
    """Sauvegarde la possession par club et le modificateur par ligue."""
    _write_json(
        ADJ_SETTINGS_FILE,
        {
            "possessions": adj_df[["Club", "Ligue", "Possession"]].to_dict(
                orient="records"
            ),
            "modificateurs": [
                {"Ligue": lg, "Modificateur": mod} for lg, mod in ligue_mod.items()
            ],
        },
    )


def load_custom_cols() -> list[dict]:
    """Formules personnalisées : [{name, components: [{col, weight, invert}], positions}]."""
    data = _read_json(CUSTOM_COLS_FILE)
    return data if isinstance(data, list) else []


def save_custom_cols(cols: list[dict]) -> None:
    _write_json(CUSTOM_COLS_FILE, cols)


def load_shortlist() -> dict:
    """{uid (str): {uid, name, club, status, tags, notes, added}}."""
    data = _read_json(SHORTLIST_FILE)
    return data if isinstance(data, dict) else {}


def save_shortlist(shortlist: dict) -> None:
    _write_json(SHORTLIST_FILE, shortlist)


def load_searches() -> dict:
    """{nom: état sérialisé des widgets}."""
    data = _read_json(SEARCHES_FILE)
    return data if isinstance(data, dict) else {}


def save_searches(searches: dict) -> None:
    _write_json(SEARCHES_FILE, searches)


def load_app_settings() -> dict:
    data = _read_json(APP_SETTINGS_FILE)
    return data if isinstance(data, dict) else {}


def save_app_settings(settings: dict) -> None:
    _write_json(APP_SETTINGS_FILE, settings)
