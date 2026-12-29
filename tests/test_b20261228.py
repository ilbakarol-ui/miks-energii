"""B-20261228-1/2: wstępne ceny (jedna wartość na godzinę) poprawiane na końcu przebiegu; dane Polski pobierane równolegle."""
import datetime as dt
import json
import threading
import time

import numpy as np
import pandas as pd

from mixtracker import pl_market, prices, store, update
from tests.test_pipeline import FakeClient, tmp_store  # noqa: F401 (fixture)


def _day(d, tz="Europe/Rome", flat=True):
    idx = pd.date_range(pd.Timestamp(d).tz_localize(tz), pd.Timestamp(d + dt.timedelta(days=1)).tz_localize(tz), freq="15min", inclusive="left")
    v = 100 + np.arange(len(idx)) % 4 * 3.0 + np.arange(len(idx)) // 4
    s = pd.Series(v, index=idx.tz_convert("UTC"))
    return s.groupby(s.index.floor("h")).transform("first") if flat else s


def test_hour_flat():
    d = dt.date(2026, 12, 29)
    assert update._hour_flat(_day(d), "Europe/Rome", d)
    assert not update._hour_flat(_day(d, flat=False), "Europe/Rome", d)
    assert not update._hour_flat(None, "Europe/Rome", d)


def test_prelim_is_marked_and_fixed(tmp_store, monkeypatch):  # noqa: F811
    d = update._today("Europe/Rome") + dt.timedelta(days=1)
    first, full = _day(d), _day(d, flat=False)
    update._merge_zone("IT-North", prices.zone_daily(first, "Europe/Rome"))
    update._mark_prelim("IT-North", first, "Europe/Rome", d)
    assert json.loads(update._prelim_file().read_text())["IT-North"] == d.isoformat()
    ans = [first, full]
    monkeypatch.setattr(update.entsoe, "fetch_prices", lambda *a: ans.pop(0))
    log = []
    assert update.recheck_prelim(log, client=object()) == [] and "cena wstępna" in log[0]
    assert update.recheck_prelim(log, client=object()) == ["IT-North"]
    assert store.read_zone("IT-North")["price_avg"].iloc[-1] == round(float(full.mean()), 2)
    assert json.loads(update._prelim_file().read_text()) == {}
    assert update.recheck_prelim(log, client=object()) == []


def test_poland_fetch_in_threads(monkeypatch):
    names, idx = set(), pd.date_range("2026-12-25", periods=24, freq="h", tz="UTC")

    def price(client, zone, x, y):
        names.add(threading.current_thread().name)
        time.sleep(0.05)
        return pd.Series(1.0, index=idx)
    monkeypatch.setattr(pl_market, "fetch_price", price)

    class C:
        def get(self, p):
            raise pl_market.EntsoeError("brak")
    log = []
    df = pl_market.fetch(C(), dt.date(2026, 12, 25), dt.date(2026, 12, 26), log)
    assert len(names) > 1 and list(df.columns) == sorted(df.columns) and "price" in df and len(df) == 24
    assert any("produkcja" in x for x in log)


def test_empty_area_history_once_a_month(tmp_store, monkeypatch):  # noqa: F811
    from mixtracker import entsoe
    monkeypatch.setattr(entsoe, "FOLDER", store.PRICES.parent / "entsoe")
    monkeypatch.setattr(store, "write_daily", lambda *a: None)
    frm = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    conf = {**store.load_settings(), "entsoe": {"UK": {"domain": "x", "from": frm, "load": True, "generation": False}}}
    calls = []
    monkeypatch.setattr(entsoe, "fetch_days", lambda *a: calls.append(a[3:5]) or pd.DataFrame(index=pd.DatetimeIndex([], name="date")))
    log = []
    entsoe.update(conf, log, client=object())
    first = len(calls)
    entsoe.update(conf, log, client=object())
    assert first >= 6 and len(calls) - first <= 2 and "nie ma żadnych danych" in log[-1]
