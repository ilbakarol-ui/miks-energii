"""B-20261223-1/2: doba GB bez słońca z AGPT zachowuje FUELHH, naprawa szuka spóźnionych publikacji; opis dób NL z Energy-Charts."""
import datetime as dt

import pandas as pd
import pytest

from mixtracker import elexon, entsoe


def _source():
    fuel, agpt = [], []
    for t in pd.date_range("2026-11-26T00:00Z", "2026-12-02T23:30Z", freq="30min"):
        z = t.strftime("%Y-%m-%dT%H:%MZ")
        for k, v in (("CCGT", 17000), ("NUCLEAR", 4900), ("WIND", 12000), ("INTFR", 900)):
            fuel.append(dict(startTime=z, fuelType=k, generation=v, publishTime=z))
        pub = pd.Timestamp("2026-12-10T00:00Z") if t >= pd.Timestamp("2026-11-28T00:00Z") else t
        for k, v in (("Wind Offshore", 9000), ("Wind Onshore", 4000), ("Solar", 300)):
            agpt.append((pub, dict(startTime=z, psrType=k, quantity=v, publishTime=pub.strftime("%Y-%m-%dT%H:%MZ"),
                                   businessType="Production")))
    return fuel, agpt


@pytest.mark.parametrize("late_published", [True, False])
def test_gb_days_without_solar_keep_fuelhh(monkeypatch, late_published):
    fuel, agpt = _source()
    cut = pd.Timestamp("2027-01-01T00:00Z") if late_published else pd.Timestamp("2026-12-05T00:00Z")
    monkeypatch.setattr(elexon, "fetch_fuelhh", lambda a, b: fuel)
    monkeypatch.setattr(elexon, "fetch_agpt", lambda s, e: [r for p, r in agpt if s <= p <= e and p < cut])

    class Today(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 24)

    class Now(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 24, 3, tzinfo=tz)

    monkeypatch.setattr(elexon.dt, "date", Today)
    monkeypatch.setattr(elexon.dt, "datetime", Now)
    df, _ = elexon.fetch_days(dt.date(2026, 11, 27), dt.date(2026, 12, 2))
    gap = df.loc["2026-11-28":"2026-12-02"]
    assert (gap["gas"] == 408000).all() and (gap["nuclear"] == 117600).all()
    if late_published:
        assert (gap["cov"] == 1).all() and (gap["solar"] == 7200).all()
    else:
        assert (gap["cov"] == elexon.NO_SOLAR_COV).all() and gap["solar"].isna().all()


def test_nl_note_about_days_from_energy_charts():
    idx = pd.date_range("2026-12-01", "2026-12-10")
    raw = pd.DataFrame({"load": 300000.0, "misc": 5000.0}, index=idx)
    df = raw.copy()
    assert entsoe.kept_note(df, raw, {"prelim_days": 30}) == ""
    df.loc["2026-12-05":, ["load", "misc"]] = [390000.0, 64912.8]
    txt = entsoe.kept_note(df, raw, {"prelim_days": 30})
    assert "6 dób (05.12–10.12) zostaje z Energy-Charts" in txt and "stałe 65 GWh/d" in txt
    assert entsoe.kept_note(df, raw, {}) == ""
