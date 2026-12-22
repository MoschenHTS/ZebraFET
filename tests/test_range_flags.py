"""
test_range_flags.py: an LC50 or an interval limit outside the tested concentrations
is flagged, in the fit result, the daily series and the exports.
"""
import pytest

from src.core.biostatistics import (RANGE_ABOVE, RANGE_BELOW, RANGE_WITHIN,
                                    annotate_range, calculate_lc50_robust,
                                    classify_range, range_warnings,
                                    select_best_model_lc50)

CONCS = [1.0, 2.0, 4.0, 8.0, 16.0]


def design(percent):
    plot = [{"type": "Substrate", "x": x, "y": y} for x, y in zip(CONCS, percent)]
    counts = [{"x": x, "k": round(y / 100 * 20), "n": 20} for x, y in zip(CONCS, percent)]
    return plot, counts


class TestClassifyRange:
    @pytest.mark.parametrize("value, expected", [
        (0.5, RANGE_BELOW), (1.0, RANGE_WITHIN), (16.0, RANGE_WITHIN),
        (16.01, RANGE_ABOVE), (None, None), (float("nan"), None),
    ])
    def test_position_against_the_tested_concentrations(self, value, expected):
        assert classify_range(value, 1.0, 16.0) == expected


class TestFittedResults:
    def test_an_lc50_inside_the_range_is_not_flagged(self):
        plot, counts = design([0, 10, 50, 90, 100])
        result = calculate_lc50_robust(plot, bottom=0.0, top=100.0, count_data=counts,
                                       control_counts=(0, 20))
        assert result["range_flag"] == RANGE_WITHIN
        assert result["tested_min"] == 1.0 and result["tested_max"] == 16.0

    def test_an_lc50_beyond_the_highest_concentration_is_flagged(self):
        plot, counts = design([0, 5, 10, 20, 35])
        result = calculate_lc50_robust(plot, bottom=0.0, top=100.0, count_data=counts,
                                       control_counts=(0, 20))
        assert result["lc50_numeric"] > 16.0
        assert result["range_flag"] == RANGE_ABOVE
        assert any("above the highest" in w for w in range_warnings(result))

    def test_the_auto_selected_fit_carries_the_flags_too(self):
        plot, counts = design([0, 5, 10, 20, 35])
        result = select_best_model_lc50(plot, count_data=counts, control_counts=(0, 20))
        if result["lc50_numeric"] is not None and result["lc50_numeric"] > 16.0:
            assert result["range_flag"] == RANGE_ABOVE
        assert "range_flag" in result

    def test_an_interval_limit_past_the_range_is_named_separately(self):
        result = annotate_range(
            {"lc50_numeric": 10.0, "ci_low": 6.0, "ci_high": 40.0}, CONCS)
        assert result["range_flag"] == RANGE_WITHIN
        assert result["ci_high_flag"] == RANGE_ABOVE
        assert result["ci_low_flag"] == RANGE_WITHIN
        assert range_warnings(result) == [
            "The upper limit of the interval lies above the highest concentration "
            "tested and is an extrapolation."
        ]

    def test_no_mortality_and_full_mortality_have_no_fitted_value_to_flag(self):
        plot, counts = design([0, 0, 0, 0, 0])
        none = select_best_model_lc50(plot, count_data=counts, control_counts=(0, 20))
        assert "above the highest concentration tested" in none["lc50"]
        plot, counts = design([100] * 5)
        full = select_best_model_lc50(plot, count_data=counts, control_counts=(0, 20))
        assert "below the lowest concentration tested" in full["lc50"]
        assert range_warnings(none) == range_warnings(full) == []


def malformation_summary(malformed, n=20):
    import pandas as pd
    rows = [{"conc_id": "Co1", "conc_type": "Control", "conc_value": 0.0, "total": n, "live": n,
             "malformed": 0}]
    rows += [{"conc_id": f"C{i}", "conc_type": "Substrate", "conc_value": x, "total": n, "live": n,
              "malformed": m} for i, (x, m) in enumerate(zip(CONCS, malformed), start=1)]
    return pd.DataFrame(rows)


class TestMalformationEc50:
    def test_an_ec50_inside_the_range_is_not_flagged(self):
        from src.core.biostatistics import calculate_teratogenic_index, ec50_warnings
        ti = calculate_teratogenic_index(malformation_summary([0, 2, 9, 17, 20]), 10.0,
                                         bottom=0.0, top=100.0, lc50_range_flag=RANGE_WITHIN)
        assert ti["ec50_numeric"] is not None
        assert ti["ec50_range_flag"] == RANGE_WITHIN
        assert ti["ti_extrapolated"] is False
        assert ec50_warnings(ti) == []

    def test_an_ec50_past_the_highest_concentration_is_flagged(self):
        from src.core.biostatistics import calculate_teratogenic_index, ec50_warnings
        ti = calculate_teratogenic_index(malformation_summary([0, 0, 1, 2, 5]), 10.0,
                                         bottom=0.0, top=100.0, lc50_range_flag=RANGE_WITHIN)
        assert ti["ec50_numeric"] > 16.0
        assert ti["ec50_range_flag"] == RANGE_ABOVE
        assert ti["ti_extrapolated"] is True
        assert ec50_warnings(ti)[0] == (
            "The malformation EC50 lies above the highest concentration tested and is an "
            "extrapolation.")

    def test_the_index_is_extrapolated_when_only_the_lc50_is(self):
        from src.core.biostatistics import calculate_teratogenic_index, ec50_warnings
        ti = calculate_teratogenic_index(malformation_summary([0, 2, 9, 17, 20]), 40.0,
                                         bottom=0.0, top=100.0, lc50_range_flag=RANGE_ABOVE)
        assert ti["ec50_range_flag"] == RANGE_WITHIN
        assert ti["ti_extrapolated"] is True
        assert "The LC50 in the index is an extrapolation." in ec50_warnings(ti)

    def test_the_export_carries_the_flags(self, tmp_path):
        from src.export.analysis_export import _endpoints_table
        table = _endpoints_table({"lc50_results": {}, "noec_loec_results": {},
                                  "teratogenic_index": {"ec50_range_flag": RANGE_ABOVE,
                                                        "ti_extrapolated": True}}, {})
        rows = dict(zip(table["endpoint"], table["value"]))
        assert rows["EC50 malformation position relative to tested range"] == RANGE_ABOVE
        assert rows["Teratogenic index extrapolated"] == True  # noqa: E712 (numpy bool in a frame)
