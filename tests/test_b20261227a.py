"""B-20261227-1: gdy Energy-Charts nie odpowiada, noc kończy pytanie po kilku krajach i nie wchodzi w historię."""
import datetime as dt

from mixtracker import store, update
from mixtracker.energycharts import FetchError
from tests.test_b20261224 import _Flaky, _seed
from tests.test_pipeline import tmp_store  # noqa: F401 (fixture)

CODES = ["AT", "BE", "BG", "CZ", "DE", "ES", "FI", "FR", "GR"]


def test_night_stops_after_outage(tmp_store):
    class Dead(_Flaky):
        def public_power(self, country, start, end):
            self.seen.append((country, self.max_retries))
            raise FetchError("ReadTimeout: HTTPSConnectionPool(host='x', port=443): Read timed out.")
    _seed(CODES)
    s = store.load_settings()
    s["refetch_days_weekly"] = s["refetch_days"]
    c = Dead(dt.date(2020, 1, 1))
    res = update.update_all(s, budget_minutes=5, only=CODES, client=c)      # pełna historia: bez przerwania pytałby dalej
    assert len(c.seen) == update.OUTAGE_STOP + 1, c.seen                    # 5 krajów i jedna próba w drugiej rundzie
    assert "nie odpowiada" in res["log"][0] and c.max_retries == 4


def test_second_round_recovers(tmp_store):
    _seed(CODES)
    s = {**store.load_settings(), "history_years": 0}
    s["refetch_days_weekly"] = s["refetch_days"]
    c = _Flaky(dt.date(2020, 1, 1), good={"es", "fi", "fr", "gr"})
    res = update.update_all(s, budget_minutes=5, only=CODES, client=c)      # 5 porażek, potem źródło wraca
    assert not any("bez świeżych danych" in m for m in res["log"]), res["log"]
