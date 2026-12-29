"""B-20261227-3: brakujące ceny na jutro jeszcze raz z ENTSO-E na końcu przebiegu popołudniowego."""
import datetime as dt

from mixtracker import store, update
from tests.test_b20261224 import _Down, _Entsoe
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)


def test_last_try_fills_only_missing(tmp_store):
    res = update.update_prices_ahead(store.load_settings(), budget_minutes=5, client=_Down(dt.date(2020, 1, 1)), retry_wait=0,
                                     entsoe_client=_Entsoe(fail=True))
    n, log, e = len(res["missing_ahead"]), [], _Entsoe()
    assert n and update.prices_last_try(log, e) == [] and e.n == n and "na końcu przebiegu" in log[-1]
    assert update.prices_last_try(log, e) == [] and e.n == n              # komplet – bez zapytań
