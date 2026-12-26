"""Ceny paliw i CO₂ do kosztów krańcowych elektrowni (D-20261226-1) – tylko publiczne źródła.

data/pl/fuel_monthly.csv – średnie miesięczne: gas (EUR/MWh, gaz w UE), coal (USD/t, węgiel australijski 6000 kcal –
  zastępczo, bo notowania ARA nie są publiczne), eua (EUR/t, aukcje EUA na EEX, od VI 2024 cena referencyjna PSE), eurusd.
  Gaz, węgiel i kurs: FRED (Global price …, MFW), z opóźnieniem 1–2 miesięcy.
Cena gazu z ostatnich dni: TTF Neutral Gas Price (EEX, indeks spot, 60 dni) – pobierana przy budowie strony, bez zapisu
  w repozytorium; gdy niedostępna, zostaje ostatnia średnia miesięczna z etykietą.

Koszt krańcowy: gaz CCGT 55% (0,202 t CO₂/MWh paliwa), węgiel kamienny 40% (0,341), węgiel brunatny 38% (0,40; bez kosztu
paliwa, które pochodzi z własnej kopalni – tylko CO₂).
"""
from __future__ import annotations

import datetime as dt
import io

import pandas as pd
import requests

from . import store

MONTHLY = store.DATA / "pl" / "fuel_monthly.csv"
EFF_GAS, EFF_COAL, EFF_LIG = 0.55, 0.40, 0.38
EF_GAS, EF_COAL, EF_LIG = 0.202, 0.341, 0.40
COAL_MWH_T = 6.978
MMBTU = 0.293071
FRED = {"gas_usd": "PNGASEUUSDM", "coal": "PCOALAUUSDM", "eurusd": "DEXUSEU"}
NGP = "https://gasandregistry.eex.com/Gas/NGP/TTF_NGP_60_Days.csv"


def srmc(gas=None, coal_usd=None, eua=None, eurusd=None) -> dict:
    """Koszty krańcowe EUR/MWh energii elektrycznej; pusty, gdy brakuje składnika."""
    ok = lambda *v: all(x is not None and pd.notna(x) for x in v)  # noqa: E731
    out = {"gas": None, "coal": None, "lignite": None}
    if ok(gas, eua):
        out["gas"] = gas / EFF_GAS + eua * EF_GAS / EFF_GAS
    if ok(coal_usd, eua, eurusd):
        out["coal"] = coal_usd / eurusd / COAL_MWH_T / EFF_COAL + eua * EF_COAL / EFF_COAL
    if ok(eua):
        out["lignite"] = eua * EF_LIG / EFF_LIG
    return out


def _get(url: str) -> requests.Response:
    r = requests.get(url, timeout=(10, 45), headers={"User-Agent": "curl/8.5.0"})
    r.raise_for_status()
    return r


def fred_monthly(get=_get) -> pd.DataFrame:
    cols = {}
    for k, sid in FRED.items():
        d = pd.read_csv(io.StringIO(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}").text))
        d.columns = ["date", "v"]
        s = pd.to_numeric(d.v, errors="coerce")
        s.index = pd.to_datetime(d.date).dt.strftime("%Y-%m")
        cols[k] = s.dropna().groupby(level=0).mean()
    df = pd.DataFrame(cols)
    df["gas"] = df.gas_usd / MMBTU / df.eurusd
    return df[["gas", "coal", "eurusd"]]


def parse_ngp(text: str) -> pd.Series:
    d = pd.read_csv(io.StringIO(text.lstrip("\ufeff")), sep=";")
    s = pd.to_numeric(d.iloc[:, 2], errors="coerce")
    s.index = d.iloc[:, 1].astype(str)
    return s.dropna().sort_index()


def ttf_daily(log: list, get=_get) -> pd.Series:
    try:
        return parse_ngp(get(NGP).text)
    except Exception as e:
        log.append(f"TTF spot (EEX): {type(e).__name__} – zostaje średnia miesięczna")
        return pd.Series(dtype=float)


def update(log: list, get=_get) -> bool:
    """Miesięczny plik: FRED + cena CO₂ (PSE) za miesiące z danymi dziennymi. Błąd źródła zostawia stare wartości."""
    old = read()
    try:
        new = fred_monthly(get)
    except Exception as e:
        log.append(f"Paliwa (FRED): {type(e).__name__} – zostają poprzednie wartości")
        new = pd.DataFrame()
    p = store.DATA / "pl" / "pse" / "co2.csv"
    if p.exists():
        c = pd.read_csv(p, index_col=0).iloc[:, 0]
        c = c.groupby(c.index.str[:7]).agg(["mean", "count"])
        new = new.join(c["mean"][c["count"] >= 10].rename("eua"), how="outer")
    if new.empty:
        return False
    df = new.combine_first(old) if len(old) else new
    df = df[df.index >= "2016-01"][[c for c in ("gas", "coal", "eua", "eurusd") if c in df]]
    MONTHLY.parent.mkdir(parents=True, exist_ok=True)
    df.round(3).rename_axis("month").to_csv(MONTHLY)
    return True


def read() -> pd.DataFrame:
    return pd.read_csv(MONTHLY, index_col="month") if MONTHLY.exists() else pd.DataFrame()


def current(log: list, daily: pd.Series | None = None) -> dict:
    """Najnowsze ceny z datami i kosztami krańcowymi."""
    m = read()
    last = lambda c: (m[c].dropna().iloc[-1], m[c].dropna().index[-1]) if c in m and m[c].notna().any() else (None, None)  # noqa: E731
    gas, gas_d = last("gas")
    gas_src = "średnia miesięczna, FRED"
    if daily is not None and len(daily):
        gas, gas_d, gas_src = float(daily.iloc[-1]), daily.index[-1], "TTF spot, EEX"
    coal, coal_d = last("coal")
    fx, _ = last("eurusd")
    eua, eua_d = last("eua")
    p = store.DATA / "pl" / "pse" / "co2.csv"
    if p.exists():
        c = pd.read_csv(p, index_col=0).iloc[:, 0].dropna()
        if len(c):
            eua, eua_d = float(c.iloc[-1]), c.index[-1]
    r = {k: (None if v is None else round(float(v), 2)) for k, v in dict(gas=gas, coal=coal, eua=eua, eurusd=fx).items()}
    return {**r, "gas_d": gas_d, "gas_src": gas_src, "coal_d": coal_d, "eua_d": eua_d,
            "srmc": {k: (None if v is None else round(float(v), 1)) for k, v in srmc(gas, coal, eua, fx).items()}}
