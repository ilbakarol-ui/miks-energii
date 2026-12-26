"""D-20261226-1: dane rynkowe Polski i zakładki tradera."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from mixtracker import fuel, pl_daily, pl_market, pl_weather, pse, trader


def frame(days=70, start="2026-03-01"):
    idx = pd.date_range(start, periods=days * 24, freq="h", tz="UTC")
    h = idx.tz_convert(trader.TZ).hour.to_numpy()
    solar = np.clip(8000 * np.sin((h - 6) / 12 * np.pi), 0, None)
    wind = 3000 + 2000 * np.sin(np.arange(len(idx)) / 37)
    load = 18000 + 3000 * np.sin((h - 8) / 24 * 2 * np.pi)
    price = 20 + (load - solar - wind) / 200
    return pd.DataFrame({"price": price, "price_de": price - 5, "price_cz": price, "price_se4": price - 20, "load": load, "load_fc": load,
                         "solar": solar, "wind_onshore": wind, "solar_fc": solar, "wind_onshore_fc": wind, "gas": 1500.0, "hard_coal": 5000.0,
                         "lignite": 3000.0, "hydro_ror": 200.0, "hydro_pumped": 50.0, "biomass": 300.0,
                         **{f"flow_{b}": 100.0 for b in trader.BORDERS}}, index=idx)


def test_capture_matches_definition():
    d = trader.prepare(frame())
    m = trader.capture(d, "month")
    x = d[d.month == "2026-04"]
    want = (x.price * x.solar).sum() / x.solar.sum()
    assert m.loc["2026-04", "solar"] == pytest.approx(want)
    assert m.loc["2026-04", "base"] == pytest.approx(x.price.mean())
    assert m.loc["2026-04", "gas"] == pytest.approx(x.price.mean())      # stała produkcja = cena base


def test_capture_skips_missing_and_tiny_sources():
    f = frame()
    f.loc[f.index[len(f) // 3]:, "solar"] = np.nan
    f["wind_offshore"] = 5.0
    m = trader.capture(trader.prepare(f), "month")
    assert np.isnan(m.loc["2026-04", "solar"]) and np.isnan(m.loc["2026-04", "wind_offshore"])


def test_groups_and_residual():
    d = trader.prepare(frame())
    assert d.hydro.iloc[0] == 200 and d.storage.iloc[0] == 50
    r = d.iloc[12]
    assert r.resid == pytest.approx(r.load - r.wind_onshore - r.solar)
    assert d.imp.iloc[0] == 600


def test_daily_peak_only_on_workdays_and_dst_day():
    dl = trader.daily(trader.prepare(frame()))
    assert np.isnan(dl.loc["2026-03-28", "peak"]) and np.isfinite(dl.loc["2026-03-27", "peak"])
    assert np.isfinite(dl.loc["2026-03-29", "base"])       # doba 23-godzinna


def test_curve_learns_relation_without_future():
    d = trader.prepare(frame())
    c = trader.fit_curve(d, "2026-05-01")
    assert c(np.array([12000.0]), np.array([12.0]))[0] == pytest.approx(80, abs=6)
    f2 = frame()
    f2.loc["2026-05-01":, "price"] = 9999
    c2 = trader.fit_curve(trader.prepare(f2), "2026-05-01")
    assert c2(np.array([12000.0]), np.array([12.0]))[0] == pytest.approx(c(np.array([12000.0]), np.array([12.0]))[0])


def test_bucket_order():
    s = {"lignite": 80.0, "coal": 120.0, "gas": 150.0}
    got = trader._bucket(pd.Series([-5, 30, 80, 118, 150, 300, np.nan]), s).tolist()
    assert got[:6] == ["neg", "res", "lignite", "coal", "gas", "above"] and pd.isna(got[6])


def test_srmc():
    s = fuel.srmc(33.0, 100.0, 70.0, 1.1)
    assert s["gas"] == pytest.approx(33 / 0.55 + 70 * 0.202 / 0.55)
    assert fuel.srmc(None, 100, 70, 1.1)["gas"] is None


def test_ngp_parser():
    t = "\ufeffIndex name;Delivery date;Index Value (€/MWh);Index Volume (MWh);Number of trades;\nTTF Neutral Gas Price 2026-12-25;2026-12-25;64.401;1;2\n"
    assert fuel.parse_ngp(t).to_dict() == {"2026-12-25": 64.401}


def test_write_keeps_old_values(tmp_path, monkeypatch):
    monkeypatch.setattr(pl_market, "HOURLY", tmp_path)
    f = frame(3)[["price", "load"]]
    assert pl_market.write(f) == 1
    assert pl_market.write(f) == 0                    # bez zmian – plik nietknięty
    g = f.copy()
    g["load"] = np.nan
    g["price"] += 1
    pl_market.write(g)
    r = pl_market.read()
    assert r.load.iloc[0] == pytest.approx(f.load.iloc[0], abs=.01) and r.price.iloc[0] == pytest.approx(f.price.iloc[0] + 1, abs=.01)


def test_weather_combine_weights():
    idx = pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC")
    mk = lambda t, g: pd.DataFrame({"temperature_2m": t, "shortwave_radiation": g, "wind_speed_100m": 12.0}, index=idx)  # noqa: E731
    pts = pd.DataFrame({"wind_on": [1.0, 0], "wind_off": [0.0, 0], "solar": [.5, .5], "temp": [.75, .25]})
    r = pl_weather.combine([mk(4.0, 100.0), mk(0.0, 200.0)], pts)
    assert r.temp.iloc[0] == 3 and r.ghi.iloc[0] == 150 and r.cf_on.iloc[0] == 1


def test_plan_hour_start(tmp_path, monkeypatch):
    monkeypatch.setattr(pse, "FOLDER", tmp_path)
    rows = [{"business_date": "2026-12-27", "plan_dtime_utc": str(t), "publication_ts_utc": "2026-12-26 05:00", "grid_demand_fcst": 15000,
             "fcst_wi_tot_gen": 1000, "fcst_pv_tot_gen": 0, "planned_exchange": 0, "surplus_cap_avail_tso": 5000, "req_pow_res": 1000}
            for t in pd.date_range("2026-12-27 00:00", periods=24, freq="h")]
    assert pse.update_plan([], dt.date(2026, 12, 27), fetch=lambda *a: rows, now=pd.Timestamp("2026-12-26T06:00Z"))
    p = pd.read_csv(tmp_path / "plan.csv")
    assert p.utc.iloc[0] == "2026-12-26T23:00Z"
    assert pd.read_csv(tmp_path / "plan_runs.csv").load.iloc[0] == 360


def test_outage_spans_merge():
    t = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731
    ev = pd.DataFrame([dict(unit_eic="a", unit_name="BEL 1", psr="B02", nominal_mw=370, available_mw=0, business_type="A53", start=t(s), end=t(e))
                       for s, e in (("2026-12-20", "2026-12-28"), ("2026-12-28", "2027-01-03"), ("2027-02-01", "2027-02-05"))])
    r = pl_daily.spans(ev, t("2026-12-26"))
    assert [(x["now"], x["end"]) for x in r] == [(True, "2027-01-03"), (False, "2027-02-05")]


def test_block_is_json_and_survives_partial_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(pl_market, "HOURLY", tmp_path / "h")
    monkeypatch.setattr(pse, "FOLDER", tmp_path / "pse")
    monkeypatch.setattr(pl_weather, "FOLDER", tmp_path / "wx")
    monkeypatch.setattr(fuel, "MONTHLY", tmp_path / "fuel.csv")
    pl_market.write(frame())
    out = trader.block([], ttf=pd.Series(dtype=float))
    json.dumps(out, allow_nan=False)
    assert out["today"]["days"] and out["capture"]["sources"] and not out["errors"], out["errors"]


def test_price_gap_from_pse(tmp_path, monkeypatch):
    monkeypatch.setattr(pl_market, "HOURLY", tmp_path)
    monkeypatch.setattr(pl_market, "nbp_eur", lambda a, b: pd.Series([4.0]))
    f = frame(5)[["price", "load"]]
    day = f.index.tz_convert(trader.TZ).strftime("%Y-%m-%d") == "2026-03-03"
    f.loc[day, "price"] = np.nan
    pl_market.write(f)
    q = [{"dtime_utc": str(t + pd.Timedelta(minutes=15))[:19], "csdac_pln": 400.0} for t in pd.date_range(f.index[day][0], periods=96, freq="15min")]
    log = []
    assert pl_market.fill_price_gaps(log, "2026-01-01", fetch=lambda ep, flt: q if "2026-03-03" in flt else []) == 1
    assert pl_market.read().price[day].tolist() == [100.0] * 24 and "2026-03-03" in log[0]
