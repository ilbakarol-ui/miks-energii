"""Polska godzinowo – dane rynkowe do zakładek tradera (D-20261226-1).

Z ENTSO-E Transparency Platform (token ENTSOE_TOKEN) pobiera dla strefy PL i zapisuje w data/pl/h/RRRR-MM.csv.gz
średnie godzinowe (indeks UTC): cenę day-ahead (EUR/MWh; do 2019 r. z PLN po kursie NBP), produkcję wg źródeł,
zużycie, prognozy dnia następnego (zużycie, wiatr, słońce), przepływy na granicach i ceny stref sąsiednich.
Pliki są miesięczne, żeby codzienny zapis zmieniał tylko bieżący i poprzedni miesiąc.

python -m mixtracker.pl_market --from 2016-01-01      # historia
python -m mixtracker.pl_market                        # ostatnie 10 dni i jutro
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import time

import pandas as pd
import requests

from . import store
from .entsoe import Client, EntsoeError, PRICE_EIC, parse_prices, parse_xml, to_mw

FOLDER = store.DATA / "pl"
HOURLY = FOLDER / "h"
PL = PRICE_EIC["PL"]
TZ = "Europe/Warsaw"
START = "2016-01-01"
RECENT_DAYS = 10          # ENTSO-E poprawia produkcję i przepływy przez kilka dni
# granice: przepływ dodatni = import do Polski
BORDERS = {"de": "10YDE-VE-------2", "cz": "10YCZ-CEPS-----N", "sk": "10YSK-SEPS-----K",
           "lt": "10YLT-1001A0008Q", "se": "10Y1001A1001A47J", "ua": "10Y1001C--00003F"}
# ceny sąsiadów tylko ze stref na wolnej licencji (config/price_zones.csv, cc_by)
NEIGHBOURS = {"de": "DE-LU", "cz": "CZ", "se4": "SE4"}
DE_AT_LU = "10Y1001A1001A63L"      # wspólna strefa do 30.09.2018
FC = {"B16": "solar_fc", "B18": "wind_offshore_fc", "B19": "wind_onshore_fc"}


def _utc(d: dt.date) -> str:
    return pd.Timestamp(d).tz_localize(TZ).tz_convert("UTC").strftime("%Y%m%d%H%M")


def _hourly(s: pd.Series) -> pd.Series:
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.index = s.index.tz_convert("UTC") if s.index.tz is not None else s.index.tz_localize("UTC")
    return s.resample("1h").mean()


def chunks(a: dt.date, b: dt.date, days: int):
    """Kawałki [a, b) po najwyżej `days` dni."""
    while a < b:
        e = min(a + dt.timedelta(days=days), b)
        yield a, e
        a = e


def nbp_eur(a: dt.date, b: dt.date) -> pd.Series:
    """Średni kurs EUR/PLN NBP (tabela A), dzienny, uzupełniony na dni wolne."""
    out = {}
    for x, y in chunks(a - dt.timedelta(days=10), b, 360):
        r = requests.get(f"https://api.nbp.pl/api/exchangerates/rates/a/eur/{x}/{y - dt.timedelta(days=1)}/?format=json", timeout=60)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        out.update({q["effectiveDate"]: q["mid"] for q in r.json()["rates"]})
    s = pd.Series(out, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index().resample("D").ffill()


def fetch_price(client, eic: str, a: dt.date, b: dt.date, fx=None) -> pd.Series:
    q = {"documentType": "A44", "in_Domain": eic, "out_Domain": eic, "periodStart": _utc(a), "periodEnd": _utc(b)}
    txt = client.get(q)
    s = parse_prices(txt)
    pln = parse_prices(txt, "PLN")
    if len(pln):
        rate = fx if fx is not None else nbp_eur(a, b)
        day = pln.index.tz_convert(TZ).tz_localize(None).normalize()
        conv = pd.Series(pln.to_numpy() / rate.reindex(day, method="ffill").to_numpy(), index=pln.index)
        s = pd.concat([s, conv[~conv.index.isin(s.index)]]) if len(s) else conv
    return _hourly(s) if len(s) else s


def _sum(series: list[dict]) -> pd.Series | None:
    ss = [_hourly(x["series"]) for x in series]
    if not ss:
        return None
    s = ss[0]
    for x in ss[1:]:
        s = s.combine_first(x)      # kolejne okresy tego samego szeregu
    return s


FETCH_THREADS = 4         # B-20261228-2: 30 zapytań po ok. 31 s jedno po drugim = 935 s (28.12.2026)


def fetch(client, a: dt.date, b: dt.date, log: list, wide: int = 360, gen_days: int = 90) -> pd.DataFrame:
    """Doby lokalne [a, b). Błąd jednej serii nie zatrzymuje pozostałych."""
    from concurrent.futures import ThreadPoolExecutor
    parts: dict[str, list[pd.Series]] = {}
    jobs = []

    def add(name, s):
        if s is not None and len(s):
            parts.setdefault(name, []).append(s)

    def job(label, fn, days):
        jobs.append((label, fn, days))

    def work(j):               # jedna seria = jeden wątek, więc kawałki tej samej serii zostają po kolei
        label, fn, days = j
        for x, y in chunks(a, b, days):
            try:
                fn(x, y)
            except (EntsoeError, requests.RequestException, ValueError, KeyError) as e:
                log.append(f"PL godzinowo: {label} {x}..{y}: {type(e).__name__} {str(e)[:120]}")

    per = lambda x, y: {"periodStart": _utc(x), "periodEnd": _utc(y)}  # noqa: E731

    job("cena PL", lambda x, y: add("price", fetch_price(client, PL, x, y)), wide)
    for k, z in NEIGHBOURS.items():
        def nb(x, y, k=k, z=z):
            if z == "DE-LU" and x < dt.date(2018, 10, 1):
                add(f"price_{k}", fetch_price(client, DE_AT_LU, x, min(y, dt.date(2018, 10, 1))))
                x = dt.date(2018, 10, 1)
                if x >= y:
                    return
            add(f"price_{k}", fetch_price(client, PRICE_EIC[z], x, y))
        job(f"cena {z}", nb, wide)

    def gen(x, y):
        mw = to_mw(parse_xml(client.get({"documentType": "A75", "processType": "A16", "in_Domain": PL, **per(x, y)})), "generation")
        for c in mw:
            add(c, _hourly(mw[c].dropna()))
    job("produkcja", gen, gen_days)
    job("zużycie", lambda x, y: add("load", _sum(parse_xml(client.get(
        {"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": PL, **per(x, y)})))), wide)
    job("prognoza zużycia", lambda x, y: add("load_fc", _sum(parse_xml(client.get(
        {"documentType": "A65", "processType": "A01", "outBiddingZone_Domain": PL, **per(x, y)})))), wide)

    def wsf(x, y):
        by: dict[str, list] = {}
        for s in parse_xml(client.get({"documentType": "A69", "processType": "A01", "in_Domain": PL, **per(x, y)})):
            if s["psr"] in FC:
                by.setdefault(FC[s["psr"]], []).append(s)
        for k, v in by.items():
            add(k, _sum(v))
    job("prognoza wiatru i słońca", wsf, wide)

    for k, eic in BORDERS.items():
        def flow(x, y, k=k, eic=eic):
            imp = _sum(parse_xml(client.get({"documentType": "A11", "in_Domain": PL, "out_Domain": eic, **per(x, y)})))
            exp = _sum(parse_xml(client.get({"documentType": "A11", "in_Domain": eic, "out_Domain": PL, **per(x, y)})))
            if imp is None and exp is None:
                return
            i = imp if imp is not None else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
            e = exp if exp is not None else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
            add(f"flow_{k}", i.sub(e, fill_value=0))
        job(f"przepływ {k}", flow, wide)

    with ThreadPoolExecutor(FETCH_THREADS) as ex:
        list(ex.map(work, jobs))
    if not parts:
        return pd.DataFrame()
    cols = {}
    for k, v in sorted(parts.items()):           # stała kolejność kolumn mimo wątków
        s = pd.concat(v)
        cols[k] = s[~s.index.duplicated(keep="last")].sort_index()
    df = pd.DataFrame(cols).sort_index()
    df.index.name = "utc"
    return df


def read(months: int | None = None) -> pd.DataFrame:
    files = sorted(HOURLY.glob("*.csv.gz"))
    if months:
        files = files[-months:]
    if not files:
        return pd.DataFrame()
    df = pd.concat([pd.read_csv(f, parse_dates=["utc"], index_col="utc") for f in files]).sort_index()
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def write(new: pd.DataFrame) -> int:
    """Dokłada nowe wartości do plików miesięcznych (puste nowe nie kasują starych). Zwraca liczbę zmienionych plików."""
    HOURLY.mkdir(parents=True, exist_ok=True)
    n = 0
    for m, g in new.groupby(new.index.strftime("%Y-%m")):
        p = HOURLY / f"{m}.csv.gz"
        if p.exists():
            old = pd.read_csv(p, parse_dates=["utc"], index_col="utc")
            old.index = pd.to_datetime(old.index, utc=True)
            g = g.combine_first(old)
        g = g.dropna(axis=1, how="all").sort_index()
        o = g.round(2).copy()
        o.index = o.index.strftime("%Y-%m-%dT%H:%MZ")
        o.index.name = "utc"
        txt = o.to_csv(float_format="%.10g")
        if p.exists() and pd.read_csv(p, dtype=str).to_csv(index=False) == pd.read_csv(__import__("io").StringIO(txt), dtype=str).to_csv(index=False):
            continue
        o.to_csv(p, float_format="%.10g", compression={"method": "gzip", "mtime": 0})
        n += 1
    return n


def fill_price_gaps(log: list, since: str, fetch=None) -> int:
    """Doby bez ceny PL w ENTSO-E (np. 20.11.2026) uzupełniane ceną SDAC z PSE (csdac-pln), przeliczoną kursem NBP."""
    from . import pse
    fetch = fetch or pse.get
    d = read(4)
    if d.empty or "price" not in d:
        return 0
    loc = d.index.tz_convert(TZ).strftime("%Y-%m-%d")
    n = d.price.groupby(loc).agg(["count", "size"])
    last = loc[d.price.notna()].max()
    miss = [x for x in n.index[(n["count"] < 20) & (n["size"] >= 23)] if since <= x < last]
    parts = []
    for x in miss:
        q = pd.DataFrame(fetch("csdac-pln", f"business_date eq '{x}'"))
        if q.empty:
            continue
        s = pd.Series(q.csdac_pln.astype(float).to_numpy(), index=pd.to_datetime(q.dtime_utc, utc=True, format="mixed") - pd.Timedelta(minutes=15))
        day = dt.date.fromisoformat(x)
        parts.append(_hourly(s) / float(nbp_eur(day - dt.timedelta(days=1), day).iloc[-1]))
    if parts:
        write(pd.DataFrame({"price": pd.concat(parts)}))
        log.append(f"Cena PL z PSE zamiast ENTSO-E: {', '.join(miss)}")
    return len(parts)


def update(log: list, since: str | None = None, client=None, today: dt.date | None = None) -> dict:
    token = os.environ.get("ENTSOE_TOKEN", "").strip()
    if client is None and not token:
        log.append("PL godzinowo: brak sekretu ENTSOE_TOKEN – dane rynkowe Polski nieodświeżone")
        return {}
    client = client or Client(token)
    today = today or dt.datetime.now(dt.timezone.utc).date()
    t0 = time.time()
    a = dt.date.fromisoformat(since) if since else today - dt.timedelta(days=RECENT_DAYS)
    df = fetch(client, a, today + dt.timedelta(days=2), log)
    n = write(df) if not df.empty else 0
    return {"rows": len(df), "files": n, "seconds": round(time.time() - t0), "requests": getattr(client, "requests_made", None)}


def backfill(log: list, since: str, workers: int = 4, today: dt.date | None = None, year: int | None = None) -> dict:
    """Historia: kawałki pobierane równolegle, każdy wątek ma własnego klienta. year – tylko ten rok UTC (osobne zadania)."""
    from concurrent.futures import ThreadPoolExecutor
    token = os.environ["ENTSOE_TOKEN"].strip()
    today = today or dt.datetime.now(dt.timezone.utc).date()
    t0 = time.time()
    end = today + dt.timedelta(days=2)
    if year:
        jobs = list(chunks(dt.date(year, 1, 1), min(dt.date(year + 1, 1, 2), end), 92))
    else:
        jobs = list(chunks(dt.date.fromisoformat(since), end, 366))

    def one(j):
        lg: list = []
        df = fetch(Client(token), *j, lg)
        return df, lg
    rows = files = 0
    with ThreadPoolExecutor(workers) as ex:
        for (df, lg), j in zip(ex.map(one, jobs), jobs):
            log += lg
            if year and not df.empty:
                df = df[df.index.year == year]
            if not df.empty:
                files += write(df)
                rows += len(df)
            print(f"{j[0]}..{j[1]}: {len(df)} h, {time.time() - t0:.0f} s", flush=True)
    return {"rows": rows, "files": files, "seconds": round(time.time() - t0)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="since", default=None)
    ap.add_argument("--year", type=int, default=None)
    a = ap.parse_args(argv)
    log: list = []
    print(backfill(log, a.since, year=a.year) if a.since or a.year else update(log))
    print("\n".join(log))


if __name__ == "__main__":
    main()
