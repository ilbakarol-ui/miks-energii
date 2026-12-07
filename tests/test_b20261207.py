"""B-20261207-1 (wdrożone 7.12): zaniżony agregat UE przy komplecie krajów – serie z sumy krajów zamiast luki."""
import pandas as pd

from mixtracker import build, run_daily
from tests.test_b20261111 import COUNTRIES, _frames

DAY = pd.Timestamp("2026-11-10")


def test_complete_members_use_country_sum():
    fr = _frames(eu_solar=0.904, eu_gas=0.972)
    out = build._flag_partial_tail(fr, COUNTRIES, 0.8)
    assert out == {"EU": [(DAY, ["słońce z sumy krajów"])]}            # gaz 0,972 – w granicy 5%, bez zmian
    eu = fr["EU"]
    assert eu.at[DAY, "cov"] == 1.0
    # w poprzednich dobach EU = suma krajów (stosunek 1,0) → seria = suma krajów
    assert eu.at[DAY, "solar"] == 5 * 72000.0 and abs(eu.at[DAY, "gas"] - 486000.0) < 1e-6
    assert build._ref_date(fr, 0.8).isoformat() == "2026-11-10"


def test_one_missing_country_and_typical_ratio():
    fr = _frames(eu_solar=0.6)
    idx = fr["EU"].index
    fr["EU"].loc[idx[:-1], "solar"] = 0.98 * 5 * 72000.0      # zwykle agregat = 98% sumy krajów
    fr["IT"] = fr["IT"].drop(index=DAY)                       # jeden kraj bez doby (jak MT)
    out = build._flag_partial_tail(fr, COUNTRIES, 0.8)
    assert out["EU"] == [(DAY, ["słońce z sumy krajów"])]
    assert abs(fr["EU"].at[DAY, "solar"] - 0.98 * 4 * 72000.0) < 1e-6 and fr["EU"].at[DAY, "cov"] == 1.0


def test_summary_line_names_country_sum():
    p = {"control": {"EU": {"partial_last": {"series": {"2026-12-06": ["słońce z sumy krajów"]}}}}}
    assert "EU 06.12 (słońce z sumy krajów)" in run_daily._partial_lines(p)[0]
