"""B-20261230-1/2/3: wiatr i słońce z prognozy operatora, doby pobrane częściowo, kolejność i log zapasu ENTSO-E."""
import pandas as pd

from mixtracker import entsoe, store
from tests.test_b20261225 import CC, Fake, _seed
from tests.test_entsoe import _doc, _flat, _ts
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)

S = {"min_day_coverage": 0.8}


class NoWind(Fake):
    """Niemcy bez wiatru w ostatniej dobie; prognoza A69 dostępna."""
    wind_ok = False

    def get(self, p):
        if p["documentType"] == "A65":
            return super().get(p)
        a, b = (pd.to_datetime(p[k], format="%Y%m%d%H%M", utc=True) for k in ("periodStart", "periodEnd"))
        if p["documentType"] == "A69":
            assert p["processType"] == "A01" and "83F" in p["in_Domain"]        # pytany tylko kraj z dziurą
            return _doc(_ts(*_flat(a, b, 900, 60), "PT60M", psr="B19"))
        full = self.wind_ok or "83F" not in p["in_Domain"]
        w = _flat(a, b if full else b - pd.Timedelta(hours=26), 1000, 60)
        return _doc(_ts(*_flat(a, b, 1000, 60), "PT60M", psr="B04"), _ts(*w, "PT60M", psr="B19"))


def _windy(last):
    _seed(last)
    for c in CC:
        df = store.read_daily(c["code"])
        df["wind_onshore"], df["load"] = 24000.0, 24000.0
        store.write_daily(c["code"], df)


def test_missing_wind_from_forecast_then_replaced(tmp_store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _windy(4)
    log, f = [], NoWind()
    entsoe.fill_gaps(S, log, client=f)
    y = store.read_daily("PL").index[-1]
    de, eu, st = store.read_daily("DE"), store.read_daily("EU"), store.read_state()
    assert 900 * 23 <= de.at[y, "wind_onshore"] <= 900 * 25 and y in eu.index
    assert st["DE"]["szac_dni"] == {f"{y:%Y-%m-%d}": ["wind_onshore"]} and any("szacunek" in x and "DE" in x for x in log)
    f.wind_ok = True
    entsoe.fill_gaps(S, log, client=f)
    assert store.read_daily("DE").at[y, "wind_onshore"] >= 1000 * 23 and "szac_dni" not in store.read_state()["DE"]


def test_partial_day_completed(tmp_store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(1)
    y = store.read_daily("PL").index[-1]
    d = y - pd.Timedelta(days=1)
    for c in ("PL", "EU"):
        df = store.read_daily(c)
        df = df[df.index <= d]
        df.loc[d, "cov"] = 0.885
        store.write_daily(c, df)
    entsoe.fill_gaps(S, [], client=Fake())
    pl, eu = store.read_daily("PL"), store.read_daily("EU")
    assert pl.at[d, "cov"] == 1 and pl.at[d, "gas"] >= 23000 and eu.at[d, "cov"] == 1 and y in eu.index
    assert store.read_daily("DE").at[d, "gas"] == 5.0                       # pełna doba bez zmian


def test_partial_eu_day_stays_when_country_incomplete(tmp_store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(1)
    d = store.read_daily("PL").index[-1] - pd.Timedelta(days=1)
    for c in ("PL", "EU"):
        df = store.read_daily(c)
        df = df[df.index <= d]
        df.loc[d, "cov"] = 0.885
        store.write_daily(c, df)
    entsoe.fill_gaps(S, [], client=Fake(fail=(entsoe.ZAPAS["PL"],)))
    assert store.read_daily("EU").at[d, "cov"] == 0.885


def test_interrupted_fallback_is_logged_and_queue_rotates(tmp_store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    monkeypatch.setattr("mixtracker.prices.load_zones", lambda *a: {})       # B-20270101-3: bez zapytań o ceny
    _seed(4)
    f = Fake()
    entsoe.fill_gaps(S, [], client=f)
    assert [x for i, x in enumerate(f.calls) if x not in f.calls[:i]] == [entsoe.ZAPAS["PL"], entsoe.ZAPAS["DE"]]
    df = store.read_daily("DE")
    store.write_daily("DE", df[df.index < df.index[-1]])          # DE bez wczoraj – pierwsze w kolejce
    f, log = Fake(), []
    entsoe.fill_gaps(S, log, client=f)
    assert f.calls[0] == entsoe.ZAPAS["DE"]
    log, clock = [], iter([0.0, 0.0] + [1e6] * 50)
    monkeypatch.setattr(entsoe.time, "monotonic", lambda: next(clock))
    entsoe.fill_gaps(S, log, client=Fake())
    assert any("przerwany" in x and "PL" in x and "DE" in x for x in log)
