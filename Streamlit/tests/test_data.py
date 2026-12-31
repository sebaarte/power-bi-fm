from io import BytesIO

import numpy as np
import pandas as pd
import pytest

from moneyballer.analysis import stat_columns
from moneyballer.data.adjustments import apply_adjustments
from moneyballer.data.faces import portrait_path
from moneyballer.data.loader import (
    _clean,
    _ensure_uid,
    build_dataset,
    load_from_upload,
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


def _csv(text):
    return load_from_upload(BytesIO(text.encode("utf-8-sig")))


@pytest.mark.parametrize("season", ["26-27", "2026"])
@pytest.mark.parametrize("extra,values", [("", ""), (";ME_Matches;FM_X", ";7;1.5")])
def test_f9_season_is_metadata_before_and_after_merge(season, extra, values):
    header = "UniqueId;season;Playerteam#1;Minutes"
    first = _csv(f"{header}{extra}\n1;{season};A;90{values}")
    second = _csv(f"{header}\n1;25-26;A;45")
    assert first.at[0, "season"] == season
    merged = build_dataset([first, second])
    assert merged.at[0, "season"] == season and merged.at[0, "Mins"] == 90
    assert "season" not in stat_columns(merged)


def test_f9_variable_match_block_leaves_native_fields_intact_without_last_column():
    df = _csv(
        "UniqueId;season;Playerteam#1;Minutes;Goals;Assists;Shots;Pas A;Matches;"
        "CapturedMatches;EventMatches;ControlMatches;NativeMatches;TrackedMinutes;NativeXG\n"
        "4000000001;26-27;A;1600;9;4;17;261;20;7;6;5;4;238.75;"
    )
    assert df.loc[0, ["Mins", "Gls", "Ast", "Shots", "Pas A", "Matches"]].tolist() == [
        1600, 9, 4, 17, 261, 20
    ]
    assert df.loc[0, ["ME_Matches", "ME_NativeMatches", "ME_TrackedMinutes"]].tolist() == [
        7, 4, 238.75
    ]
    assert np.isnan(df.at[0, "ME_NativeXG"])
    assert not {"ME_Goals", "ME_Minutes", "ME_EventResolvedPasses"} & set(df)


@pytest.mark.parametrize("columns", [
    "CapturedMatches;EventMatches;Minutes;Goals",
    "CapturedMatches;Shots;NativeMatches;ControlMatches;TrackedMinutes",
    "Matches;Minutes;EventMatches;ControlMatches;NativeMatches;TrackedMinutes",
])
def test_f9_does_not_relabel_native_columns_on_partial_signature(columns):
    values = ";".join("1" for _ in columns.split(";"))
    df = _csv(f"UniqueId;season;{columns}\n1;26-27;{values}")
    assert not any(c.startswith("ME_") for c in df)


def test_f9_selects_latest_season_before_deduplicating_without_backfill_or_sum():
    header = "UniqueId;season;Playerteam#1;Minutes;Goals;ME_Matches;ME_NativeXG\n"
    old = _csv(header + "1;2025/26;A;900;7;15;3\n2;25-26;B;500;4;6;1")
    current = _csv(header + "1;26-27;A;180;1;2;\n3;26-27;C;120;0;;")
    previous = _csv(header + "1;26-27;A;90;0;1;0.6")
    merged = build_dataset([old, current, previous]).set_index("UID")
    assert merged.index.tolist() == [1, 3]
    assert merged.loc[1, ["Mins", "Gls", "ME_Matches"]].tolist() == [180, 1, 2]
    assert merged["ME_NativeXG"].isna().all() and np.isnan(merged.at[3, "ME_Matches"])
    with pytest.raises(ValueError, match="Saison absente"):
        build_dataset([current, _csv("UniqueId;ME_Matches\n1;6")])


def test_lab_complement_joins_only_career_uids_without_changing_career_stats():
    career = _csv("UniqueId;Playerteam#1;Minutes;Goals\n9007199254740993;A;900;3\n2;B;90;1")
    lab = _csv("UniqueId;ME_Minutes;ME_NativeXG;ME_Shots\n3;12;1;1\n9007199254740993;24.35;;0")
    result = build_dataset([career, lab]).set_index("UID")
    assert result.index.tolist() == [2**53 + 1, 2]
    assert result["Mins"].tolist() == [900, 90]
    assert result["Gls"].tolist() == [3, 1]
    assert result.at[2**53 + 1, "ME_Minutes"] == pytest.approx(24.35)
    assert result.at[2**53 + 1, "ME_Shots"] == 0
    assert np.isnan(result.at[2, "ME_Shots"])
    assert result["ME_NativeXG"].isna().all()


def test_tuner_blocks_are_snapshots_not_rates_or_per_cell_fallbacks():
    cols = "UniqueId;Minutes;Goals;ME_Matches;ME_NativeMatches;ME_X;FM_Rate;FM_Total\n"
    first = _csv(cols + "1;300;1;10;7;;0.3;\n")
    other = _csv(cols + "1;600;2;20;12;5;0.5;4\n2;60;1;1;0;0;;3\n")
    result = merge_exports([first, other]).set_index("UID")
    assert result.loc[1, ["Mins", "Gls"]].tolist() == [900, 3]
    assert result.loc[1, ["ME_Matches", "ME_NativeMatches", "FM_Rate"]].tolist() == [10, 7, 0.3]
    assert result.loc[1, ["ME_X", "FM_Total"]].isna().all()
    assert result.at[2, "ME_NativeMatches"] == 0
    assert np.isnan(result.at[2, "FM_Rate"])


def test_named_simulation_is_not_a_career_export():
    sim = _csv("UniqueId;Playerteam#1;Club;Position;ME_Matches\n1;Éric;A;GK;40")
    result = build_dataset([sim])
    assert result.columns.tolist() == ["UID", "Name", "Club", "Position", "ME_Matches"]
    assert result.at[0, "Name"] == "Éric"
    with pytest.raises(ValueError, match="simulation"):
        build_dataset([_csv("UniqueId;Minutes\n1;90"), sim])


@pytest.mark.parametrize("rows", [";1", "abc;1", "1;1\n1;2"])
def test_lab_requires_one_unambiguous_uid_per_player(rows):
    with pytest.raises(ValueError, match="UniqueId"):
        _csv("UniqueId;ME_Matches\n" + rows)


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
