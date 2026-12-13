"""Parsing des postes FM (ex. 'D/WB (L)')."""

# Postes FM de l'attaque au gardien, disposés comme sur un terrain (None = case vide)
POS_GRID = [
    [None, ("ST", "C"), None],
    [("AM", "L"), ("AM", "C"), ("AM", "R")],
    [("M", "L"), ("M", "C"), ("M", "R")],
    [("WB", "L"), ("DM", None), ("WB", "R")],
    [("D", "L"), ("D", "C"), ("D", "R")],
    [None, ("GK", None), None],
]


def position_label(pos: str, side: str | None) -> str:
    """('D', 'C') → 'D(C)', ('DM', None) → 'DM'."""
    return pos if side is None else f"{pos}({side})"


POSITION_LABELS = [position_label(*cell) for row in POS_GRID for cell in row if cell]


def combo_labels(combos) -> set[str]:
    """Libellés des combinaisons (poste, côté) d'un joueur."""
    return {position_label(*c) for c in combos}


def parse_position(pos_str: str) -> frozenset:
    """
    Retourne un frozenset de tuples (position, côté_ou_None).

    Chaque groupe séparé par une virgule génère toutes les combinaisons
    poste × côté explicitement mentionnés.

    Exemples :
      'GK'              → {('GK', None)}
      'ST (C)'          → {('ST', 'C')}
      'DM'              → {('DM', None)}
      'D/WB (L)'        → {('D', 'L'), ('WB', 'L')}
      'M/AM (RL)'       → {('M','R'),('M','L'),('AM','R'),('AM','L')}
      'D (C), AM (RL)'  → {('D','C'),('AM','R'),('AM','L')}
    """
    if not isinstance(pos_str, str):
        return frozenset()
    combos: set = set()
    for group in pos_str.split(", "):
        group = group.strip()
        if not group:
            continue
        if "(" in group and group.endswith(")"):
            idx = group.index("(")
            pos_part = group[:idx].strip()
            sides = [ch for ch in group[idx + 1 : -1] if ch in ("R", "L", "C")]
            for pos in pos_part.split("/"):
                pos = pos.strip()
                if pos:
                    for side in sides:
                        combos.add((pos, side))
        else:
            for pos in group.split("/"):
                pos = pos.strip()
                if pos:
                    combos.add((pos, None))
    return frozenset(combos)
