import numpy as np
import pandas as pd
import pytest

from moneyballer.data.adjustments import apply_adjustments
from moneyballer.data.faces import portrait_path
from moneyballer.data.loader import (
    _clean,
    _ensure_uid,
    merge_exports,
    transfer_value_millions,
    wage_thousands_per_month,
)
from moneyballer.data.positions import parse_position


@pytest.mark.parametrize(
    "text, expected",
    [
        ("GK", {("GK", None)}),
        ("D/WB (L)", {("D", "L"), ("WB", "L")}),
        ("D (C), AM (RL)", {("D", "C"), ("AM", "R"), ("AM", "L")}),
        (None, set()),
    ],
)
def test_parse_position(text, expected):
    assert parse_position(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("€1.1K - €1.8K p/m", 1.45),
        ("€180 - €250 p/m", 0.215),
        ("€1.46M - €1.8M p/m", 1630.0),
        ("€12K p/w", 52.0),
        ("N/A", np.nan),
    ],
)
def test_wage_thousands_per_month(text, expected):
    assert wage_thousands_per_month(text) == pytest.approx(expected, nan_ok=True)


def test_transfer_value_is_range_midpoint_in_millions():
    assert transfer_value_millions(138304136181255731) == pytest.approx(159.779933)
    assert transfer_value_millions(5_000_000) == pytest.approx(5.0)
    assert np.isnan(transfer_value_millions(-1))


def test_uid_fallback_is_stable_per_player():
    df = pd.DataFrame({"Name": ["A", "B", "A"], "Nat": ["FR", "FR", "FR"]})
    uids = _ensure_uid(df)["UID"]
    assert uids.dtype == "int64"
    assert uids[0] == uids[2] != uids[1]


def test_portrait_uses_exported_id_and_fm_mapping(tmp_path):
    uid = _clean(pd.DataFrame({"Name": ["Alex"], "Unique ID": [42]})).at[0, "UID"]
    assert portrait_path(uid, tmp_path) is None
    (tmp_path / "42.png").touch()
    assert portrait_path(uid, tmp_path) == tmp_path / "42.png"
    (tmp_path / "face_42.png").touch()
    assert portrait_path(uid, tmp_path) == tmp_path / "face_42.png"
    (tmp_path / "config.xml").write_text(
        '<record from="custom" to="graphics/pictures/person/42/portrait"/>'
    )
    (tmp_path / "custom.png").touch()
    assert portrait_path(uid, tmp_path) == tmp_path / "custom.png"


def test_merge_exports_sums_totals_and_weights_rates_by_minutes():
    a = pd.DataFrame({"UID": [1], "Name": ["X"], "Mins": [900], "Gls": [3], "Av Rat": [7.0]})
    b = pd.DataFrame({"UID": [1], "Name": ["X"], "Mins": [300], "Gls": [1], "Av Rat": [6.0]})
    merged = merge_exports([a, b])
    assert len(merged) == 1
    row = merged.iloc[0]
    assert row["Mins"] == 1200 and row["Gls"] == 4
    assert row["Av Rat"] == pytest.approx((7.0 * 900 + 6.0 * 300) / 1200)


def test_adjustments_apply_league_and_possession_factors_as_floats():
    df = pd.DataFrame(
        {
            "Club": ["A", "B"],
            "Gls/90": [1, 1],  # offensive
            "Int/90": [2, 2],  # défensive
            "Pass Completion %": [0.8, 0.8],  # neutre
            "Dist/90": [10, 10],  # absolue
            "Sprints/90": [5, 5],  # absolue
        }
    )
    adj = pd.DataFrame({"Club": ["A", "B"], "Ligue": ["L1", "L2"], "Possession": [0.6, 0.5]})
    out = apply_adjustments(df, adj, {"L1": 0.9})
    a, b = out.iloc[0], out.iloc[1]
    assert a["Gls/90"] == pytest.approx(0.9 * 0.5 / 0.6)
    assert a["Int/90"] == pytest.approx(2 * 0.9 * 0.6 / 0.5)
    assert a["Pass Completion %"] == pytest.approx(0.72)
    assert a["Dist/90"] == 10 and a["Sprints/90"] == 5
    assert (b[["Gls/90", "Int/90", "Dist/90"]] == [1, 2, 10]).all()
    assert out["Gls/90"].dtype == float
