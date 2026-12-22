"""B-20261222-1 (wstępne dane ENTSO-E dla NL) i B-20261222-2 (GB: luka FUELHH z AGPT)."""
import datetime as dt

import numpy as np
import pandas as pd

from mixtracker import elexon, entsoe
from mixtracker.categories import DETAIL_KEYS


def _frame(days, load, misc):
    df = pd.DataFrame(0.0, index=days, columns=["load", "cov", "storage_charge"] + DETAIL_KEYS)
    df["load"], df["misc"], df["cov"] = load, misc, 1.0
    return df


def test_nl_preliminary_entsoe_does_not_replace_higher_energy_charts():
    days = pd.date_range("2026-10-01", "2026-12-21")
    raw = _frame(days, 300.0, 5.0).assign(load_cov=1.0)
    ec = _frame(days, 380.0, 60.0)
    ec.loc["2026-12-20", "load"] = 305.0          # różnica poniżej 5% – wygrywa ENTSO-E
    cfg = {"from": "2026-09-01", "load": True, "generation": True}
    out, _, _ = entsoe.apply(ec, raw, {**cfg, "prelim_days": 35}, 0.8)
    assert out.loc["2026-12-21", ["load", "misc"]].tolist() == [380.0, 60.0]
    assert out.loc["2026-12-20", ["load", "misc"]].tolist() == [300.0, 5.0]
    assert out.loc["2026-11-10", ["load", "misc"]].tolist() == [300.0, 5.0]   # po 35 dniach dane końcowe
    out, _, _ = entsoe.apply(ec, raw, cfg, 0.8)
    assert (out["load"] == 300.0).all()


def _records(types=("Fossil Gas", "Nuclear", "Biomass", "Wind Offshore", "Wind Onshore", "Solar")):
    mw = {"Fossil Gas": 8000, "Nuclear": 4700, "Biomass": 2500, "Wind Offshore": 9000, "Wind Onshore": 4000, "Solar": 300}
    fuel, agpt = [], []
    for t in pd.date_range("2026-11-26T00:00Z", "2026-11-28T23:30Z", freq="30min"):
        z = t.strftime("%Y-%m-%dT%H:%MZ")
        if t < pd.Timestamp("2026-11-27T13:00Z"):
            fuel += [dict(startTime=z, fuelType=k, generation=v, publishTime=z)
                     for k, v in (("CCGT", 17000), ("NUCLEAR", 4900), ("BIOMASS", 2400), ("WIND", 12000), ("INTFR", 900))]
        agpt += [dict(startTime=z, psrType=k, quantity=mw[k], publishTime=z, businessType="Production") for k in types]
    return fuel, agpt


def _days(monkeypatch, fuel, agpt):
    monkeypatch.setattr(elexon, "fetch_fuelhh", lambda a, b: fuel)
    monkeypatch.setattr(elexon, "fetch_agpt", lambda a, b: agpt)
    return elexon.fetch_days(dt.date(2026, 11, 26), dt.date(2026, 11, 28))[0]


def test_gb_gap_filled_from_agpt(monkeypatch):
    fuel, agpt = _records()
    d = _days(monkeypatch, fuel, agpt)
    assert d["gas"].tolist() == [17000 * 24, 17000 * 13 + 8000 * 11, 8000 * 24] and (d["cov"] == 1).all()
    assert d["xborder"].iloc[0] == 900 * 24 and d["xborder"].iloc[1:].isna().all()
    assert _days(monkeypatch, [], agpt)["gas"].tolist() == [8000 * 24] * 3
    assert _days(monkeypatch, [], []).empty


def test_gb_incomplete_agpt_is_not_used(monkeypatch):
    fuel, agpt = _records(("Fossil Gas", "Nuclear", "Biomass", "Wind Onshore", "Solar"))   # bez morskich farm
    d = _days(monkeypatch, fuel, agpt)
    assert pd.Timestamp("2026-11-28") not in d.index or not d.loc["2026-11-28", "cov"] > 0
    assert np.isclose(d.loc["2026-11-26", "gas"], 17000 * 24)
