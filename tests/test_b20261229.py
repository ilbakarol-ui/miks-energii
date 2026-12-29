"""B-20261229-1/2/3: dziura w wietrze, ceny innych aukcji, popołudnie bez Energy-Charts."""
import datetime as dt

import numpy as np
import pandas as pd

from mixtracker import entsoe, run_daily, store, update
from tests.test_b20261224 import _Down, _doc, _Entsoe, _ts
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)


def _hist(wind=500.0, solar=10.0):
    i = pd.date_range("2026-12-10", "2026-12-27", name="date")
    return pd.DataFrame({"cov": 1.0, "wind_onshore": wind, "wind_offshore": 0.0, "solar": solar, "load": 1200.0}, index=i)


def test_source_gap():
    d = pd.Timestamp("2026-12-28")
    new = pd.DataFrame({"wind_onshore": [0.0], "wind_offshore": [0.0], "solar": [0.0]}, index=[d])
    assert entsoe._source_gap(_hist(), new, d) == "wiatr na lądzie"            # brak morskiego w historii – bez reakcji
    assert entsoe._source_gap(_hist(wind=5.0), new, d) == ""
    assert entsoe._source_gap(_hist(), new.assign(wind_onshore=40.0), d) == ""
    assert entsoe._source_gap(_hist(), new.assign(wind_onshore=np.nan), d) == "wiatr na lądzie"


def test_other_auctions_skipped():
    a, b = "2026-12-28T23:00Z", "2026-12-29T23:00Z"
    da, intra = _ts(a, b, "PT60M", [(1, 73.17)]), _ts(a, b, "PT60M", [(1, 59.12)])
    s = entsoe.parse_prices(_doc(da, intra.replace("<TimeSeries>", "<TimeSeries><contract_MarketAgreement.type>A07</contract_MarketAgreement.type>")))
    assert (s == 73.17).all() and len(s) == 24
    assert (entsoe.parse_prices(_doc(da, intra)) == 73.17).all()            # bez oznaczenia: pierwsza z powtórzonych


def test_fallback_does_not_overwrite_saved_price(tmp_store):  # noqa: F811
    today = pd.Timestamp(update._today("Europe/Prague"))
    update._merge_zone("CZ", pd.DataFrame({"price_avg": [73.17]}, index=pd.DatetimeIndex([today], name="date")))
    res = update.update_prices_ahead(store.load_settings(), budget_minutes=5, client=_Down(dt.date(2020, 1, 1)), retry_wait=0, entsoe_client=_Entsoe())
    z = store.read_zone("CZ")["price_avg"]
    assert z[today] == 73.17 and z[today + pd.Timedelta(days=1)] > 80 and res["outage"] is True


def test_afternoon_outage_skips_late_fetch():
    import inspect
    src = inspect.getsource(run_daily.main)
    assert src.index('run.get("outage")') < src.index("LATE_BUDGET_MIN, late")
