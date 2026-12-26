"""PSE – publiczne API raportów (api.raporty.pse.pl), Polska (D-20261226-1). Źródło: Polskie Sieci Elektroenergetyczne S.A.

data/pl/pse/plan.csv         plan pracy systemu na kolejne dni (pk5l-wp): zapotrzebowanie, wiatr, PV, wymiana, rezerwa – kolejne dni
data/pl/pse/plan_runs.csv    sumy dobowe planu z kolejnych pobrań (zmiana prognozy PSE)
data/pl/pse/units.json       zgłoszone niedostępności jednostek (unav-pk5l): trwające i przyszłe
data/pl/pse/h-RRRR-MM.csv.gz godzinowo: cena niezbilansowania (cen, PLN/MWh), stan zakontraktowania (sk, MW), redukcje wiatru i PV (MW)
data/pl/pse/co2.csv          referencyjna cena uprawnień CO₂ (rcco2, EUR/t)
"""
from __future__ import annotations

import datetime as dt
import json
import time

import pandas as pd
import requests

from . import store

BASE = "https://api.raporty.pse.pl/api"
FOLDER = store.DATA / "pl" / "pse"
START = "2024-06-14"          # od tego dnia API ma dane (nowe zasady rynku bilansującego)
RECENT_DAYS = 7
PLAN_DAYS = 10
PLAN = {"grid_demand_fcst": "load", "fcst_wi_tot_gen": "wind", "fcst_pv_tot_gen": "solar", "planned_exchange": "exchange",
        "surplus_cap_avail_tso": "surplus", "req_pow_res": "reserve", "avail_cap_gen_units_stor_prov": "avail",
        "sum_unav_oper_cond": "unavailable"}


def get(ep: str, flt: str, pages: int = 60, timeout=(15, 90)) -> list[dict]:
    url, params, out = f"{BASE}/{ep}", {"$filter": flt, "$first": 20000}, []
    for _ in range(pages):
        last = None
        for attempt in range(4):
            try:
                r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "energy-mix-tracker (GitHub Actions)"})
                if r.status_code == 200:
                    break
                last = f"HTTP {r.status_code}"
            except requests.RequestException as e:
                last = type(e).__name__
            time.sleep(5 * (attempt + 1))
        else:
            raise RuntimeError(f"PSE {ep}: {last}")
        js = r.json()
        out += js.get("value", [])
        url, params = js.get("nextLink"), None
        if not url:
            break
    return out


def _utc(df: pd.DataFrame, end_labelled_min: int) -> pd.DatetimeIndex:
    """Znacznik końca okresu (dtime_utc) → początek okresu, UTC."""
    return pd.to_datetime(df["dtime_utc"], utc=True, format="mixed") - pd.Timedelta(minutes=end_labelled_min)


def update_plan(log: list, today: dt.date, fetch=get, now: pd.Timestamp | None = None) -> bool:
    b = today + dt.timedelta(days=PLAN_DAYS)
    d = pd.DataFrame(fetch("pk5l-wp", f"business_date ge '{today}' and business_date le '{b}'"))
    if d.empty:
        log.append("PSE: plan pk5l-wp pusty")
        return False
    d = d.sort_values("publication_ts_utc").drop_duplicates("plan_dtime_utc", keep="last")
    d["utc"] = (pd.to_datetime(d.plan_dtime_utc, utc=True, format="mixed") - pd.Timedelta(hours=1)).dt.strftime("%Y-%m-%dT%H:%MZ")
    cols = [c for c in PLAN if c in d]
    o = d.set_index("utc")[["business_date", "publication_ts_utc"] + cols].rename(columns=PLAN).sort_index()
    o = o.rename(columns={"business_date": "date", "publication_ts_utc": "published"})
    FOLDER.mkdir(parents=True, exist_ok=True)
    o.to_csv(FOLDER / "plan.csv", float_format="%.10g")
    now = now or pd.Timestamp.now(tz="UTC")
    g = o.groupby("date")
    r = (g[["load", "wind", "solar", "exchange"]].sum() / 1000).round(2)
    r["surplus_min"] = (g["surplus"].min() - 0).round(0)
    r = r[g.size() >= 23].reset_index()
    r.insert(0, "issued", now.strftime("%Y-%m-%dT%H:%MZ"))
    p = FOLDER / "plan_runs.csv"
    if p.exists():
        r = pd.concat([pd.read_csv(p), r])
    r[r.issued >= (now - pd.Timedelta(days=45)).strftime("%Y-%m-%dT%H:%MZ")].to_csv(p, index=False)
    return True


def update_units(log: list, today: dt.date, fetch=get) -> bool:
    b = today + dt.timedelta(days=PLAN_DAYS + 20)
    rows = fetch("unav-pk5l", f"business_date ge '{today}' and business_date le '{b}'")
    best: dict[tuple, dict] = {}
    for r in rows:
        if r.get("state") not in (None, "AK"):
            continue
        k = (r["unit_code"], r["start_dtime_utc"][:16], r["end_dtime_utc"][:16])
        if k not in best or r["snd_dtime_utc"] > best[k]["snd_dtime_utc"]:
            best[k] = r
    out = [{"unit": r["unit_code"], "plant": r["power_plant"], "start": r["start_dtime_utc"][:16], "end": r["end_dtime_utc"][:16],
            "reason": r.get("reason"), "type": r.get("type"), "direction": r.get("direction"), "sent": r["snd_dtime_utc"][:16]}
           for r in best.values()]
    out.sort(key=lambda r: (r["start"], r["unit"]))
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / "units.json").write_text(json.dumps({"updated": today.isoformat(), "rows": out}, ensure_ascii=False, indent=0), encoding="utf-8")
    return True


def update_balance(log: list, a: dt.date, b: dt.date, fetch=get) -> int:
    """Miesiące z [a, b]: cena niezbilansowania, zakontraktowanie, redukcje OZE → średnie godzinowe."""
    n = 0
    m = pd.Period(a, "M")
    while m <= pd.Period(b, "M"):
        x, y = max(a, m.start_time.date()), min(b, m.end_time.date())
        flt = f"business_date ge '{x}' and business_date le '{y}'"
        cols = {}
        for ep, names in (("crb-rozl", {"cen_cost": "cen"}), ("sk", {"sk_cost": "sk"}),
                          ("poze-redoze", {"wi_red_balance": "wi_rb", "wi_red_network": "wi_rn", "pv_red_balance": "pv_rb", "pv_red_network": "pv_rn"})):
            try:
                d = pd.DataFrame(fetch(ep, flt))
            except Exception as e:
                log.append(f"{e} ({x}..{y})"[:200])
                continue
            if d.empty:
                continue
            d = d.sort_values("publication_ts_utc").drop_duplicates("dtime_utc", keep="last")
            d.index = pd.DatetimeIndex(_utc(d, 15))
            for c, k in names.items():
                if c in d:
                    v = pd.to_numeric(d[c], errors="coerce")
                    if ep == "poze-redoze":
                        v = v.fillna(0)
                    cols[k] = v.resample("1h").mean()
        if cols:
            new = pd.DataFrame(cols).round(2)
            for mm, g in new.groupby(new.index.strftime("%Y-%m")):
                p = FOLDER / f"h-{mm}.csv.gz"
                p.parent.mkdir(parents=True, exist_ok=True)
                if p.exists():
                    g = g.combine_first(_read(p))
                g = g.sort_index()
                g.index = g.index.strftime("%Y-%m-%dT%H:%MZ")
                g.index.name = "utc"
                g.to_csv(p, float_format="%.10g", compression={"method": "gzip", "mtime": 0})
                n += 1
        m += 1
    return n


def update_co2(log: list, a: dt.date, fetch=get) -> bool:
    d = pd.DataFrame(fetch("rcco2", f"business_date ge '{a}'"))
    if d.empty:
        return False
    s = d.set_index("business_date").rcco2_eur.astype(float)
    p = FOLDER / "co2.csv"
    if p.exists():
        s = s.combine_first(pd.read_csv(p, index_col=0).iloc[:, 0])
    p.parent.mkdir(parents=True, exist_ok=True)
    s.sort_index().rename("eur").rename_axis("date").to_csv(p)
    return True


def _read(p) -> pd.DataFrame:
    df = pd.read_csv(p, index_col="utc")
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def read_balance() -> pd.DataFrame:
    fs = sorted(FOLDER.glob("h-*.csv.gz"))
    return pd.concat([_read(f) for f in fs]).sort_index() if fs else pd.DataFrame()


def update(log: list, since: str | None = None, today: dt.date | None = None) -> dict:
    today = today or pd.Timestamp.now(tz="Europe/Warsaw").date()
    a = dt.date.fromisoformat(since) if since else today - dt.timedelta(days=RECENT_DAYS)
    res = {}
    for name, fn in (("plan", lambda: update_plan(log, today)), ("units", lambda: update_units(log, today)),
                     ("balance", lambda: update_balance(log, a, today)), ("co2", lambda: update_co2(log, a))):
        try:
            res[name] = fn()
        except Exception as e:
            log.append(f"PSE {name}: {type(e).__name__}: {str(e)[:160]}")
    return res
