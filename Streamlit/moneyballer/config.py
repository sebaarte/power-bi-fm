"""Chemins et constantes partagés par toute l'application."""

from pathlib import Path


def export_dir(root: Path) -> Path:
    """FMDataDisplay écrit dans le dépôt principal, même depuis un worktree lié."""
    marker = root / ".git"
    if marker.is_file():
        # Le fichier .git d'un worktree cible <dépôt>/.git/worktrees/<nom>.
        kind, _, pointer = marker.read_text(encoding="utf-8").strip().partition(": ")
        git_dir = root / pointer
        if (
            kind == "gitdir"
            and git_dir.parent.name == "worktrees"
            and git_dir.parent.parent.name == ".git"
        ):
            root = git_dir.parents[2]
    return root / "output_files"


APP_DIR = Path(__file__).resolve().parent.parent
EXPORT_DIR = export_dir(APP_DIR.parent)
FACES_DIR = (
    Path.home() / "Documents" / "Sports Interactive" / "Football Manager 27"
    / "graphics" / "faces"
)
ADJ_SETTINGS_FILE = APP_DIR / "adj_settings.json"
CUSTOM_COLS_FILE = APP_DIR / "custom_cols.json"
SHORTLIST_FILE = APP_DIR / "shortlist.json"
SEARCHES_FILE = APP_DIR / "saved_searches.json"
APP_SETTINGS_FILE = APP_DIR / "app_settings.json"

# Colonnes requises par la vue Data
STATS_COLS = [
    "Clr/90",
    "Int/90",
    "Shts Blckd/90",
    "Pres C/90",
    "Tck/90",
    "K Tck/90",
    "Hdrs W/90",
]
SCORE_COL = "Defensive Actions/90"

# Versions numériques de « Transfer Value » et « Wage » (milieu de la fourchette FM)
VALUE_COL = "Valeur (M€)"
WAGE_COL = "Salaire (K€/mois)"
COST_COLS = frozenset({VALUE_COL, WAGE_COL, "Age"})

# Colonnes numériques techniques, jamais proposées comme statistiques
INTERNAL_COLS = frozenset({"UID", "_pos_combos"})

# Blocs du Tuner : leur période de mesure est indépendante des minutes de carrière.
TUNER_PREFIXES = ("ME_", "FM_")
LAB_IDENTITY = ("Name", "UID", "Club", "Position", "season")

# Stats où une valeur basse est meilleure : inversées par défaut dans les
# formules, radars et percentiles
LOWER_IS_BETTER = frozenset(
    {
        "Tackles Failed",
        "Tackles Failed/90",
        "Poss Lost/90",
        "Conc",
        "Conc/90",
        "Con/90",
        "Headers Lost %",
        "Hdrs L/90",
        "Gl Mst",
        "Mins/Gl",
        "Minutes/Non pen goal",
        "Yel",
        "Red",
        "Fls",
        "Off",
        VALUE_COL,
        WAGE_COL,
    }
)

# Fiabilité des stats selon les minutes : faible < 900 ≤ moyenne < 1800 ≤ bonne
RELIABILITY_MINS = (900, 1800)
# Lissage bayésien : poids (en minutes) de la moyenne de la population
SMOOTHING_K = 600

# Tranches d'âge (âge max inclus, libellé)
AGE_BRACKETS = [
    (19, "U19"),
    (21, "U21"),
    (23, "U23"),
    (26, "24-26"),
    (29, "27-29"),
    (99, "30+"),
]

# Graphique pizza : catégorie → stats (joueurs de champ / gardiens)
PIZZA_CATEGORIES = {
    "Finition": [
        "Non pen goals/90",
        "NP-xG/90",
        "Shot/90",
        "Shot on target ratio",
        "Non pen xG/Shot",
    ],
    "Création": [
        "xA/90",
        "K Ps/90",
        "Clear Cut Chances/90",
        "OP-KP/90",
        "Drb/90",
        "Open Play Crosses Completed/90",
    ],
    "Passe": [
        "Ps C/90",
        "Pass Completion %",
        "Pr passes/90",
        "Progressive Pass Rate",
    ],
    "Défense": [
        "Tck/90",
        "Tackle Completion %",
        "Int/90",
        "Pres C/90",
        "Clr/90",
        "Blk/90",
        "Poss Won/90",
    ],
    "Aérien & physique": ["Hdrs W/90", "Hdr %", "Dist/90", "Sprints/90"],
}
GK_PIZZA_CATEGORIES = {
    "Arrêts": ["Saves/90", "Sv %", "xSave % Overperformance", "Save Quality"],
    "Buts encaissés": ["Conc/90", "Clean Sheet Ratio"],
    "Relance": ["Pass Completion %"],
}
CATEGORY_COLORS = ["#ff4d4d", "#a259ff", "#00bfff", "#00e676", "#f0a500"]

SHORTLIST_STATUSES = ["👀 À suivre", "🎯 Cible", "❌ Rejeté"]

MAX_PLAYERS = 5
PLAYER_COLORS = ["#ff4d4d", "#a259ff", "#00e676", "#ff9800", "#00e5ff"]
MEAN_COLOR = "#FFFFFF"
P95_COLOR = "#f0a500"
BEST_COLOR = "#00bfff"
