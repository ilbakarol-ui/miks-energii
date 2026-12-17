"""B-20261206-2: przerwa GB w środku okna 14 dni (po niej już pełne doby) – linia w logu i zakres w podsumowaniu."""
import pandas as pd

from mixtracker import elexon, run_daily


def _df(covs, start="2026-11-24"):
    idx = pd.date_range(start, periods=len(covs))
    return pd.DataFrame({"cov": covs, "gas": 1.0}, index=idx)


def test_gap_note_after_full_day():
    d = _df([1, 1, 1, 0.542, 0, 0, 0, 0, 0, 0, 0.604, 0.938])   # 24.11–5.12.2026 jak w data/daily/GB.csv (bf7b81d)
    msg = elexon.gap_note(d, 0.8)
    assert msg and "6 dób bez danych (28.11–03.12)" in msg and "od 04.12" in msg and "przed przerwą 26.11" in msg


def test_gap_note_outside_window_is_quiet():
    d = _df([1, 0, 0] + [1] * 50)          # B-20261216-3: okno 45 dni (wcześniej 14)
    assert elexon.gap_note(d, 0.8) is None
    assert elexon.gap_note(_df([1, 0, 0] + [1] * 20), 0.8)   # przerwa sprzed 3 tygodni – nadal zgłaszana


def test_summary_line_with_gap_range():
    payload = {"control": {"GB": {"missing14": 6, "last": "2026-12-05", "gap_from": "2026-11-28", "gap_to": "2026-12-03"}}}
    line = next(x for x in run_daily._partial_lines(payload) if x.startswith("Brak dób"))
    assert "GB 6 (przerwa 28.11–03.12, ostatnia pełna doba 2026-12-05)" in line, line
    payload = {"control": {"DK": {"missing14": 3, "last": "2026-11-04", "gap_from": "2026-11-05", "gap_to": "2026-11-07"}}}
    line = next(x for x in run_daily._partial_lines(payload) if x.startswith("Brak dób"))
    assert "DK 3 (ostatnia pełna doba 2026-11-04)" in line, line   # przerwa na końcu – bez zakresu, jak dotąd
