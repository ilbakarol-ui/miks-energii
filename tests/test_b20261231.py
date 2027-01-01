"""Poprawki z przeglądu 31.12.2026 (B-20261231-1/3)."""
import datetime as dt

import pandas as pd

from mixtracker import entsoe, prices, store, trends
from tests.test_b20261225 import CC, _seed
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)


def test_same_week_after_53_week_year():
    D = dt.date
    assert trends.same_week(D(2026, 12, 28), 1) == (D(2025, 12, 29), D(2026, 1, 4))
    assert trends.same_week(D(2027, 1, 4), 1)[0] == D(2026, 1, 5)
    assert trends.same_week(D(2026, 12, 21), 1)[0] == D(2025, 12, 22)          # zwykły tydzień bez zmian
    d = D(2024, 1, 1)
    while d < D(2030, 1, 1):
        for k in range(1, 6):
            a, b = trends.same_week(d, k)
            assert a.weekday() == 0 and (b - a).days == 6 and abs((a - trends._shift_years(d, -k)).days) <= 3
        d += dt.timedelta(days=7)


def test_prices_of_days_outside_fallback_list(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    monkeypatch.setattr(prices, "load_zones", lambda *a: {"DE": [{"zone": "DE-LU"}]})
    _seed(4)
    df = store.read_daily("DE")
    df.loc[df.index[-2:], "price_avg"] = float("nan")
    store.write_daily("DE", df)
    z = pd.DataFrame({"price_avg": 52.86, "price_min": 1.0, "price_max": 90.0, "price_neg_h": 0.0}, index=pd.DatetimeIndex(df.index, name="date"))
    monkeypatch.setattr(store, "read_zone", lambda name: z)
    assert entsoe.fill_prices({}) == {"DE": 2}
    p = store.read_daily("DE")["price_avg"]
    assert p.iloc[-1] == 52.86 and p.iloc[0] == 5.0


def test_stage_line():
    from mixtracker.run_daily import stage_line
    assert stage_line([("start", 0), ("A", 600), ("B", 606), ("C", 780)]) == "Czas etapów (min): A 10,0; C 2,9; pozostałe 0,1"
