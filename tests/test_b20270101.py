"""B-20270101-1/2/3: wykres tygodniowy w pierwszych dniach stycznia, ceny ważone z części dób, ceny ważone dób zastępczych."""
import datetime as dt

import numpy as np
import pandas as pd

from mixtracker import trends
from mixtracker.categories import DETAIL_KEYS
from tests.test_b20261225 import CC, Fake, _seed
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)


def _frame(end):
    idx = pd.date_range("2021-01-01", end, freq="D", name="date")
    d = pd.DataFrame(100.0, index=idx, columns=["cov", *DETAIL_KEYS, "storage_charge", "load", "xborder"])
    d["cov"] = 1.0
    for c in ("price_avg", "price_min", "price_max", "price_neg_h"):
        d[c] = 50.0
    for k in ("solar", "wind", "gen", "load"):
        d["pw_" + k], d["pq_" + k] = 4.0, 100.0       # 40 EUR/MWh
    return d


def test_weekly_chart_in_first_days_of_january(monkeypatch):
    from mixtracker import build, store
    monkeypatch.setattr(store, "has_daily", lambda c: c["code"] == "PL")
    monkeypatch.setattr(store, "read_daily", lambda code, *a: _frame("2027-01-04"))
    monkeypatch.setattr(store, "load_countries", lambda *a: [c for c in _COUNTRIES if c["code"] == "PL"])
    p = build.build(store.load_settings(), today=dt.date(2027, 1, 5))
    assert p["meta"]["year"] == 2027 and p["meta"]["week_year"] == 2026
    cur = p["weekly"]["PL"]["gen_total"]["cur"]
    assert sum(v is not None for v in cur) == 53        # było 0 – pusta linia bieżącego roku do 10.01


from mixtracker.store import load_countries  # noqa: E402
_COUNTRIES = load_countries()


def test_capture_from_part_of_the_days_is_hidden():
    d = _frame("2026-12-31")
    gap = d.index >= "2026-11-05"
    d.loc[gap, [c for c in d if c.startswith(("pw_", "pq_"))]] = np.nan
    e, _ = trends.derive(d, 0.9)
    nov = trends.period_values(e, dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    okt = trends.period_values(e, dt.date(2026, 10, 1), dt.date(2026, 10, 31))
    assert nov["price_avg"] == 50 and nov["capture_wind"] is None      # było 40 z 4 dni
    assert round(okt["capture_wind"]) == 40
    w = trends.weekly_profile(e, 2026, 5, 3, 52)["capture_wind"]["cur"]
    assert w[43] == 40 and w[44] is None                               # tydz. 45: 3 z 7 dób


def test_capture_prices_for_fallback_days(tmp_store, monkeypatch):  # noqa: F811
    from mixtracker import entsoe, prices, store
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    monkeypatch.setattr(prices, "load_zones", lambda *a: {"DE": [{"zone": "DE-LU"}]})
    calls = []

    def px(client, zone, tz, a, b):
        calls.append(zone)
        i = pd.date_range(pd.Timestamp(a, tz=tz), pd.Timestamp(b, tz=tz) + pd.Timedelta(days=1), freq="h", inclusive="left").tz_convert("UTC")
        return pd.Series(np.where(i.tz_convert(tz).hour < 12, 20.0, 80.0), index=i)
    monkeypatch.setattr(entsoe, "fetch_prices", px)
    _seed(3)
    log = []
    entsoe.fill_gaps({"min_day_coverage": 0.8}, log, client=Fake())
    de, pl = store.read_daily("DE"), store.read_daily("PL")
    y = de.index[-1]
    assert calls == ["DE-LU"] and de.at[y, "pq_gen"] >= 23000
    assert abs(1000 * de.at[y, "pw_gen"] / de.at[y, "pq_gen"] - 50) < 3 and abs(1000 * de.at[y, "pw_load"] / de.at[y, "pq_load"] - 50) < 3
    assert np.isnan(pl.at[y, "pq_gen"])                       # kraj bez strefy cenowej – jak dotąd

    def broken(*a):
        raise entsoe.EntsoeError("HTTP 503")
    monkeypatch.setattr(entsoe, "fetch_prices", broken)
    log.clear()
    entsoe.fill_gaps({"min_day_coverage": 0.8}, log, client=Fake())
    assert y in store.read_daily("DE").index and any("Ceny ważone produkcją bez odświeżenia" in x for x in log)
