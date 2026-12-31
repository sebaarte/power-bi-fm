import os
from io import BytesIO

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from moneyballer.analysis import (
    build_radar_players,
    compute_refs,
    pareto_mask,
    pct_rank,
    smooth_rates,
)
from moneyballer.config import APP_DIR, export_dir
from moneyballer.data import loader
from moneyballer.data.metrics import (
    apply_formulas,
    defensive_actions_90,
    reference_population,
)
from moneyballer.data.positions import parse_position
from moneyballer.scouting import (
    club_starters,
    evolution_table,
    similar_players,
    strengths_weaknesses,
)
from moneyballer.ui import sidebar, state
from moneyballer.ui.state import _decode, _encode
from moneyballer.ui.views import scatter, stats_lab, table


def test_back_restores_each_visit_without_undoing_comparisons(monkeypatch):
    session = {state.NAV_KEY: state.VIEW_DATA, "chart_type": state.CHART_SCATTER}
    monkeypatch.setattr(state.st, "session_state", session)
    assert state.track_navigation() is None
    zoom = [[1.5, 3], [8, 12]]
    session["_scatter_zoom"] = zoom
    assert state.track_navigation() is None
    session["chart_type"] = state.CHART_TABLE
    assert state.track_navigation() == state.CHART_SCATTER
    session.update(tbl_name_search="Alex", tbl_flo_Age=22, tbl_filters_open=True)
    state.open_analysis(42)
    assert state.track_navigation() == state.CHART_TABLE
    state.add_to_selection([42])

    session.update(tbl_name_search="", tbl_flo_Age=18, tbl_filters_open=False)
    state.go_back()
    assert state.track_navigation() == state.CHART_SCATTER
    assert session[state.NAV_KEY] == state.VIEW_DATA
    assert session["chart_type"] == state.CHART_TABLE
    assert session["tbl_name_search"] == "Alex"
    assert session["tbl_flo_Age"] == 22 and session["tbl_filters_open"]
    assert state.selection() == [42]

    session["_scatter_zoom"] = None
    state.go_back()
    assert state.track_navigation() is None
    assert session["chart_type"] == state.CHART_SCATTER
    assert session["_scatter_zoom"] == zoom
    assert session["tbl_name_search"] == "Alex"


def test_repeated_shortlist_add_preserves_notes_and_status(monkeypatch):
    saved = []
    shortlist = {}
    monkeypatch.setattr(state.st, "session_state", {})
    monkeypatch.setattr(state, "shortlist", lambda: shortlist)
    monkeypatch.setattr(state, "save_shortlist", saved.append)
    uid = 2**53 + 1
    info = {"name": "Alex", "club": "A"}
    state.add_to_shortlist(uid, info)
    state.shortlist()[str(uid)].update(status="Priorité", notes="À revoir")
    state.add_to_shortlist(uid, info)
    assert len(saved) == 1
    assert state.shortlist()[str(uid)]["notes"] == "À revoir"
    assert state.shortlist()[str(uid)]["status"] == "Priorité"


@pytest.mark.parametrize("pct_mode", [False, True])
def test_upper_right_focus_uses_visible_medians_and_keeps_extremes(pct_mode):
    pop = pd.DataFrame({
        "UID": [1, 2, 3, 4],
        "x": [10, 20, 30, 999],
        "y": [0, 0, 0, np.nan],
    })
    fig = scatter.draw_scatter(pop, "x", "y", [], pct_mode=pct_mode, focus_top_right=True)
    points = fig.data[0]
    assert len(points.x) == 3
    for axis, values in [(fig.layout.xaxis, points.x), (fig.layout.yaxis, points.y)]:
        lo, hi = axis.range
        assert lo < np.median(values) <= max(values) < hi
        if min(values) != max(values):
            assert min(values) < lo


def test_scatter_filters_hide_players_without_reranking_or_reintroducing_them():
    pop = pd.DataFrame({
        "UID": [100, 200, 300, 400],
        "x": [1, 2, 3, 4],
        "y": [10, 20, 10, 30],
    })
    fig = scatter.draw_scatter(
        pop.iloc[[2]], "x", "y", [{"id": 100, "name": "Masqué"}],
        pct_mode=True, percentile_ref=pop, pareto=True,
    )
    assert len(fig.data) == 2
    for trace in fig.data:
        assert list(trace.x) == [62.5]
        assert list(trace.y) == [25.0]
        assert trace.customdata[0][scatter.UID_IDX] == "300"


def test_table_opens_displayed_uid_without_changing_comparison(monkeypatch):
    session = {
        state.SELECTED_KEY: [15],
        "grid": {"selection": {"cells": [(1, table.ACTION_COL)], "rows": []}},
        "_tbl_prev_rows": [0],
    }
    monkeypatch.setattr(state.st, "session_state", session)
    table._on_select("grid", [15, 3, 7])
    assert session[state.NAV_KEY] == state.VIEW_ANALYSE
    assert session[state.ANALYSIS_KEY] == 3
    assert state.selection() == [15]


def test_scatter_click_opens_profile_but_area_selects_for_comparison(monkeypatch):
    uid = 2**53 + 1
    pop = pd.DataFrame({"UID": [uid], "Name": ["Alex"], "x": [1], "y": [2]})
    fig = scatter.draw_scatter(pop, "x", "y", [{"id": uid, "name": "Alex"}])
    points = [{"customdata": trace.customdata[0].tolist()} for trace in fig.data]
    selection = {"points": points, "lasso": [{"x": [0, 1, 2]}]}
    session = {"plot": {"selection": selection}}
    monkeypatch.setattr(state.st, "session_state", session)
    scatter._on_select("plot")
    assert state.selection() == [uid]
    assert state.NAV_KEY not in session

    state.clear_selection()
    selection["lasso"] = []
    scatter._on_select("plot")
    assert session[state.NAV_KEY] == state.VIEW_ANALYSE
    assert session[state.ANALYSIS_KEY] == uid
    assert not state.selection()


def test_pct_rank_uses_mid_rank_and_supports_inversion():
    ref = pd.Series([1, 2, 3, 4])
    assert pct_rank(ref, 3) == pytest.approx(0.625)
    assert pct_rank(ref, 3, invert=True) == pytest.approx(0.375)
    assert pct_rank(pd.Series([0, 0, 0]), 0) == pytest.approx(0.5)
    out = pct_rank(ref, pd.Series([np.nan, 10], index=[5, 6]))
    assert np.isnan(out[5]) and out[6] == 1.0


def test_defensive_actions_90_is_zero_without_minutes():
    df = pd.DataFrame(
        {"Mins": [90, 0], "Clear": [1, 5], "Itc": [1, 5], "K Tck": [1, 0], "Hdrs": [10, 0]}
    )
    assert defensive_actions_90(df).tolist() == pytest.approx([1 + 1 + 10 + 8, 0.0])


def _players():
    return pd.DataFrame(
        {
            "Name": ["a", "b", "c", "d"],
            "Int/90": [1.0, 2.0, 3.0, 4.0],
            "Poss Lost/90": [4.0, 3.0, 2.0, 1.0],
            "_pos_combos": [parse_position(p) for p in ["D (C)", "D (C)", "ST (C)", "ST (C)"]],
        }
    )


def test_formula_weights_and_lower_is_better_inversion():
    pop = _players()
    formula = {
        "name": "Score",
        "components": [{"col": "Int/90", "weight": 3.0}, {"col": "Poss Lost/90", "weight": 1.0}],
    }
    scores = apply_formulas(pop, [formula])["Score"]
    # Poss Lost/90 inversé par défaut : d est meilleur partout
    assert scores.idxmax() == 3 and scores.idxmin() == 0
    assert scores.between(0, 100).all()
    expected_a = (
        (3 * pct_rank(pop["Int/90"], 1.0) + 1 * (1 - pct_rank(pop["Poss Lost/90"], 4.0)))
        / 4
        * 100
    )
    assert scores[0] == pytest.approx(expected_a)


def test_formula_compared_within_its_positions():
    pop = _players()
    formula = {"name": "DC", "components": [{"col": "Int/90"}], "positions": ["D(C)"]}
    assert len(reference_population(pop, formula, by_position=True)) == 2
    scores = apply_formulas(pop.copy(), [formula], by_position=True)["DC"]
    # b est le meilleur des deux défenseurs centraux
    assert scores[1] == pytest.approx(75.0)


def test_formula_named_like_a_stat_never_overwrites_it():
    pop = _players()
    before = pop["Int/90"].copy()
    apply_formulas(pop, [{"name": "Int/90", "components": [{"col": "Poss Lost/90"}]}])
    pd.testing.assert_series_equal(pop["Int/90"], before)


def test_compute_refs_inverts_lower_is_better_axes():
    pop = _players()
    refs, _ = compute_refs(
        pop, ["Poss Lost/90"], pct_mode=False, score_col="Int/90", inverted={"Poss Lost/90"}
    )
    # le meilleur (d) perd le moins de ballons : axe au maximum
    assert refs["Poss Lost/90"]["best"] == 1.0


def test_pareto_mask_minimizing_cost():
    cost = np.array([1, 2, 3, 4, 2])
    score = np.array([10, 30, 20, 40, 5])
    assert pareto_mask(cost, score, minimize_x=True).tolist() == [True, True, False, True, False]


def test_smoothing_pulls_low_minutes_towards_mean():
    df = pd.DataFrame({"Mins": [3000.0, 100.0], "Gls/90": [0.5, 2.0]})
    out = smooth_rates(df, 600)
    assert out.loc[0, "Gls/90"] == pytest.approx(0.5, abs=0.06)
    assert out.loc[1, "Gls/90"] < 1.0


def test_tuner_metrics_are_not_smoothed_by_career_minutes():
    df = pd.DataFrame({"Mins": [90, 900], "ME_X/90": [1, 5], "FM_Y %": [0, 80]})
    pd.testing.assert_frame_equal(smooth_rates(df, 600), df)


@pytest.mark.parametrize("pct_mode", [False, True])
def test_missing_lab_measure_is_not_drawn_as_zero_or_a_median(pct_mode):
    pop = pd.DataFrame({"Name": ["A", "B"], "ME_DistanceM": [np.nan, 4500]})
    players = [{"row": pop.iloc[0], "name": "A", "score": 4}]
    (radar,) = build_radar_players(players, pop, {}, ["ME_DistanceM"], pct_mode, "ME_DistanceM")
    assert np.isnan(radar["values"][0]) and np.isnan(radar["score"])
    assert radar["texts"] == ["—"]


def test_native_coverage_distinguishes_no_native_match_from_unknown_coverage():
    df = pd.DataFrame({
        "ME_NativeMatches": [7, 0, np.nan, 0, 2, 1],
        "ME_Matches": [10, 10, 10, 0, 1, np.nan],
    })
    coverage = stats_lab.native_coverage(df)
    assert coverage[:2].tolist() == [0.7, 0.0]
    assert coverage[2:].isna().all()


def test_standalone_lab_upload_needs_neither_names_nor_career_columns(monkeypatch):
    monkeypatch.setattr(sidebar, "recent_exports", lambda: [])
    app = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=10).run()
    csv = (
        "UniqueId;ME_Matches;ME_NativeMatches;ME_NativeXG;ME_EventShots\n"
        "9007199254740993;40;12;;0\n2;1;1;0.6;1"
    )
    app.file_uploader(key="csv_upload_0").upload("lab.csv", csv.encode("utf-8-sig")).run()
    assert not app.exception and not app.error
    app.text_input(key="lab_search").input("9007199254740993").run()
    view = app.dataframe[0].value
    assert view["UID"].tolist() == ["9007199254740993"]
    assert view["Couverture"].iat[0] == pytest.approx(0.3)
    assert np.isnan(view["NativeXG"].iat[0]) and view["EventShots"].iat[0] == 0
    assert not any(c.startswith("ME_") for c in app.multiselect(key="lab_metrics").options)


def test_minimal_f9_opens_lab_without_minutes_or_career_statistics(monkeypatch):
    monkeypatch.setattr(sidebar, "recent_exports", lambda: [])
    app = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=10).run()
    csv = (
        b"UniqueId;season;Playerteam#1;Position;Club;ME_Matches;ME_NativeMatches\n"
        b"4000000001;26-27;Alex;GK;Atlas;40;18"
    )
    app.file_uploader(key="csv_upload_0").upload("F9.csv", csv).run()
    assert not app.exception and not app.error and not app.tabs
    view = app.dataframe[0].value
    assert view["season"].tolist() == ["26-27"]
    assert view["Couverture"].iat[0] == pytest.approx(18 / 40)


def test_lab40_without_prefix_preserves_minutes_and_downloads_clear_headers(monkeypatch):
    monkeypatch.setattr(sidebar, "recent_exports", lambda: [])
    downloads = []
    monkeypatch.setattr(
        stats_lab.st, "download_button", lambda *a, **kw: downloads.append(kw["data"])
    )
    app = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=10).run()
    csv = (
        b"UniqueId;Playerteam#1;Position;Club;CapturedMatches;Minutes;EventMatches;"
        b"ControlMatches;NativeMatches;TrackedMinutes;NativeXG\n"
        b"4000000001;Alex;GK;Atlas;40;780;30;24;18;756.5;"
    )
    app.file_uploader(key="csv_upload_0").upload("lab40.csv", csv).run()
    assert not app.exception and not app.error and not app.tabs
    view = app.dataframe[0].value
    assert view["CapturedMatches"].iat[0] == 40 and view["Minutes"].iat[0] == 780
    assert view["Couverture"].iat[0] == pytest.approx(18 / 40)
    assert np.isnan(view["NativeXG"].iat[0])
    assert b"ME_" not in downloads[0] and b"CapturedMatches" in downloads[0]
    app.multiselect(key="lab_metrics").set_value([]).run()
    restored = loader.load_from_upload(BytesIO(downloads[-1]))
    assert loader.is_lab_only(restored) and restored.at[0, "ME_Minutes"] == 780


@pytest.mark.parametrize("linked", [False, True])
def test_latest_f9_is_shared_and_refreshed_unless_path_is_manual(tmp_path, monkeypatch, linked):
    main = tmp_path / "power bi fm"
    (main / ".git").mkdir(parents=True)
    exports = main / "output_files"
    exports.mkdir()
    root = main
    if linked:
        root = tmp_path / "worktree"
        root.mkdir()
        pointer = main / ".git" / "worktrees" / "branch"
        (root / ".git").write_text(f"gitdir: {pointer}\n", encoding="utf-8")
    monkeypatch.setattr(loader, "EXPORT_DIR", export_dir(root))

    def save(name, matches):
        path = exports / name
        path.write_text(
            "UniqueId;season;Playerteam#1;Position;Club;CapturedMatches;EventMatches;"
            "ControlMatches;NativeMatches;TrackedMinutes\n"
            f"4000000001;26-27;Alex;GK;Atlas;{matches};1;1;1;60\n",
            encoding="utf-8-sig",
        )
        stamp = 1_700_000_000 + matches
        os.utime(path, (stamp, stamp))
        return str(path)

    old = save("Z.csv", 1)
    latest = save("A.csv", 2)
    app = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=10).run()
    assert app.text_input(key="csv_path_0").value == latest
    assert app.dataframe[0].value["CapturedMatches"].iat[0] == 2
    save("A.csv", 3)
    app.button(key="refresh_csv").click().run()
    assert app.dataframe[0].value["CapturedMatches"].iat[0] == 3
    save("B.csv", 4)
    app.run()
    assert app.dataframe[0].value["CapturedMatches"].iat[0] == 4
    app.text_input(key="csv_path_0").input(old).run()
    save("C.csv", 5)
    app.run()
    assert not app.exception and not app.error
    assert app.dataframe[0].value["CapturedMatches"].iat[0] == 1


def test_similar_players_ranks_identical_profile_first():
    pop = pd.DataFrame({"A": [1.0, 2.0, 3.0, 1.0], "B": [5.0, 1.0, 2.0, 5.0]})
    sim = similar_players(pop, pop.iloc[0], {"A": False, "B": False})
    assert sim[3] == pytest.approx(100.0)
    assert sim.drop(0).idxmax() == 3


def test_strengths_and_weaknesses_do_not_overlap():
    ref = pd.DataFrame({c: [1.0, 2.0, 3.0] for c in "ABC"})
    row = pd.Series({"A": 3.0, "B": 1.0, "C": 2.0})
    strengths, weaknesses = strengths_weaknesses(ref, row, {c: False for c in "ABC"})
    assert strengths[0][0] == "A" and weaknesses[0][0] == "B"
    assert not {s for s, _ in strengths} & {s for s, _ in weaknesses}


def test_club_starter_is_player_with_most_minutes_at_role():
    base = _players().assign(
        Club=["X", "X", "X", "Y"], Mins=[500, 900, 2000, 100], UID=[1, 2, 3, 4]
    )
    starters = club_starters(base, "X", [{"name": "DC", "positions": ["D(C)"]}])
    assert starters["DC"]["Name"] == "b"


def test_evolution_table_deltas():
    old = pd.DataFrame({"UID": [1, 2], "Name": ["a", "b"], "Mins": [900, 900], "S": [50.0, 60.0]})
    new = pd.DataFrame({"UID": [1, 3], "Name": ["a", "c"], "Mins": [1800, 900], "S": [70.0, 10.0]})
    out = evolution_table(old, new, "S")
    assert out["UID"].tolist() == [1]
    assert out.iloc[0][["Avant", "Après", "Δ", "Δ min"]].tolist() == [50.0, 70.0, 20.0, 900]


def test_saved_search_encoding_round_trip():
    combos = {("D", "C"), ("GK", None)}
    assert _decode(_encode(combos)) == combos
    assert _decode(_encode((18, 23))) == (18, 23)
    assert _decode(_encode([np.int64(7)])) == [7]
