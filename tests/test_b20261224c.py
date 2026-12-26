"""B-20261224-3: popołudnie dociąga tylko kraje bez wczorajszej doby, bez historii i bez zmiany flag historii."""
import datetime as dt

from mixtracker import store, update
from tests.test_b20261224 import _seed
from tests.test_pipeline import FakeClient, tmp_store  # noqa: F401 (fixture)


def test_late_countries_refetched(tmp_store):
    _seed(["AT", "PL"])
    c = FakeClient(dt.date(2020, 1, 1))
    s = store.load_settings()
    update.update_all(s, 5, ["PL"], client=c, recent_only=True)
    assert update.late_countries() == ["AT"]
    n = c.requests_made
    update.update_all(s, 5, update.late_countries(), client=c, recent_only=True)
    assert update.late_countries() == [] and c.requests_made - n == 2          # produkcja i cena, bez historii
    assert "history_complete" not in store.read_state()["AT"]
