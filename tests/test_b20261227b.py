"""B-20261227-2: dane wstępne ENTSO-E dla NL przeliczane do poziomu Energy-Charts, gdy tego brakuje."""
import pandas as pd

from mixtracker import entsoe
from mixtracker.categories import DETAIL_KEYS

CFG = {"from": "2026-09-01", "prelim_days": 35, "load": True, "generation": True}


def _frames(n_ec=10, n_gap=4):
    d = pd.date_range("2026-12-11", periods=n_ec + n_gap, name="date")
    raw = pd.DataFrame(0.0, index=d, columns=["load", "load_cov", "cov"] + DETAIL_KEYS + ["storage_charge"])
    raw[["load", "load_cov", "cov", "misc", "gas"]] = [300.0, 1.0, 1.0, 5.0, 100.0]
    ec = raw.drop(columns="load_cov").iloc[:n_ec].copy()
    ec[["load", "misc"]] = [390.0, 65.0]
    return ec, raw


def test_gap_days_scaled_and_stable():
    ec, raw = _frames()
    out, _, _ = entsoe.apply(ec, raw, CFG, 0.8)
    assert out["load"].round(3).eq(390).all() and out["misc"].round(3).eq(65).all() and out["gas"].eq(100).all()
    again, _, _ = entsoe.apply(out, raw, CFG, 0.8)                       # druga noc nie mnoży ponownie
    assert again["load"].round(3).eq(390).all() and again["misc"].round(3).eq(65).all()
    raw["load"] = 385.0                                                  # korekta ENTSO-E ma pierwszeństwo
    assert entsoe.apply(again, raw, CFG, 0.8)[0]["load"].eq(385).all()


def test_too_few_common_days_unchanged():
    ec, raw = _frames(n_ec=3)
    assert entsoe.apply(ec, raw, CFG, 0.8)[0]["load"].iloc[-1] == 300
