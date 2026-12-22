"""B-20261205-2: przerwa w danych GB, za którą źródło już daje nowsze doby – linia w logu zamiast ciszy."""
import pandas as pd

from mixtracker import elexon


def _df(covs):
    idx = pd.date_range("2026-11-24", periods=len(covs))
    return pd.DataFrame({"cov": covs, "gas": 1.0}, index=idx)


def test_gap_note_when_source_resumes():
    d = _df([1, 1, 1, 0.542, 0, 0, 0, 0, 0, 0, 0.604])     # 24.11–4.12.2026 jak w data/daily/GB.csv
    msg = elexon.gap_note(d, 0.8)
    assert msg and "6 dób bez danych (28.11–03.12)" in msg and "od 04.12" in msg and "26.11" in msg


def test_gap_note_quiet_without_newer_data_or_gap():
    assert elexon.gap_note(_df([1, 1, 0, 0]), 0.8) is None          # przerwa na końcu – jeszcze czekamy
    assert elexon.gap_note(_df([1, 1, 0.9, 1]), 0.8) is None        # bez przerwy
    assert elexon.gap_note(_df([]), 0.8) is None


def test_gap_note_without_any_full_day():
    msg = elexon.gap_note(_df([0, 0, 0.5]), 0.8)
    assert msg and msg.startswith("GB: Elexon – 2 doby") and "ostatnia pełna" not in msg
