import datetime as dt

from mixtracker import run_daily


def _write(tmp_path, text):
    p = tmp_path / "podsumowanie_popoludnie.md"
    p.write_text(text, encoding="utf-8")
    return p


HEAD = "## Ceny day-ahead – stan po pełnym przebiegu 2026-12-11 14:29 UTC\n\nCeny na 2026-12-12: 15 z 15 stref\n"


def test_stale_note_added_after_two_days(tmp_path):
    p = _write(tmp_path, HEAD)
    assert run_daily.mark_stale_afternoon_note(tmp_path, dt.date(2026, 12, 13))
    t = p.read_text(encoding="utf-8")
    assert t.startswith("> Nieaktualne: ostatni przebieg popołudniowy 11.12.2026")
    assert HEAD in t
    # drugi raz bez zmian (bez dublowania ostrzeżenia)
    assert not run_daily.mark_stale_afternoon_note(tmp_path, dt.date(2026, 12, 13))


def test_fresh_note_untouched(tmp_path):
    p = _write(tmp_path, HEAD)
    assert not run_daily.mark_stale_afternoon_note(tmp_path, dt.date(2026, 12, 12))
    assert p.read_text(encoding="utf-8") == HEAD


def test_stale_note_removed_when_fresh_again(tmp_path):
    p = _write(tmp_path, HEAD)
    run_daily.mark_stale_afternoon_note(tmp_path, dt.date(2026, 12, 14))
    assert run_daily.mark_stale_afternoon_note(tmp_path, dt.date(2026, 12, 12))
    assert p.read_text(encoding="utf-8") == HEAD
