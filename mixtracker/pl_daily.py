"""Codzienne odświeżenie danych rynkowych Polski (D-20261226-1) – wywoływane przez run_daily.

Noc: godziny ENTSO-E z ostatnich 10 dni, PSE, pogoda (3 modele + ERA5), niedostępność bloków, paliwa i kurs.
Popołudnie: ceny i prognozy na jutro (ENTSO-E z 3 dni), plan PSE, pogoda.
Błąd jednego źródła trafia do logu i nie zatrzymuje pozostałych.

python -m mixtracker.pl_daily [--afternoon]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time

import pandas as pd

from . import fuel, pl_market, pl_weather, pse, store
from .shared_outages import Fetcher, daily as outage_daily, fetch_zone, group_of, merge_events

OUTAGES = store.DATA / "pl" / "outages.json"
EURPLN = store.DATA / "pl" / "eurpln.csv"
AHEAD = 60
MIN_MW = 150


def spans(events: pd.DataFrame, now: pd.Timestamp, ahead_days: int = AHEAD) -> list[dict]:
    """Bloki ≥ MIN_MW niedostępne teraz albo zaczynające wyłączenie w oknie: ciągłe okresy, każdy osobno."""
    ev = events[(events.nominal_mw >= MIN_MW) & (events.end > now) & (events.start < now + pd.Timedelta(days=ahead_days))
                & (events.available_mw < events.nominal_mw * 0.9)]
    out = []
    for _, g in ev.groupby("unit_eic"):
        cur = None
        for e in g.sort_values("start").itertuples():
            if cur and e.start <= cur["end"] + pd.Timedelta(hours=2):
                cur["end"] = max(cur["end"], e.end)
                cur["avail"] = min(cur["avail"], e.available_mw)
                cur["forced"] |= e.business_type == "A54"
                continue
            cur = {"unit": e.unit_name, "psr": e.psr, "nom": e.nominal_mw, "start": e.start, "end": e.end, "avail": e.available_mw,
                   "forced": e.business_type == "A54"}
            out.append(cur)
    rows = [{"unit": str(c["unit"]), "group": {"B02": "lignite", "B05": "hard_coal"}.get(c["psr"], group_of(c["psr"])), "mw": round(float(c["nom"])),
             "out_mw": round(float(c["nom"] - c["avail"])), "start": c["start"].strftime("%Y-%m-%d"), "end": c["end"].strftime("%Y-%m-%d"),
             "now": bool(c["start"] <= now), "forced": bool(c["forced"])} for c in out]
    return sorted(rows, key=lambda x: (not x["now"], x["start"] if not x["now"] else "", -x["out_mw"]))


def update_outages(log: list, fx=None, now: pd.Timestamp | None = None) -> bool:
    now = now or pd.Timestamp.now(tz="UTC")
    fx = fx or Fetcher(os.environ["ENTSOE_TOKEN"].strip())
    a = now.normalize() - pd.Timedelta(days=30)
    rows, done, note = fetch_zone(fx, pl_market.PL, "PL", a, now.normalize() + pd.Timedelta(days=AHEAD + 1), None, now, time.monotonic() + 420)
    if note:
        log.append(f"PL niedostępności: {note}")
    if not rows or not done:
        log.append("PL niedostępności: niepełne pobranie – zostaje poprzedni plik")
        return False
    ev = merge_events(pd.DataFrame(), rows)
    for c in ("start", "end"):
        ev[c] = pd.to_datetime(ev[c], utc=True)
    ev["fuel"] = ev.psr.map({"B02": "lignite", "B05": "hard_coal", "B04": "gas"}).fillna("other")
    idx, vals = None, {}
    for f, g in ev.groupby("fuel"):
        d, _ = outage_daily(g, "PL", pl_market.TZ, a.date(), (now + pd.Timedelta(days=AHEAD)).date())
        if d.empty:
            continue
        t = d.groupby("date")[["planned_mw", "forced_mw"]].sum()
        idx = list(t.index)
        vals[f] = {"planned": [int(v) for v in t.planned_mw.round()], "forced": [int(v) for v in t.forced_mw.round()]}
    OUTAGES.parent.mkdir(parents=True, exist_ok=True)
    OUTAGES.write_text(json.dumps({"updated": now.strftime("%Y-%m-%dT%H:%MZ"), "idx": idx, "v": vals, "units": spans(ev, now)[:60]},
                                  ensure_ascii=False), encoding="utf-8")
    return True


def update_eurpln(log: list, today: dt.date) -> bool:
    old = pd.read_csv(EURPLN, index_col=0).iloc[:, 0] if EURPLN.exists() else pd.Series(dtype=float)
    a = dt.date.fromisoformat(old.index[-1]) if len(old) else dt.date(2024, 6, 10)
    s = pl_market.nbp_eur(a, today + dt.timedelta(days=1))
    s.index = s.index.strftime("%Y-%m-%d")
    s = s.combine_first(old).sort_index()
    EURPLN.parent.mkdir(parents=True, exist_ok=True)
    s.rename("eurpln").rename_axis("date").to_csv(EURPLN)
    return True


def update(log: list, afternoon: bool = False) -> dict:
    today = pd.Timestamp.now(tz=pl_market.TZ).date()
    token = bool(os.environ.get("ENTSOE_TOKEN", "").strip())
    steps = [("ENTSO-E", lambda: pl_market.update(log, (today - dt.timedelta(days=3)).isoformat() if afternoon else None)),
             ("pogoda", lambda: pl_weather.update_forecast(log))]
    if afternoon:
        steps += [("plan PSE", lambda: pse.update_plan(log, today))]
    else:
        steps += [("PSE", lambda: pse.update(log)), ("ERA5", lambda: pl_weather.update_history(log)), ("kurs NBP", lambda: update_eurpln(log, today)),
                  ("paliwa", lambda: fuel.update(log))]
        steps.append(("luki cen", lambda: pl_market.fill_price_gaps(log, (today - dt.timedelta(days=75)).isoformat())))
        if token:
            steps.append(("niedostępności", lambda: update_outages(log)))
    res = {}
    for name, fn in steps:
        t = time.time()
        try:
            res[name] = fn()
        except Exception as e:
            log.append(f"PL {name}: {type(e).__name__}: {str(e)[:160]}")
        res[f"{name}_s"] = round(time.time() - t)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--afternoon", action="store_true")
    log: list = []
    print(update(log, ap.parse_args().afternoon))
    print("\n".join(log))


if __name__ == "__main__":
    main()
