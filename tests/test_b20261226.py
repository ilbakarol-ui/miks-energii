"""B-20261226-1: doba z ENTSO-E bez jednego ze źródeł nie wchodzi do danych, a doby zastępcze są odświeżane."""
import pandas as pd

from mixtracker import entsoe, store
from tests.test_b20261225 import CC, Fake, _seed
from tests.test_entsoe import _doc, _flat, _ts
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)


class NoSolar(Fake):
    """Ostatnia doba Niemiec bez słońca (typ B16 kończy się 26 h wcześniej)."""
    solar_ok, gas = False, 1000

    def get(self, p):
        if p["documentType"] == "A65":
            return super().get(p)
        a, b = (pd.to_datetime(p[k], format="%Y%m%d%H%M", utc=True) for k in ("periodStart", "periodEnd"))
        pts, s, e = _flat(a, b, self.gas, 60)
        sol = _flat(a, b if self.solar_ok or "83F" not in p["in_Domain"] else b - pd.Timedelta(hours=26), 1000, 60)
        return _doc(_ts(pts, s, e, "PT60M", psr="B04"), _ts(*sol, "PT60M", psr="B16"))


def test_day_without_solar_waits_and_is_refreshed(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    for c in CC:
        df = store.read_daily(c["code"])
        df["solar"] = 24000.0
        store.write_daily(c["code"], df)
    s, log, f = {"min_day_coverage": 0.8}, [], NoSolar()
    entsoe.fill_gaps(s, log, client=f)
    de, pl, eu = (store.read_daily(c) for c in ("DE", "PL", "EU"))
    y = pl.index[-1]
    assert y not in de.index and y not in eu.index and any("bez wiatru albo słońca" in x and "DE" in x for x in log)
    assert store.read_state()["EU"]["zapas_dni"][-1] == f"{eu.index[-1]:%Y-%m-%d}"
    f.solar_ok, f.gas = True, 2000            # ENTSO-E dosłało słońce i poprawiło gaz
    entsoe.fill_gaps(s, log, client=f)
    de, eu = store.read_daily("DE"), store.read_daily("EU")
    assert de.at[y, "solar"] > 0 and de.at[eu.index[-2], "gas"] >= 2000 * 23 and eu.at[y, "gas"] >= 2 * 2000 * 23


def test_bad_day_already_saved_is_removed(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=Fake())
    y = store.read_daily("DE").index[-1]
    df = store.read_daily("DE")
    df.loc[df.index < y, "solar"] = 24000.0
    df.loc[y, "solar"] = 0.0
    store.write_daily("DE", df)
    entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=NoSolar())
    assert y not in store.read_daily("DE").index and y not in store.read_daily("EU").index
    assert f"{y:%Y-%m-%d}" not in store.read_state()["DE"]["zapas_dni"]


def test_prices_of_fallback_days(tmp_store, monkeypatch):
    from mixtracker import prices
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    monkeypatch.setattr(prices, "load_zones", lambda *a: {"DE": [{"zone": "DE-LU"}]})
    _seed(4)
    entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=Fake())
    df = store.read_daily("DE")
    y = df.index[-1]
    z = pd.DataFrame({"price_avg": 52.86, "price_min": 1.0, "price_max": 90.0, "price_neg_h": 0.0},
                     index=pd.DatetimeIndex(df.index[-2:], name="date"))
    monkeypatch.setattr(store, "read_zone", lambda name: z)
    assert entsoe.fill_prices({})["DE"] == 2 and store.read_daily("DE").at[y, "price_avg"] == 52.86
    assert store.read_daily("DE").iloc[0]["price_avg"] == 5.0 and entsoe.fill_prices({}) == {}


def test_small_winter_solar_gap_keeps_country_but_not_eu(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    for c in CC:
        df = store.read_daily(c["code"])
        df["solar"], df["load"] = 24000.0, 1_000_000.0
        store.write_daily(c["code"], df)
    entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=NoSolar())
    y = store.read_daily("PL").index[-1]
    assert y in store.read_daily("DE").index and y not in store.read_daily("EU").index
