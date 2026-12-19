"""B-20261218-1: Energy-Charts niedostępne (HTTP 503) – ceny przerywane po 2 strefach zamiast ok. 5 min na każdą strefę."""
import datetime as dt

from mixtracker import store, update
from mixtracker.energycharts import FetchError
from tests.test_pipeline import FakeClient, tmp_store  # noqa: F401 (fixture)


class _Down(FakeClient):
    def price(self, zone, start, end):
        self.requests_made += 1
        raise FetchError("HTTP 503")


class _OneBad(FakeClient):
    """Jedna strefa z 503 – pozostałe pobierane normalnie (licznik zeruje się po sukcesie)."""
    def price(self, zone, start, end):
        if zone == "AT":
            self.requests_made += 1
            raise FetchError("HTTP 503")
        return super().price(zone, start, end)


def test_outage_stops_after_two_zones(tmp_store):
    settings = store.load_settings()
    c = _Down(data_from=dt.date(2020, 1, 1))
    res = update.update_prices_ahead(settings, budget_minutes=5, client=c, retry_wait=0)
    assert c.requests_made == update.PRICE_OUTAGE_ZONES
    assert any("Energy-Charts niedostępne (HTTP 503)" in m and "pominięto strefy od" in m for m in res["log"])
    assert len(res["missing_ahead"]) > 2


def test_single_bad_zone_does_not_stop(tmp_store):
    settings = store.load_settings()
    c = _OneBad(data_from=dt.date(2020, 1, 1))
    res = update.update_prices_ahead(settings, budget_minutes=5, client=c, retry_wait=0)
    assert not any("niedostępne" in m for m in res["log"])
    assert "AT" in res["missing_ahead"] and len(res["missing_ahead"]) == 1


def test_outage_counts_connection_errors_not_4xx():
    o = update._Outage()
    o.fail(FetchError("ReadTimeout: timed out")); o.fail(FetchError("HTTP 400: bad"))
    assert not o.down and o.n == 0
    o.fail(FetchError("ConnectionError: x")); o.fail(FetchError("HTTP 502"))
    assert o.down
