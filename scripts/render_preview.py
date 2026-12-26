"""Buduje podgląd dashboardu (fragment HTML bez szkieletu <html>, do publikacji jako artefakt)
z danych zapisanych w repozytorium i wypisuje krótkie podsumowanie dnia.

python scripts/render_preview.py <folder_wyjściowy>
Wynik: <folder>/miks-energii.html oraz <folder>/brief.json
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mixtracker import build, eurostat, store, trader  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent


def _git(*args) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60, check=True).stdout
    except Exception:
        return None


def _run_info() -> dict:
    """Który przebieg dał dane: ostatni commit „Dane z …” (poranny albo „(popołudnie)”)."""
    log = _git("log", "-40", "--format=%H%x09%ci%x09%s") or ""
    rows = [ln.split("\t", 2) for ln in log.splitlines() if ln.count("\t") == 2]
    data = [r for r in rows if r[2].startswith("Dane z ")]
    if not data:
        return {}
    h, when, subj = data[0]
    return {"commit": subj, "czas": when, "przebieg": "popołudniowy" if "(popołudnie)" in subj else "poranny"}


def _pl(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def ready_sentences(brief: dict, today: dt.date) -> dict:
    """B-20261225-2: gotowe zdania z jednostką i datą – wiadomość cytuje je zamiast przeliczać liczby samodzielnie."""
    out = {}
    z = brief.get("UE_load") or {}
    if z.get("biezacy") and z.get("rok_temu"):
        out["zuzycie"] = (f'Zużycie prądu w UE-27 w {brief.get("tydzien")}: {_pl(z["biezacy"] / 1000)} TWh '
                          f'({_pl(100 * (z["biezacy"] / z["rok_temu"] - 1)).replace("-", "−")}% r/r).')
    d = brief.get("ceny_dzien")
    want = brief.get("ceny_oczekiwany_dzien") or today.isoformat()
    if d and d < want:
        out["ceny"] = (f"Cen day-ahead na {want[8:10]}.{want[5:7]} w danych europejskich jeszcze nie ma; najnowsze są z "
                       f"{d[8:10]}.{d[5:7]}.")
    ref = brief.get("dane_do")
    if ref and (today - dt.date.fromisoformat(ref)).days > 2:
        n = (today - dt.date.fromisoformat(ref)).days
        out["stare_dane"] = f"Uwaga: produkcja i zużycie kończą się na {ref[8:10]}.{ref[5:7]} ({n} dni temu)."
    return out


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    settings = store.load_settings()
    es = pd.read_csv(eurostat.OUT) if eurostat.OUT.exists() else None
    payload = build.build(settings, es, {"requests": 0, "log": []})
    tmp = out / "_render"
    build.render(payload, tmp, fragment=True)
    (out / "miks-energii.html").write_text((tmp / "index.html").read_text(encoding="utf-8"), encoding="utf-8")

    m = payload["meta"]
    brief = {"dane_do": m["ref"], "wygenerowano": m["generated"], "tydzien": m["periods"]["week"]["label"]}
    run = _run_info()
    if run:
        brief["przebieg"] = run["przebieg"]
        brief["commit_danych"] = f'{run["commit"]} ({run["czas"]})'
        # po południu odświeżane są tylko ceny day-ahead (prognozy zostają z rana)
    eu = payload["summary"].get("EU", {}).get("week", {})
    for k in ("load", "gen_total", "share_renewable", "intensity"):
        if k in eu:
            brief["UE_" + k] = {"biezacy": eu[k][0], "poprz_tydzien": eu[k][1], "rok_temu": eu[k][2], "sr_5_lat": eu[k][3]}
    # B-20261026-2: każda pozycja z nazwą okresu (np. „wrz 2026” – ostatni pełny miesiąc, nie bieżący stan)
    _per = (payload.get("meta") or {}).get("periods") or {}
    brief["najwieksze_zmiany"] = [{**it, "okres": (_per.get(it.get("period")) or {}).get("short")}
                                  for it in payload.get("movers", [])[:5]]
    pm = payload.get("price_map") or {}
    if pm.get("dates"):
        i = len(pm["dates"]) - 1
        vals = {c: v["avg"][i] for c, v in pm["countries"].items() if v.get("avg") and v["avg"][i] is not None}
        brief["ceny_dzien"] = pm["dates"][i]
        brief["ceny_eur_mwh"] = dict(sorted(vals.items(), key=lambda kv: -kv[1]))
        # B-20261025-2: po południu oczekujemy cen na jutro – gdy jutra nie ma w żadnej strefie, brakuje wszystkich
        want = (dt.date.today() + dt.timedelta(days=1)).isoformat() if brief.get("przebieg") == "popołudniowy" else None
        brief["ceny_oczekiwany_dzien"] = want
        brief["ceny_jutro"] = (pm["dates"][i] == want) if want else None
        if want and pm["dates"][i] < want:
            brief["ceny_brak"] = sorted(c for c, v in pm["countries"].items() if v.get("avg"))
        else:
            # kraje, które mają ceny z poprzednich dni, ale nie na ten dzień (aukcja jeszcze nie w Energy-Charts)
            brief["ceny_brak"] = sorted(c for c, v in pm["countries"].items()
                                        if v.get("avg") and v["avg"][i] is None and any(x is not None for x in v["avg"][:i]))
    wt = payload.get("wind_tab") or {}
    if wt.get("countries"):
        def w(code):
            c = wt["countries"].get(code)
            if not c:
                return None
            tot = sum(v for v in c["wind"] if v is not None)
            avg = sum(v for v in (c.get("avg") or []) if v is not None)
            return {"dni": c["days"], "gwh": c["wind"], "vs_norma_proc": c.get("anom"),
                    "7_dni_vs_norma_proc": round(100 * (tot / avg - 1), 1) if avg else None}
        brief["wiatr_UE"] = w("EU")
        brief["wiatr_PL"] = w("PL")
        brief["wiatr_prognoza_wydana"] = wt.get("issued")
    gb = payload.get("control", {}).get("GB", {})
    brief["kontrola"] = {k: v for k, v in payload.get("control", {}).items() if v.get("error") or v.get("break") or v.get("partial_last")
                         or str(v.get("load", "")).startswith("BRAK")
                         or (v.get("partial14") or 0) >= 7   # B-20261103-3: stale niepełne doby (np. IE, UK)
                         or 0 < (v.get("load_gaps14") or 0) < 14}   # B-20261105-2: luki samego zużycia (np. DK)
    # B-20261109-1: kraje bez dób w 14 dniach – do porannej wiadomości (zadanie 5:40, punkt (e))
    brief["brak_dob"] = {k: {"dni": v["missing14"], "ostatnia_pelna": v.get("last")}
                         for k, v in payload.get("control", {}).items() if (v.get("missing14") or 0) >= 2}
    brief["GB_ostatni_dzien"] = gb.get("last")
    sw = {}
    for name in ("meta.json", "meta_extra.json"):
        p = store.DATA / "shared_weather" / name
        if p.exists():
            mm = json.loads(p.read_text(encoding="utf-8"))
            prev = (mm.get("coverage") or {}).get("prev") or {}
            sw[name] = {"updated": mm.get("updated"), "errors": mm.get("errors", []), "pending": mm.get("pending", {}),
                        "prev_punkty_do_konca": f'{prev.get("points_to_end")}/{prev.get("points")}' if prev else None}
            # U-20261114: punkty próbne EX_ osobno – ich zaległości i błędy nie są błędem wspólnej bazy pogody
            tr = mm.get("trial")
            if tr:
                tc = tr.get("coverage") or {}
                sw[name]["punkty_probne"] = {
                    "punkty": tr.get("points"), "bledy": tr.get("errors", []), "zaleglosci": tr.get("pending", {}),
                    **{f"{k}_do_konca": f'{v.get("points_to_end")}/{v.get("points")}' for k, v in tc.items()}}
    brief["pogoda_wspolna"] = sw
    # U-20261114-3: pogoda do prognoz Miksu (krok „power” Wspólnej pogody); brak albo stary plik = prognozy
    # policzone z własnego zapytania do Open-Meteo (wyjście awaryjne), nie błąd
    pm = store.DATA / "shared_weather" / "power_meta.json"
    if pm.exists():
        try:
            m = json.loads(pm.read_text(encoding="utf-8"))
            brief["pogoda_do_prognoz"] = {"wydanie": m.get("issued"), "kraje": m.get("countries"), "bez": m.get("missing", [])}
        except Exception:
            pass
    brief["zdania"] = ready_sentences(brief, dt.date.today())
    # D-20261226-1: skrót polskiego rynku (zakładka „Dziś”)
    brief["polska"] = trader.brief(payload.get("pl") or {})
    if brief["polska"].get("zdania"):
        brief["zdania"]["polska"] = " ".join(brief["polska"]["zdania"])
    (out / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(brief, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("preview"))
