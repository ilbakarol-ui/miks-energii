"""Poprawki z przeglądów 19–21.12.2026: ceny na dziś w podsumowaniu nocnym (B-20261219-3), odmiana dób (B-20261220-3)."""
import datetime as dt

from mixtracker import run_daily, store
from mixtracker.plfmt import doby


def test_doby():
    assert [doby(n) for n in (0, 1, 2, 4, 5, 12, 22)] == ["0 dób", "1 doba", "2 doby", "4 doby", "5 dób", "12 dób", "22 doby"]


def test_today_prices_line(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PRICES", tmp_path)
    day = dt.date(2026, 12, 19)
    assert run_daily._today_prices_line(day) == ""
    head = "date,price_avg,price_min,price_max,price_neg_h\n"
    (tmp_path / "PL.csv").write_text(head + "2026-12-19,100,90,110,0\n2026-12-20,100,90,110,0\n")
    assert run_daily._today_prices_line(day) == "Ceny na dziś (2026-12-19): 1 z 1 stref"
    (tmp_path / "NL.csv").write_text(head + "2026-12-18,100,90,110,0\n2026-12-19,,,,\n2026-12-20,100,90,110,0\n")
    (tmp_path / "HU.csv").write_text(head + "2026-12-18,100,90,110,0\n2026-12-20,100,90,110,0\n")
    assert run_daily._today_prices_line(day) == "Ceny na dziś (2026-12-19): 1 z 3 stref; brak: HU, NL"


def test_night_summary_has_prices_line_and_afternoon_not(monkeypatch):
    monkeypatch.setattr(run_daily, "_today_prices_line", lambda: "Ceny na dziś: X")
    p = {"meta": {"ref": "2026-12-18"}, "summary": {}, "movers": []}
    assert "Ceny na dziś: X" in run_daily.summary_md(p, {"requests": 1})
    assert "Ceny na dziś: X" not in run_daily.summary_md(p, {"zones": [], "requests": 1})
