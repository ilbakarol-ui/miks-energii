"""B-20261224-1/2: ceny na jutro z ENTSO-E, gdy Energy-Charts nie działa; krótkie próby i drugie podejście przy awarii w nocy."""
import datetime as dt

import pandas as pd
import pytest

from mixtracker import entsoe, prices, store, update
from mixtracker.energycharts import FetchError
from tests.test_pipeline import FakeClient, tmp_store  # noqa: F401 (fixture)


def _ts(start, end, step, points, seq=None, cur="EUR", curve="A03"):
    pts = "".join(f"<Point><position>{i}</position><price.amount>{v}</price.amount></Point>" for i, v in points)
    s = f"<classificationSequence_AttributeInstanceComponent.position>{seq}</classificationSequence_AttributeInstanceComponent.position>" if seq else ""
    return (f"<TimeSeries>{s}<currency_Unit.name>{cur}</currency_Unit.name><curveType>{curve}</curveType><Period><timeInterval>"
            f"<start>{start}</start><end>{end}</end></timeInterval><resolution>{step}</resolution>{pts}</Period></TimeSeries>")


def _doc(*ts):
    return '<Publication_MarketDocument xmlns="urn:x">' + "".join(ts) + "</Publication_MarketDocument>"


def test_parse_prices_a03_first_auction_eur_only():
    a, b = "2026-12-24T23:00Z", "2026-12-25T23:00Z"
    s = entsoe.parse_prices(_doc(_ts(a, b, "PT15M", [(1, 10), (3, -5), (96, 50)], seq=1),
                                 _ts(a, b, "PT60M", [(1, 999)], seq=2), _ts(a, b, "PT60M", [(1, 400)], cur="PLN")))
    assert len(s) == 96 and s.iloc[1] == 10 and s.iloc[2] == -5 and s.iloc[94] == -5 and s.iloc[95] == 50
    empty = "<Acknowledgement_MarketDocument><Reason><code>999</code><text>No matching data found</text></Reason></Acknowledgement_MarketDocument>"
    assert entsoe.parse_prices(empty).empty


class _Entsoe:
    def __init__(self, fail=False):
        self.n, self.fail = 0, fail

    def get(self, p):
        self.n += 1
        assert p["documentType"] == "A44" and p["in_Domain"] == p["out_Domain"]
        if self.fail:
            raise entsoe.EntsoeError("HTTP 503")
        f = lambda x: pd.Timestamp(x).strftime("%Y-%m-%dT%H:%MZ")
        a, b = pd.to_datetime(p["periodStart"], format="%Y%m%d%H%M"), pd.to_datetime(p["periodEnd"], format="%Y%m%d%H%M")
        return _doc(_ts(f(a), f(b), "PT60M", [(1, 80.0), (30, 120.0)]))


class _Down(FakeClient):
    max_retries, timeout = 4, 180.0

    def price(self, zone, start, end):
        self.requests_made += 1
        raise FetchError("HTTP 503")


def test_every_public_zone_has_eic():
    zones = {z["zone"] for zl in prices.load_zones(["cc_by"]).values() for z in zl}
    assert zones <= set(entsoe.PRICE_EIC)


def test_prices_from_entsoe_when_energycharts_down(tmp_store):
    e = _Entsoe()
    res = update.update_prices_ahead(store.load_settings(), budget_minutes=5, client=_Down(dt.date(2020, 1, 1)), retry_wait=0, entsoe_client=e)
    assert res["missing_ahead"] == [] and e.n == len(res["zones_all"]) == len(res["zones"])
    assert store.read_zone("PL")["price_avg"].iloc[-1] > 80


def test_entsoe_not_asked_when_complete_and_stops_on_errors(tmp_store):
    e = _Entsoe(fail=True)
    res = update.update_prices_ahead(store.load_settings(), budget_minutes=5, client=_Down(dt.date(2020, 1, 1)), retry_wait=0, entsoe_client=e)
    assert e.n == update.PRICE_OUTAGE_ZONES and len(res["missing_ahead"]) == len(res["zones_all"])
    e = _Entsoe()
    update.update_prices_ahead(store.load_settings(), budget_minutes=5, client=FakeClient(dt.date(2020, 1, 1)), retry_wait=0, entsoe_client=e)
    assert e.n == 0


class _Flaky(FakeClient):
    """Pierwsze zapytanie o każdy kraj kończy się HTTP 503, drugie się udaje; zapisuje liczbę prób obowiązującą przy zapytaniu."""
    max_retries, timeout = 4, 180.0

    def __init__(self, *a, good=(), **k):
        super().__init__(*a, **k)
        self.seen, self.good = [], set(good)

    def public_power(self, country, start, end):
        first = country not in [c for c, _ in self.seen]
        self.seen.append((country, self.max_retries))
        if first and country not in self.good:
            raise FetchError("ReadTimeout: HTTPSConnectionPool(host='x', port=443): Read timed out.")
        return super().public_power(country, start, end)


def _seed(codes):
    d = pd.date_range(dt.date.today() - dt.timedelta(days=30), periods=20, name="date")
    for c in codes:
        store.write_daily(c, pd.DataFrame({"cov": 1.0, "gas": 1.0, "load": 1.0}, index=d).reindex(columns=store.read_daily(c).columns))


def test_night_outage_short_tries_and_second_pass(tmp_store):
    s = {**store.load_settings(), "history_years": 0}
    s["refetch_days_weekly"] = s["refetch_days"]                      # w poniedziałek też jedno zapytanie na kraj
    codes = ["AT", "BE", "BG", "CZ", "DE"]
    _seed(codes)
    c = _Flaky(dt.date(2020, 1, 1), good={"de"})
    res = update.update_all(s, budget_minutes=5, only=codes, client=c)
    first = c.seen[:5]
    assert [n for _, n in first] == [4, 4, 1, 1, 1], c.seen           # po 2 błędach jedna próba
    assert c.max_retries == 4 and c.timeout == 180.0
    assert not any("bez świeżych danych" in m for m in res["log"]), res["log"]
    for code in codes:
        assert (dt.date.today() - store.read_daily(code).index.max().date()).days <= 1, code


def test_countries_without_data_are_listed(tmp_store):
    class Dead(_Flaky):
        def public_power(self, country, start, end):
            raise FetchError("HTTP 503")
    _seed(["AT", "BE", "PL"])
    res = update.update_all({**store.load_settings(), "history_years": 0}, budget_minutes=5, only=["AT", "BE", "PL"], client=Dead(dt.date(2020, 1, 1)))
    assert any("bez świeżych danych" in m and "AT, BE, PL" in m for m in res["log"]), res["log"]
