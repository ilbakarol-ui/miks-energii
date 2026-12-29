"""B-20261225-1/2/3: doby z ENTSO-E zamiast Energy-Charts, gotowe zdania w brief.json, pasek starych danych."""
import datetime as dt

import pandas as pd

from mixtracker import entsoe, store
from tests.test_entsoe import _day_utc, _doc, _flat, _ts
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)

CC = [{"code": "EU", "tz": "Europe/Brussels", "group": "agregat", "ec": "eu"},
      {"code": "PL", "tz": "Europe/Warsaw", "group": "UE", "ec": "pl"},
      {"code": "DE", "tz": "Europe/Berlin", "group": "UE", "ec": "de"}]


class Fake:
    def __init__(self, fail=()):
        self.fail, self.calls = fail, []

    def get(self, p):
        dom = p.get("in_Domain") or p.get("outBiddingZone_Domain")
        self.calls.append(dom)
        if dom in self.fail:
            raise entsoe.EntsoeError("HTTP 503")
        a = pd.Timestamp(dt.datetime.strptime(p["periodStart"], "%Y%m%d%H%M"), tz="UTC")
        b = pd.Timestamp(dt.datetime.strptime(p["periodEnd"], "%Y%m%d%H%M"), tz="UTC")
        pts, s, e = _flat(a, b, 1000, 60)
        if p["documentType"] == "A65":
            return _doc(_ts(pts, s, e, "PT60M", out=True))
        return _doc(_ts(pts, s, e, "PT60M", psr="B04"))


def _seed(last_days_ago):
    y = pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
    idx = pd.date_range(y - pd.Timedelta(days=20), y - pd.Timedelta(days=last_days_ago), name="date")
    for c in CC:
        df = pd.DataFrame(5.0, index=idx, columns=store.COLUMNS)
        df["cov"] = 1.0
        df[["wind_onshore", "wind_offshore", "solar"]] = 0.0      # Fake nie zwraca wiatru ani słońca (B-20261229-1)
        store.write_daily(c["code"], df)


def test_fill_gaps_and_eu_sum(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    log = []
    res = entsoe.fill_gaps({"min_day_coverage": 0.8}, log, client=Fake())
    assert res["PL"] == res["DE"] >= 2 and res["EU"] == res["PL"]
    pl, eu = store.read_daily("PL"), store.read_daily("EU")
    d = pl.index[-1]
    h = (pd.Timestamp(d.date() + dt.timedelta(days=1), tz="Europe/Warsaw") - pd.Timestamp(d.date(), tz="Europe/Warsaw")) / pd.Timedelta(hours=1)
    mwh = 1000 * h                              # doba zmiany czasu ma 23 albo 25 godzin
    assert pl.at[d, "gas"] == mwh and pl.at[d, "load"] == mwh and eu.at[d, "gas"] == 2 * mwh
    assert pl.iloc[0]["gas"] == 5.0 and "Zastępczo z ENTSO-E" in log[-1]
    st = store.read_state()                     # komplet danych i brak dób zastępczych – żadnych zapytań
    for v in st.values():
        v.pop("zapas_dni", None)
    store.write_state(st)
    f = Fake()
    assert entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=f) == {} and f.calls == []


def test_fill_gaps_country_missing_no_eu(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    log = []
    res = entsoe.fill_gaps({"min_day_coverage": 0.8}, log, client=Fake(fail=("10Y1001A1001A83F",)))
    assert "PL" in res and "DE" not in res and "EU" not in res and any("DE: zapas ENTSO-E" in x for x in log)


def test_ready_sentences():
    from scripts.render_preview import ready_sentences
    b = {"dane_do": "2026-12-22", "tydzien": "tydz. 51/2026", "ceny_dzien": "2026-12-24",
         "UE_load": {"biezacy": 55694, "rok_temu": 52827}}
    z = ready_sentences(b, dt.date(2026, 12, 25))
    assert "55,7 TWh (5,4% r/r)" in z["zuzycie"]
    assert z["ceny"].startswith("Cen day-ahead na 25.12 w danych europejskich jeszcze nie ma") and "z 24.12" in z["ceny"]
    assert "22.12 (3 dni temu)" in z["stare_dane"]
    b.update(dane_do="2026-12-24", ceny_dzien="2026-12-25")
    assert set(ready_sentences(b, dt.date(2026, 12, 25))) == {"zuzycie"}


def test_energycharts_replaces_fallback_days(tmp_store, monkeypatch):
    """Po powrocie Energy-Charts doba zastępcza ustępuje, choć pokrycie Energy-Charts jest niższe (np. IE 0,958)."""
    from mixtracker import update
    monkeypatch.setattr(store, "load_countries", lambda: CC)
    _seed(4)
    entsoe.fill_gaps({"min_day_coverage": 0.8}, [], client=Fake())
    d = store.read_state()["PL"]["zapas_dni"]
    assert d and store.read_state()["EU"]["zapas_dni"] == d

    def fake_range(client, c, zones, a, b, *x, **k):
        df = pd.DataFrame(7.0, index=pd.DatetimeIndex(pd.to_datetime(d), name="date"), columns=store.COLUMNS)
        df["cov"] = 0.958
        return df, [], True, {}
    monkeypatch.setattr(update, "fetch_range", fake_range)
    s = {**store.load_settings(), "history_years": 0}
    update.update_all(s, 1, ["PL"], client=type("C", (), {"requests_made": 0, "interval": 0})(), recent_only=True)
    assert store.read_daily("PL").at[pd.Timestamp(d[0]), "gas"] == 7.0 and "zapas_dni" not in store.read_state()["PL"]


def test_token_never_in_error(monkeypatch):
    def boom(*a, **k):
        raise entsoe.requests.ConnectionError("Max retries exceeded with url: /api?securityToken=tajny-token&x=1")
    monkeypatch.setattr(entsoe.requests, "get", boom)
    monkeypatch.setattr(entsoe.time, "sleep", lambda s: None)
    try:
        entsoe.Client("tajny-token", retries=2).get({})
        assert False
    except entsoe.EntsoeError as e:
        assert "tajny-token" not in str(e) and "***" in str(e)
