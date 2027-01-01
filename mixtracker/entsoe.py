"""ENTSO-E Transparency Platform – zastępowanie wybranych serii Energy-Charts (U-20261027).

Po co: Energy-Charts przestało podawać zużycie Irlandii Północnej (kod UK, od 24.10.2025),
a dla Holandii od jesieni 2026 r. podaje zaniżone zużycie, słońce i „inne” (README, Ograniczenia).
Ten moduł pobiera dla krajów z `settings["entsoe"]` dane wprost z ENTSO-E i nakłada je na
data/daily/<KOD>.csv od podanej daty:

- "load": Actual Total Load (dokument A65, proces A16) -> kolumna load,
- "generation": Actual Generation per Production Type (A75, A16) -> kolumny produkcji, cov
  i storage_charge (pompowanie / ładowanie magazynów); ceny i saldo wymiany zostają z Energy-Charts.

Surowe doby z ENTSO-E są zapisywane osobno w data/entsoe/<KOD>.csv, a nakładanie odbywa się
po każdym pobraniu z Energy-Charts (które co noc nadpisuje ostatnie 10/45 dni). Doba ENTSO-E
z pokryciem < min_day_coverage nie zastępuje danych Energy-Charts.

Wymaga darmowego tokenu ENTSO-E w zmiennej środowiskowej ENTSOE_TOKEN (sekret repozytorium).
Bez tokenu moduł nic nie robi (jedna linia w logu), więc łatka jest bezpieczna przed jego dodaniem.
"""
from __future__ import annotations

import datetime as dt
import os
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

from . import store
from .categories import DETAIL_KEYS, classify
from .energycharts import to_daily
from .plfmt import doby

BASE = "https://web-api.tp.entsoe.eu/api"
FOLDER = store.DATA / "entsoe"
EMPTY_RECHECK_DAYS = 30   # B-20261228-3
CHUNK_DAYS = 30           # A75 dla jednego kraju: ok. 30 dni na zapytanie to bezpieczny rozmiar odpowiedzi

# kody typów produkcji ENTSO-E -> nazwy jak w Energy-Charts (klasyfikuje je categories.classify)
PSR = {
    "B01": "Biomass", "B02": "Fossil Brown coal/Lignite", "B03": "Fossil Coal-derived gas",
    "B04": "Fossil Gas", "B05": "Fossil Hard coal", "B06": "Fossil Oil", "B07": "Fossil Oil shale",
    "B08": "Fossil Peat", "B09": "Geothermal", "B10": "Hydro Pumped Storage",
    "B11": "Hydro Run-of-river and poundage", "B12": "Hydro Water Reservoir", "B13": "Marine",
    "B14": "Nuclear", "B15": "Other renewable", "B16": "Solar", "B17": "Waste",
    "B18": "Wind Offshore", "B19": "Wind Onshore", "B20": "Other", "B25": "Energy storage",
}
RES = {"PT15M": 15, "PT30M": 30, "PT60M": 60, "P1D": 1440}


class EntsoeError(RuntimeError):
    pass


def _strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(el, name):
    for ch in el:
        if _strip(ch.tag) == name:
            return ch
    return None


def _text(el, path: str):
    cur = el
    for p in path.split("/"):
        cur = _find(cur, p) if cur is not None else None
    return cur.text.strip() if cur is not None and cur.text else None


def parse_xml(text: str) -> list[dict]:
    """Szeregi czasowe z dokumentu ENTSO-E: [{psr, direction, series(MW, indeks UTC)}].

    direction: "in" (produkcja / obciążenie w strefie) albo "out" (zużycie: pompowanie, ładowanie).
    Krzywa A03: brakujące pozycje oznaczają tę samą wartość co poprzednia - uzupełniane w przód.
    Dokument "Acknowledgement" (np. kod 999 – brak danych) -> pusta lista.
    """
    root = ET.fromstring(text)
    if "Acknowledgement" in _strip(root.tag):
        reason = _text(root, "Reason/text") or ""
        if "No matching data" in reason or _text(root, "Reason/code") == "999":
            return []
        raise EntsoeError(f"ENTSO-E: {reason[:200]}")
    out = []
    for ts in root:
        if _strip(ts.tag) != "TimeSeries":
            continue
        psr = _text(ts, "MktPSRType/psrType")
        direction = "out" if _find(ts, "outBiddingZone_Domain.mRID") is not None and \
            _find(ts, "inBiddingZone_Domain.mRID") is None else "in"
        curve = _text(ts, "curveType") or "A01"
        parts = []
        for per in ts:
            if _strip(per.tag) != "Period":
                continue
            start = pd.Timestamp(_text(per, "timeInterval/start"))
            end = pd.Timestamp(_text(per, "timeInterval/end"))
            step = RES.get(_text(per, "resolution") or "", None)
            if step is None:
                continue
            n = int((end - start) / pd.Timedelta(minutes=step))
            vals = np.full(n, np.nan)
            for pt in per:
                if _strip(pt.tag) != "Point":
                    continue
                pos, q = _text(pt, "position"), _text(pt, "quantity")
                if pos and q is not None and 1 <= int(pos) <= n:
                    vals[int(pos) - 1] = float(q)
            if curve == "A03":
                vals = pd.Series(vals).ffill().to_numpy()
            idx = pd.date_range(start, periods=n, freq=f"{step}min")
            parts.append(pd.Series(vals, index=idx))
        if parts:
            s = pd.concat(parts)
            s = s[~s.index.duplicated(keep="last")].sort_index()
            out.append({"psr": psr, "direction": direction, "series": s})
    return out


def to_mw(series: list[dict], kind: str) -> pd.DataFrame:
    """MW w kolumnach trackera. kind="load" -> kolumna load; "generation" -> kategorie + storage_charge."""
    cols: dict[str, pd.Series] = {}
    for s in series:
        if kind == "load":
            cat = "load"
        elif s["direction"] == "out":
            cat = "storage_charge"
        else:
            cat = classify(PSR.get(s["psr"] or "", "Other")) or "misc"
        ser = s["series"]
        cols[cat] = cols[cat].add(ser, fill_value=0) if cat in cols else ser
    if not cols:
        return pd.DataFrame()
    mw = pd.DataFrame(cols).sort_index()
    mw.index = mw.index.tz_convert("UTC") if mw.index.tz is not None else mw.index.tz_localize("UTC")
    return mw


class Client:
    def __init__(self, token: str, pause: float = 0.5, retries: int = 4, timeout: int = 120):
        self.token, self.pause, self.retries, self.timeout = token, pause, retries, timeout
        self.requests_made = 0

    def get(self, params: dict) -> str:
        last = None
        for attempt in range(self.retries):
            try:
                r = requests.get(BASE, params={"securityToken": self.token, **params}, timeout=self.timeout,
                                 headers={"User-Agent": "energy-mix-tracker (GitHub Actions)"})
            except requests.RequestException as e:
                # adres w treści wyjątku zawiera token, a log trafia do publicznego repozytorium
                last = f"{type(e).__name__}: {e}".replace(self.token, "***")
                time.sleep(10 * (attempt + 1))
                continue
            self.requests_made += 1
            time.sleep(self.pause)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                time.sleep(30 * (attempt + 1))
                continue
            if r.status_code == 401:
                raise EntsoeError("HTTP 401 – nieprawidłowy token ENTSOE_TOKEN")
            if r.status_code == 400 and "No matching data" in r.text:
                return r.text          # Acknowledgement z kodem 999 bywa zwracany jako 400
            if r.status_code != 200:
                raise EntsoeError(f"HTTP {r.status_code}: {r.text[:200]}")
            return r.text
        raise EntsoeError(last or "błąd ENTSO-E")


# B-20261224-1: strefy cenowe (config/price_zones.csv, cc_by) -> kod EIC do cen day-ahead (dokument A44)
PRICE_EIC = {"AT": "10YAT-APG------L", "BE": "10YBE----------2", "CH": "10YCH-SWISSGRIDZ", "CZ": "10YCZ-CEPS-----N",
             "DE-LU": "10Y1001A1001A82H", "DK1": "10YDK-1--------W", "DK2": "10YDK-2--------M", "FR": "10YFR-RTE------C",
             "HU": "10YHU-MAVIR----U", "IT-North": "10Y1001A1001A73I", "NL": "10YNL----------L", "NO2": "10YNO-2--------T",
             "PL": "10YPL-AREA-----S", "SE4": "10Y1001A1001A47J", "SI": "10YSI-ELES-----O"}


def parse_prices(text: str, currency: str = "EUR") -> pd.Series:
    """Ceny EUR/MWh z dokumentu A44 (indeks UTC). Gdy dokument ma kilka aukcji (classificationSequence), brana jest pierwsza;
    krzywa A03: brakujące pozycje = cena z poprzedniej. Szeregi w walucie innej niż `currency` są pomijane."""
    root = ET.fromstring(text)
    if "Acknowledgement" in _strip(root.tag):
        if _text(root, "Reason/code") == "999":
            return pd.Series(dtype=float)
        raise EntsoeError(f"ENTSO-E: {(_text(root, 'Reason/text') or '')[:200]}")
    parts = []
    for ts in root:
        if _strip(ts.tag) != "TimeSeries" or (_text(ts, "currency_Unit.name") or "EUR") != currency:
            continue
        # B-20261229-2: tylko aukcja day-ahead (A01); inne typy umowy (np. A07 = intraday) to inne ceny tej samej doby
        if (_text(ts, "contract_MarketAgreement.type") or "A01") != "A01":
            continue
        seq = int(_text(ts, "classificationSequence_AttributeInstanceComponent.position") or 1)
        for per in ts:
            step = RES.get(_text(per, "resolution") or "") if _strip(per.tag) == "Period" else None
            if step is None:
                continue
            start, end = pd.Timestamp(_text(per, "timeInterval/start")), pd.Timestamp(_text(per, "timeInterval/end"))
            vals = pd.Series(np.nan, index=pd.date_range(start, end, freq=f"{step}min", inclusive="left"))
            for pt in per:
                pos, p = (_text(pt, "position"), _text(pt, "price.amount")) if _strip(pt.tag) == "Point" else (None, None)
                if pos and p is not None and 1 <= int(pos) <= len(vals):
                    vals.iloc[int(pos) - 1] = float(p)
            parts.append((seq, start, vals.ffill() if (_text(ts, "curveType") or "A01") == "A03" else vals))
    if not parts:
        return pd.Series(dtype=float)
    # pierwsza aukcja osobno dla każdej doby: 20.11.2026 miała w ENTSO-E tylko pozycję 2 (D-20261226-1)
    first: dict = {}
    for q, t, _ in parts:
        first[t] = min(q, first.get(t, q))
    s = pd.concat([v for q, t, v in parts if q == first[t]])
    s = s[~s.index.duplicated(keep="first")].sort_index()
    s.index = s.index.tz_convert("UTC") if s.index.tz is not None else s.index.tz_localize("UTC")
    return s


def fetch_prices(client: Client, zone: str, tz: str, a: dt.date, b: dt.date) -> pd.Series:
    """Ceny day-ahead strefy na doby lokalne [a, b]; pusta seria, gdy strefy nie ma w PRICE_EIC."""
    if zone not in PRICE_EIC:
        return pd.Series(dtype=float)
    s = pd.Timestamp(a).tz_localize(tz).tz_convert("UTC")
    e = (pd.Timestamp(b) + pd.Timedelta(days=1)).tz_localize(tz).tz_convert("UTC")
    ser = parse_prices(client.get({"documentType": "A44", "in_Domain": PRICE_EIC[zone], "out_Domain": PRICE_EIC[zone],
                                   "periodStart": s.strftime("%Y%m%d%H%M"), "periodEnd": e.strftime("%Y%m%d%H%M")}))
    return ser[(ser.index >= s) & (ser.index < e)]


def _period(a: dt.date, b: dt.date, tz: str) -> tuple[str, str]:
    """Doby lokalne [a, b] jako okres UTC dla API (z 1 h zapasu po obu stronach)."""
    s = pd.Timestamp(a).tz_localize(tz).tz_convert("UTC") - pd.Timedelta(hours=1)
    e = (pd.Timestamp(b) + pd.Timedelta(days=1)).tz_localize(tz).tz_convert("UTC") + pd.Timedelta(hours=1)
    return s.strftime("%Y%m%d%H%M"), e.strftime("%Y%m%d%H%M")


def fetch_days(client: Client, domain: str, tz: str, a: dt.date, b: dt.date, kinds: list[str],
               min_cov: float = 0.8, keep: dict | None = None) -> pd.DataFrame:
    """Doby [a, b]: kolumny load_e (MWh, pokrycie load_cov) i/lub produkcja (cov + DETAIL_KEYS + storage_charge)."""
    ps, pe = _period(a, b, tz)
    out = pd.DataFrame(index=pd.DatetimeIndex(pd.date_range(a, b, freq="D"), name="date"))
    if "load" in kinds:
        txt = client.get({"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": domain,
                          "periodStart": ps, "periodEnd": pe})
        mw = to_mw(parse_xml(txt), "load")
        if keep is not None:
            keep["load"] = mw                     # B-20270101-3: wartości godzinowe do cen ważonych
        if not mw.empty:
            # to_daily liczy pokrycie z kolumn produkcji – dla samego zużycia kolumna-cień „misc”
            d = to_daily(mw.assign(misc=mw["load"]), tz, min_cov)
            out["load"] = d["load"].reindex(out.index)
            out["load_cov"] = d["cov"].reindex(out.index)
    if "generation" in kinds:
        txt = client.get({"documentType": "A75", "processType": "A16", "in_Domain": domain,
                          "periodStart": ps, "periodEnd": pe})
        mw = to_mw(parse_xml(txt), "generation")
        if keep is not None:
            keep["generation"] = mw
        if not mw.empty:
            d = to_daily(mw, tz, min_cov)
            for c in ["cov"] + DETAIL_KEYS + ["storage_charge"]:
                out[c] = d[c].reindex(out.index) if c in d else np.nan
    return out


def read_raw(code: str) -> pd.DataFrame:
    p = FOLDER / f"{code}.csv"
    if not p.exists():
        return pd.DataFrame(index=pd.DatetimeIndex([], name="date"))
    return pd.read_csv(p, parse_dates=["date"], index_col="date").astype(float).sort_index()


def write_raw(code: str, df: pd.DataFrame):
    FOLDER.mkdir(parents=True, exist_ok=True)
    o = df.copy()
    o.index = o.index.strftime("%Y-%m-%d")
    o.index.name = "date"
    o.round(3).to_csv(FOLDER / f"{code}.csv", float_format="%.10g")


def merge_raw(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Nowe doby zastępują stare kolumna po kolumnie (puste wartości nowych nie kasują starych)."""
    if old.empty:
        return new.sort_index()
    out = old.reindex(old.index.union(new.index))
    for c in new.columns:
        if c not in out:
            out[c] = np.nan
        v = new[c].dropna()
        out.loc[v.index, c] = v
    return out.sort_index()


PRELIM_MIN_DAYS = 5   # B-20261227-2: tyle wspólnych dób potrzeba do przeliczenia danych wstępnych


def scale_prelim(raw: pd.DataFrame, ec: pd.DataFrame, young, keep) -> pd.DataFrame:
    """B-20261227-2: świeże doby NL, których Energy-Charts nie podał (awaria 23–26.12.2026), to dane wstępne ENTSO-E –
    zużycie zaniżone o ok. 1/4 i „inne” o 50–60 GWh. Zużycie mnożymy przez medianę stosunku z zachowanych dób Energy-Charts
    (najwyżej 14 ostatnich), a do „innych” dodajemy medianę różnicy. Energy-Charts albo korekta ENTSO-E zastąpi je później."""
    ref = raw.index[keep][-14:]
    if len(ref) < PRELIM_MIN_DAYS or "misc" not in raw or "misc" not in ec:
        return raw
    # doby po korekcie ENTSO-E mają już pełne „inne” (22.11: 64 GWh, 23.11: 6) – tych nie ruszamy
    own = ec["load"].isna() | ((ec["load"] - raw["load"]).abs() <= 1e-3 * raw["load"])      # brak wartości z Energy-Charts
    days = raw.index[young & ~keep & own & (raw["misc"] < 0.5 * ec.loc[ref, "misc"].median())]
    raw = raw.copy()
    raw.loc[days, "load"] *= float((ec.loc[ref, "load"] / raw.loc[ref, "load"]).median())
    raw.loc[days, "misc"] += float((ec.loc[ref, "misc"] - raw.loc[ref, "misc"]).median())
    return raw


def apply(df: pd.DataFrame, raw: pd.DataFrame, cfg: dict, min_cov: float) -> tuple[pd.DataFrame, int, int]:
    """Nakłada doby ENTSO-E na dane Energy-Charts od cfg["from"]. Zwraca (ramka, doby zużycia, doby produkcji)."""
    if raw.empty:
        return df, 0, 0
    frm = pd.Timestamp(cfg["from"])
    raw = raw[raw.index >= frm]
    if cfg.get("prelim_days") and "load" in raw and "load" in df:
        # B-20261222-1: ENTSO-E podaje dla NL przez ok. 30 dni dane wstępne (20.11: 305 → 383 GWh); świeża doba,
        # dla której Energy-Charts ma wyraźnie wyższe zużycie, zostaje z Energy-Charts do czasu korekty
        ec = df.reindex(raw.index)
        young = raw.index > raw.index.max() - pd.Timedelta(days=cfg["prelim_days"])
        keep = young & (ec["cov"] >= min_cov) & (ec["load"] > 1.05 * raw["load"])
        raw = scale_prelim(raw, ec, young, keep)[~keep]
    df = df.copy()
    n_load = n_gen = 0
    if cfg.get("load") and "load" in raw:
        ok = raw["load"].notna() & (raw.get("load_cov", pd.Series(1.0, index=raw.index)).fillna(0) >= min_cov)
        days = raw.index[ok]
        if len(days):
            df = df.reindex(df.index.union(days))
            df.loc[days, "load"] = raw.loc[days, "load"]
            n_load = len(days)
    if cfg.get("generation") and "cov" in raw:
        days = raw.index[raw["cov"].fillna(0) >= min_cov]
        if len(days):
            df = df.reindex(df.index.union(days))
            cols = ["cov"] + DETAIL_KEYS + ["storage_charge"]
            df.loc[days, cols] = raw.loc[days, cols].to_numpy()
            n_gen = len(days)
    df.index.name = "date"
    return df.sort_index(), n_load, n_gen


def kept_note(df: pd.DataFrame, raw: pd.DataFrame, cfg: dict) -> str:
    """B-20261223-2: ile świeżych dób zostało z Energy-Charts (dane wstępne ENTSO-E) i czy „inne” to wartość szacunkowa."""
    if not cfg.get("prelim_days") or raw.empty or "load" not in raw:
        return ""
    r = raw["load"][raw.index > raw.index.max() - pd.Timedelta(days=cfg["prelim_days"])].dropna()
    d = df["load"].reindex(r.index)
    k = r.index[d > 1.05 * r]
    if not len(k):
        return ""
    out = f"; {len(k)} dób ({k.min():%d.%m}–{k.max():%d.%m}) zostaje z Energy-Charts do korekty danych wstępnych ENTSO-E"
    m = df["misc"].reindex(k).dropna().round(0)
    if len(m) >= 5 and m.value_counts().iloc[0] >= 0.8 * len(m):
        out += f"; „inne” stałe {m.mode().iloc[0] / 1000:.0f} GWh/d – szacunek źródła, nie pomiar"
    return out


def compare(ec: pd.DataFrame, raw: pd.DataFrame, cols=("load", "solar", "misc"), days: int = 14) -> str:
    """Krótkie porównanie ENTSO-E z Energy-Charts z ostatnich `days` dób wspólnych (do logu)."""
    parts = []
    for c in cols:
        if c not in raw or c not in ec:
            continue
        both = pd.concat([ec[c], raw[c]], axis=1, keys=["ec", "en"]).dropna().tail(days)
        if len(both) and both["ec"].sum() > 0:
            parts.append(f"{c} {100 * (both['en'].sum() / both['ec'].sum() - 1):+.0f}%")
    return ", ".join(parts)


def update(settings: dict, log: list, budget_minutes: float = 15, client: Client | None = None) -> dict:
    """Pobiera brakujące i ostatnie doby z ENTSO-E i nakłada je na data/daily. Zwraca {kod: (doby zużycia, produkcji)}."""
    conf = settings.get("entsoe") or {}
    if not conf:
        return {}
    token = os.environ.get("ENTSOE_TOKEN", "").strip()
    if client is None and not token:
        log.append("ENTSO-E: brak sekretu ENTSOE_TOKEN – zużycie UK i dane NL zostają z Energy-Charts")
        return {}
    client = client or Client(token)
    t_end = time.monotonic() + budget_minutes * 60
    min_cov = settings["min_day_coverage"]
    tz_of = {c["code"]: c["tz"] for c in store.load_countries()}
    state = store.read_state()
    res = {}
    for code, cfg in conf.items():
        if not cfg.get("load") and not cfg.get("generation"):
            continue
        tz = tz_of.get(code, "Europe/Brussels")
        st = state.setdefault(code, {}).setdefault("entsoe", {})
        kinds = [k for k in ("load", "generation") if cfg.get(k)]
        raw = read_raw(code)
        yesterday = dt.datetime.now(ZoneInfo(tz)).date() - dt.timedelta(days=1)
        frm = dt.date.fromisoformat(cfg["from"])
        weekly = dt.date.today().weekday() == settings["weekly_refetch_weekday"]
        back = settings["refetch_days_weekly"] if weekly else settings["refetch_days"]
        # 1) ostatnie doby (korekty źródła), 2) historia od cfg["from"] do pierwszej pobranej doby
        ranges = [(max(frm, yesterday - dt.timedelta(days=back)), yesterday)]
        have = raw.index.min().date() if not raw.empty else yesterday - dt.timedelta(days=back)
        # B-20261228-3: obszar bez żadnych danych (UK/Irlandia Północna) – cała historia sprawdzana raz na 30 dni,
        # a nie co noc (28.12.2026: 14 dodatkowych zapytań przed NL i DK, z tego samego limitu 15 min)
        chk = st.get("empty_checked")
        skip = raw.empty and chk and (yesterday - dt.date.fromisoformat(chk)).days < EMPTY_RECHECK_DAYS
        if have > frm and not skip:
            ranges.append((frm, have - dt.timedelta(days=1)))
        for a0, b0 in ranges:
            cur_b = b0
            while cur_b >= a0 and time.monotonic() < t_end:   # od najnowszych wstecz – przerwany backfill wraca jutro
                a = max(a0, cur_b - dt.timedelta(days=CHUNK_DAYS - 1))
                try:
                    new = fetch_days(client, cfg["domain"], tz, a, cur_b, kinds, min_cov)
                except Exception as e:
                    log.append(f"{code}: błąd ENTSO-E {a}..{cur_b}: {type(e).__name__}: {e}")
                    st["last_error"] = log[-1]
                    break
                raw = merge_raw(raw, new.dropna(how="all"))
                write_raw(code, raw)
                st.pop("last_error", None)
                cur_b = a - dt.timedelta(days=1)
        if not raw.empty:
            st.pop("empty_checked", None)
        elif not skip and "last_error" not in st and time.monotonic() < t_end:
            st["empty_checked"] = yesterday.isoformat()
        df = store.read_daily(code)
        df2, n_load, n_gen = apply(df, raw, cfg, min_cov)
        store.write_daily(code, df2)
        st.update({"from": cfg["from"], "load_days": n_load, "gen_days": n_gen,
                   "last": raw.index.max().strftime("%Y-%m-%d") if not raw.empty else None,
                   "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")})
        kept = kept_note(df2, raw, cfg)
        cmp = "" if kept else compare(df[df.index >= pd.Timestamp(cfg["from"])], raw)
        if raw.empty:
            log.append(f"{code}: ENTSO-E nie ma żadnych danych od {cfg['from']}"
                       + (f" (pełna historia sprawdzona {st['empty_checked']}, następnie po {EMPTY_RECHECK_DAYS} dniach)"
                          if st.get("empty_checked") else ""))
            res[code] = (n_load, n_gen)
            store.write_state(state)
            continue
        log.append(f"{code}: ENTSO-E od {cfg['from']} – zużycie {doby(n_load)}, produkcja {doby(n_gen)}"
                   + (f"; wobec Energy-Charts (14 dób): {cmp}" if cmp else "") + kept)
        res[code] = (n_load, n_gen)
        store.write_state(state)
    return res


# B-20261225-1: obszary ENTSO-E (EIC) krajów, które na co dzień idą z Energy-Charts. Używane tylko dla dób,
# których Energy-Charts nie podał; gdy wróci, nocne pobranie (10 dni wstecz) nadpisuje je jak zwykle.
ZAPAS = {"AT": "10YAT-APG------L", "BE": "10YBE----------2", "BG": "10YCA-BULGARIA-R", "HR": "10YHR-HEP------M",
         "CY": "10YCY-1001A0003J", "CZ": "10YCZ-CEPS-----N", "EE": "10Y1001A1001A39I", "FI": "10YFI-1--------U",
         "FR": "10YFR-RTE------C", "GR": "10YGR-HTSO-----Y", "ES": "10YES-REE------0", "IE": "10YIE-1001A00010",
         "LT": "10YLT-1001A0008Q", "LU": "10YLU-CEGEDEL-NQ", "LV": "10YLV-1001A00074", "DE": "10Y1001A1001A83F",
         "PL": "10YPL-AREA-----S", "PT": "10YPT-REN------W", "RO": "10YRO-TEL------P", "SK": "10YSK-SEPS-----K",
         "SI": "10YSI-ELES-----O", "SE": "10YSE-1--------K", "HU": "10YHU-MAVIR----U", "IT": "10YIT-GRTN-----B",
         "NO": "10YNO-0--------C", "CH": "10YCH-SWISSGRIDZ"}


SOFT = "słońce, zimą mało"


def _source_gap(df: pd.DataFrame, new: pd.DataFrame, d) -> str:
    """Doba z pełnym pokryciem godzin, ale bez wiatru albo słońca (ENTSO-E nie ma jeszcze typu, a odczyt daje zero).
    B-20261226-1: słońce poniżej 8% mediany 7 poprzednich dób przy medianie ≥ 5 GWh (DE 25.12.2026). Zera węgla, gazu
    i szczytowo-pompowych są prawdziwe (FR, ES, AT, GR, IT 2025–2026).
    B-20261229-1: wiatr równy dokładnie 0, choć w 14 dobach dawał ponad 3% zużycia (DE 28.12.2026: 0 zamiast ok. 700 GWh).
    SOFT: samo słońce poniżej 5% zużycia – doba kraju zostaje (gaz i zużycie są prawdziwe, Gaz UE wstawia medianę słońca,
    C-20261228-2, a strona ukrywa dobę, build._flag_partial_tail), tylko suma UE czeka."""
    h = df[df.index < d]
    val = lambda k: new[k].get(d) if k in new else np.nan
    load = h["load"].tail(14).median()
    out = []
    for k, n in (("wind_onshore", "wiatr na lądzie"), ("wind_offshore", "wiatr na morzu")):
        x = h[k].tail(14)
        x = x[x > 0]
        if len(x) >= 5 and x.median() > 0.03 * load and (pd.isna(val(k)) or val(k) == 0):
            out.append(n)
    if out:
        return ", ".join(out)
    med, v = h["solar"].tail(7).median(), val("solar")
    if med >= 5000 and (pd.isna(v) or v < 0.08 * med):
        return SOFT if med < 0.05 * load else "słońce"
    return ""


PART_COV = 0.97
WS_FC = {"B19": "wind_onshore", "B18": "wind_offshore", "B16": "solar"}


CAPTURE_COLS = [f"{p}_{k}" for k in ("solar", "wind", "gen", "load") for p in ("pw", "pq")]


def _capture(client: Client, zones: list[str], tz: str, keep: dict, days: list) -> pd.DataFrame:
    """B-20270101-3: sumy cena × produkcja dla dób zastępczych (14 krajów bez ceny ważonej od 28.12.2026): ceny godzinowe stref
    z ENTSO-E i produkcja z tego samego pobrania. Doba musi mieć cenę z ≥ 18 h. Jedno zapytanie na strefę."""
    from . import prices
    ser = [fetch_prices(client, z, tz, min(days).date(), max(days).date()) for z in zones]
    mw = keep.get("generation")
    if mw is None or mw.empty or not ser or any(s.empty for s in ser):
        return pd.DataFrame(columns=CAPTURE_COLS)
    if keep.get("load") is not None and not keep["load"].empty:
        mw = mw.join(keep["load"][["load"]], how="left")
    d = prices.daily_prices(prices.combine_zones(ser), mw, tz)
    d = d[d["price_avg"].notna()].reindex(columns=CAPTURE_COLS)
    return d[d.index.isin(days)]


def _part_days(df: pd.DataFrame, since, yesterday, min_cov: float) -> set:
    """B-20261230-2: doby starsze niż wczoraj, które zostały z niepełnymi godzinami (27.12.2026: 0,83–0,95 doby w 21 krajach –
    Energy-Charts padło, zanim dosłało resztę), a przechodzą próg min_cov, więc nic ich już nie dociągało."""
    c = df["cov"].fillna(0)
    return {d for d in df.index[(df.index >= since) & (df.index < pd.Timestamp(yesterday)) & (c >= min_cov) & (c < PART_COV)]}


def _estimate_gaps(client: Client, domain: str, tz: str, df: pd.DataFrame, new: pd.DataFrame, days: list, min_cov: float) -> dict:
    """B-20261230-1: brakujący wiatr i słońce z prognozy operatorów dzień przed dobą (ENTSO-E A69, proces A01) – szacunek do czasu,
    aż ENTSO-E dośle pomiar (doby z zapas_dni są pobierane w każdym przebiegu). DE 24–27.12.2026: prognoza / pomiar wiatru
    na lądzie 0,97–1,02, na morzu 0,82–1,02. Zmienia `new`; zwraca {doba: [serie z prognozy]}."""
    ps, pe = _period(days[0].date(), days[-1].date(), tz)
    parts = {WS_FC[s["psr"]]: s["series"] for s in parse_xml(client.get(
        {"documentType": "A69", "processType": "A01", "in_Domain": domain, "periodStart": ps, "periodEnd": pe})) if s["psr"] in WS_FC}
    out = {}
    if not parts:
        return out
    mw = pd.DataFrame(parts).sort_index()
    for d in days:
        typical = df[df.index < d].tail(14)
        for c in mw:
            daily = to_daily(mw[[c]].dropna(), tz, min_cov)
            v = daily[c].get(d) if d in daily.index and daily.at[d, "cov"] >= min_cov else np.nan
            have = new[c].get(d) if c in new else np.nan
            small = pd.isna(have) or have < 0.08 * typical[c].median()      # brak albo sama końcówka doby (jak w _source_gap)
            if pd.notna(v) and v > 0 and small and typical[c].median() > 0:
                new.at[d, c] = v
                out.setdefault(d, []).append(c)
    return out


def _missing(df: pd.DataFrame, days, min_cov: float) -> list:
    ok = df["cov"].reindex(days).fillna(0) >= min_cov
    return [d for d in days if not ok[d]]


def fill_gaps(settings: dict, log: list, budget_minutes: float = 20, client: Client | None = None,
              max_days: int = 10) -> dict:
    """Doby (do 10 wstecz), których Energy-Charts nie podał, z ENTSO-E: produkcja i zużycie; UE-27 = suma krajów.
    Nie zmienia dób już pobranych. Zwraca {kod: liczba uzupełnionych dób}."""
    token = os.environ.get("ENTSOE_TOKEN", "").strip()
    if client is None and not token:
        return {}
    client = client or Client(token, retries=2, timeout=60)
    t_end = time.monotonic() + budget_minutes * 60
    min_cov, countries, res, fails = settings["min_day_coverage"], store.load_countries(), {}, 0
    held, soft, guess, late, t0 = [], set(), [], [], time.monotonic()
    state = store.read_state()

    def mark(code, days):          # Energy-Charts po powrocie zastępuje te doby (update.save)
        st = state.setdefault(code, {})
        st["zapas_dni"] = sorted(set(st.get("zapas_dni", [])) | {pd.Timestamp(d).strftime("%Y-%m-%d") for d in days})
    cols = ["cov"] + DETAIL_KEYS + ["storage_charge", "load"]
    from .prices import load_zones
    zones, nocap = load_zones(settings.get("price_licenses", ["cc_by"])), []

    def turn(c):       # B-20261230-3: najpierw kraje bez wczorajszej doby, potem najdawniej odświeżone (30.12.2026: HU, IT, NO, CH bez kolejki)
        if c["code"] not in ZAPAS or not store.has_daily(c):
            return 2, ""
        y = pd.Timestamp(dt.datetime.now(ZoneInfo(c["tz"])).date() - dt.timedelta(days=1))
        full = (store.read_daily(c["code"])["cov"].get(y) or 0) >= min_cov
        return int(full), state.get(c["code"], {}).get("zapas_at", "")
    for c in sorted(countries, key=turn):
        code = c["code"]
        if code not in ZAPAS or not store.has_daily(c):
            continue
        df = store.read_daily(code)
        yesterday = dt.datetime.now(ZoneInfo(c["tz"])).date() - dt.timedelta(days=1)
        miss = _missing(df, pd.date_range(yesterday - dt.timedelta(days=max_days - 1), yesterday), min_cov)
        miss = [d for d in miss if d > df.index[df["cov"].fillna(0) >= min_cov].max()]   # tylko koniec serii, nie luki w środku
        # B-20261226-1: doby zastępcze odświeżane w każdym przebiegu – ENTSO-E dosyła je i poprawia przez kilka dni
        since = pd.Timestamp(yesterday - dt.timedelta(days=max_days - 1))
        old = {pd.Timestamp(d) for d in state.get(code, {}).get("zapas_dni", [])}
        hole = {d for d in df.index[df.index >= since] if d <= pd.Timestamp(yesterday) and _source_gap(df, df, d)}   # B-20261230-1
        miss = sorted(set(miss) | {d for d in old if d >= since and d in df.index} | hole
                      | (part := _part_days(df, since, yesterday, min_cov)))
        if not miss:
            continue
        if fails >= 3 or time.monotonic() > t_end:
            late.append(code)
            continue
        try:
            new = fetch_days(client, ZAPAS[code], c["tz"], miss[0].date(), miss[-1].date(), ["load", "generation"], min_cov, keep=(keep := {}))
        except Exception as e:
            fails += 1
            log.append(f"{code}: zapas ENTSO-E: {type(e).__name__}: {e}"[:200])
            continue
        fails = 0
        state.setdefault(code, {})["zapas_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if "cov" not in new or "load" not in new:
            continue
        good = [d for d in miss if (new["cov"].get(d) or 0) >= min_cov and pd.notna(new["load"].get(d))]
        good = [d for d in good if d not in part or d in old or new.at[d, "cov"] > df.at[d, "cov"] + 0.02]
        gaps = {d: _source_gap(df, new, d) for d in good}
        est = {}
        if any(gaps.values()):
            try:
                est = _estimate_gaps(client, ZAPAS[code], c["tz"], df, new, [d for d in good if gaps[d]], min_cov)
            except Exception as e:
                log.append(f"{code}: prognoza wiatru i słońca ENTSO-E: {type(e).__name__}: {e}"[:200])
            gaps.update({d: _source_gap(df, new, d) for d in est})
        st = state.setdefault(code, {})
        st["szac_dni"] = {f"{d:%Y-%m-%d}": v for d, v in est.items() if gaps[d] in ("", SOFT)}
        if st["szac_dni"]:
            guess.append(f"{code} " + ", ".join(f"{pd.Timestamp(d):%d.%m}" for d in st["szac_dni"]))
        else:
            st.pop("szac_dni")
        good = [d for d in good if gaps[d] in ("", SOFT)]
        soft |= {d for d, g in gaps.items() if g == SOFT}
        drop = [d for d, g in gaps.items() if g not in ("", SOFT) and d in old and d in df.index and _source_gap(df, df, d) not in ("", SOFT)]
        if drop:                      # wpisana wcześniej doba bez wiatru albo słońca – pusta, aż ENTSO-E ją uzupełni
            df = df.drop(index=drop)
            store.write_daily(code, df)
            state[code]["zapas_dni"] = [d for d in state[code]["zapas_dni"] if pd.Timestamp(d) not in drop]
        held += [f"{code} {d:%d.%m} ({g})" for d, g in gaps.items() if g]
        if good:
            df = df.reindex(df.index.union(good))
            df.loc[good, cols] = new.reindex(columns=cols).loc[good].to_numpy()
            df.index.name = "date"
            if zones.get(code):
                try:
                    cap = _capture(client, [z["zone"] for z in zones[code]], c["tz"], keep, good)
                    df.loc[cap.index, CAPTURE_COLS] = cap.to_numpy()
                except Exception as e:             # ceny ważone to dodatek – doba zostaje
                    nocap.append(f"{code} ({type(e).__name__})")
            store.write_daily(code, df)
            res[code] = len(good)
            mark(code, good)
    if nocap:
        log.append("Ceny ważone produkcją bez odświeżenia (ceny godzinowe ENTSO-E): " + ", ".join(nocap))
    if late:
        why = "3 błędy z rzędu" if fails >= 3 else f"limit {budget_minutes:.0f} min"
        log.append(f"Zapas ENTSO-E przerwany po {(time.monotonic() - t0) / 60:.0f} min ({why}) – bez odświeżenia: {', '.join(late)}")
    if guess:
        log.append("Wiatr albo słońce z prognozy operatora (szacunek, ENTSO-E nie podało jeszcze pomiaru): " + "; ".join(guess))
    if held:
        log.append("ENTSO-E bez wiatru albo słońca – doba kraju albo suma UE czeka na uzupełnienie: " + "; ".join(held))
    if res or held:
        eu_days = _fill_eu(countries, min_cov, max_days, state.get("EU", {}).get("zapas_dni", []), soft)
        state.setdefault("EU", {}).pop("zapas_dni", None)
        if eu_days:
            res["EU"] = len(eu_days)
            mark("EU", eu_days)
        store.write_state(state)
    if res:
        log.append("Zastępczo z ENTSO-E (Energy-Charts bez danych): "
                   + ", ".join(f"{k} {doby(v)}" for k, v in sorted(res.items())))
    return res


def fill_prices(settings: dict, max_days: int = 10) -> dict:
    """B-20261226-3: doby zastępcze z ENTSO-E mają produkcję i zużycie, ale nie ceny – te są już w data/prices (ta sama aukcja).
    Średnia stref kraju; bez dogrywania z sieci. Zwraca {kod: liczba dób}."""
    from . import prices
    from .energinet import PRICE_FILL, _zone_prices
    state, res = store.read_state(), {}
    for code, zl in prices.load_zones(settings.get("price_licenses", ["cc_by"])).items():
        # B-20261231-3: także ostatnie doby spoza zapas_dni – NL przychodzi z ENTSO-E przez update() i nie miała cen za 28–30.12
        df = store.read_daily(code)
        days = sorted({pd.Timestamp(d) for d in state.get(code, {}).get("zapas_dni", [])[-max_days:]} | set(df.index[-max_days:]))
        days = [d for d in days if d in df.index and pd.isna(df.at[d, "price_avg"])]
        if not days:
            continue
        zp = _zone_prices([z["zone"] for z in zl])
        days = [d for d in days if d in zp.index and pd.notna(zp.at[d, "price_avg"])]
        if days:
            df.loc[days, PRICE_FILL] = zp.loc[days, PRICE_FILL].to_numpy()
            store.write_daily(code, df)
            res[code] = len(days)
    return res


def _fill_eu(countries, min_cov: float, max_days: int, redo=(), skip=()) -> list:
    """UE-27 jako suma krajów (różnica wobec Energy-Charts 20–22.12.2026: do 1,1%); tylko doby z kompletem krajów."""
    eu = store.read_daily("EU")
    fr = {c["code"]: store.read_daily(c["code"]) for c in countries if c["group"] == "UE" and store.has_daily(c)}
    # B-20261230-2: niepełna doba UE z końca serii liczona od nowa, gdy kraje są już pełne (IE i CY: zwykle 23 z 24 h)
    ready = lambda d: d not in skip and all(d in f.index and f.at[d, "cov"] >= 0.94 and pd.notna(f.at[d, "load"]) for f in fr.values())
    for d in reversed(eu.index[-max_days:]):
        if d in {pd.Timestamp(x) for x in redo}:
            continue
        if not eu.at[d, "cov"] < PART_COV or not ready(d):
            break
        redo = [*redo, d]
    redo = [pd.Timestamp(d) for d in redo if pd.Timestamp(d) in eu.index]     # B-20261226-1: suma liczona od nowa
    eu = eu.drop(index=redo)
    last = eu.index[eu["cov"].fillna(0) >= min_cov].max()
    cols, n = DETAIL_KEYS + ["storage_charge", "load"], []
    for d in pd.date_range(last + pd.Timedelta(days=1), last + pd.Timedelta(days=max_days)):
        if d in skip or any(d not in f.index or not f.at[d, "cov"] >= min_cov or pd.isna(f.at[d, "load"]) for f in fr.values()):
            break
        eu.loc[d, cols] = sum(f.loc[d, cols].astype(float).fillna(0) for f in fr.values())
        eu.loc[d, "cov"] = 1.0
        n.append(d)
    if n or redo:
        store.write_daily("EU", eu.sort_index())
    return n
