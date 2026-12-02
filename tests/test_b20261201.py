"""B-20261201-1: Wielka Brytania bez AGPT (słońce) – doba nie znika (cov 0), tylko jest luką z produkcją z FUELHH,
a błąd trafia do logu i state.json; kontrola 14 dób liczy dobę z cov 0 jako brak danych."""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from mixtracker import build, elexon, store
from tests.test_pipeline import fake_elexon, tmp_store  # noqa: F401 (fixture)


def _agpt_fails(dataset, params):
    if dataset == "AGPT":
        raise elexon.ElexonError("HTTP 400: publishDateTimeTo zbyt daleko")
    return fake_elexon(dataset, params)


def _agpt_empty(dataset, params):
    return [] if dataset == "AGPT" else fake_elexon(dataset, params)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(elexon.time, "sleep", lambda s: None)
    elexon.AGPT_ERR.clear()
    yield
    elexon.AGPT_ERR.clear()


@pytest.mark.parametrize("fake, msg", [(_agpt_fails, "HTTP 400"), (_agpt_empty, "AGPT pusty")])
def test_fetch_days_without_agpt_keeps_fuelhh(monkeypatch, fake, msg):
    monkeypatch.setattr(elexon, "_get", fake)
    d, _ = elexon.fetch_days(dt.date(2025, 11, 28), dt.date(2025, 11, 29))
    assert d.loc["2025-11-28", "gas"] == pytest.approx(11500 * 24)       # wcześniej NaN (cov 0 kasowało dobę)
    assert d.loc["2025-11-28", "nuclear"] == pytest.approx(5000 * 24)
    assert d["solar"].isna().all()
    assert (d["cov"] == elexon.NO_SOLAR_COV).all()
    assert elexon.NO_SOLAR_COV < store.load_settings()["min_day_coverage"]   # luka – nie wchodzi do sum
    assert len(elexon.AGPT_ERR) == 1 and msg in elexon.AGPT_ERR[0] and elexon.AGPT_ERR[0].startswith("2025-11-28..2025-11-29")


def test_fetch_days_with_agpt_unchanged(monkeypatch):
    monkeypatch.setattr(elexon, "_get", fake_elexon)
    d, _ = elexon.fetch_days(dt.date(2025, 11, 28), dt.date(2025, 11, 29))
    assert (d["cov"] == 1.0).all() and d.loc["2025-11-28", "solar"] == pytest.approx(1000 * 24)
    assert elexon.AGPT_ERR == []


def test_update_logs_agpt_error(tmp_store, monkeypatch):
    monkeypatch.setattr(elexon, "_get", _agpt_fails)
    settings = store.load_settings()
    settings["history_years"] = 0
    log = []
    elexon.update(settings, log, budget_minutes=5)
    lines = [x for x in log if "AGPT" in x]
    assert len(lines) == 1 and "niedostępne" in lines[0] and "HTTP 400" in lines[0]
    st = store.read_state()["GB"]
    assert "AGPT" in st["last_error"]                 # naprawa i historia (udane FUELHH) go nie kasują
    df = store.read_daily("GB")
    recent = df.loc[pd.Timestamp(dt.date.today() - dt.timedelta(days=5)):]
    assert len(recent) and (recent["cov"] > 0).all() and recent["gas"].notna().all()
    assert elexon.AGPT_ERR == []


def test_window14_counts_zero_cov_as_missing():
    idx = pd.date_range("2026-11-17", "2026-11-30")
    df = pd.DataFrame({"cov": [1.0] * 9 + [0.979, 0.542, 0.0, 0.0, 0.0], "load": np.nan}, index=idx)
    w = build.window14(df, pd.Timestamp("2026-11-30"), 0.8)
    assert w["missing14"] == 3 and w["below14"] == 4
    w2 = build.window14(df.drop(pd.Timestamp("2026-11-30")), pd.Timestamp("2026-11-30"), 0.8)
    assert w2["missing14"] == 3                        # brak wiersza – jak dotąd
