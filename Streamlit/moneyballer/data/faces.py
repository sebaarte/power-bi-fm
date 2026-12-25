"""Portraits locaux du pack de visages FM27."""

from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

from moneyballer.config import FACES_DIR


@lru_cache(maxsize=1)
def _overrides(config: Path, mtime_ns: int) -> dict[str, str]:
    """Ne garder en mémoire que les exceptions au nom standard face_<UID>."""
    overrides = {}
    for _, record in ElementTree.iterparse(config):
        target = record.get("to", "")
        if target.startswith("graphics/pictures/person/") and target.endswith("/portrait"):
            uid = target.split("/")[-2]
            stem = record.get("from", "")
            if stem and stem != f"face_{uid}" and Path(stem).name == stem:
                overrides[uid] = stem
        record.clear()
    return overrides


def portrait_path(uid: int, directory: Path = FACES_DIR) -> Path | None:
    if uid <= 0:
        return None
    key = str(int(uid))
    config = directory / "config.xml"
    default = f"face_{key}"
    names = [default, key]
    if config.is_file():
        stem = _overrides(config, config.stat().st_mtime_ns).get(key)
        if stem:
            names = [stem, stem.removeprefix("face_"), *names]
    for name in names:
        path = directory / f"{name}.png"
        if path.is_file():
            return path
    return None
