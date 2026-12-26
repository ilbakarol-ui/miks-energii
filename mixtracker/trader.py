"""Zakładki tradera (D-20261226-1): cenotwórczość, miks, capture price i profile wytwórcze Polski.

Wejście: data/pl/ (pl_market – ENTSO-E godzinowo, pse – PSE, pl_weather – Open-Meteo, fuel – paliwa, outages.json).
Wyjście: payload["pl"] dla strony i zdania do podsumowania. Każdy blok liczy się osobno – błąd jednego nie blokuje reszty.

Definicje:
- doba, godzina i miesiąc w czasie polskim; base = średnia z godzin doby, peak = godziny 8–20 w dni robocze (pon.–pt.),
- capture price źródła = Σ(cena × produkcja) / Σ(produkcja) po godzinach z ceną i produkcją; capture rate = capture / base,
- obciążenie rezydualne = zapotrzebowanie − wiatr − słońce,
- TB2/TB4 = średnia z 2/4 najdroższych minus średnia z 2/4 najtańszych godzin doby,
- profil wytwórczy = średnia produkcja w miesiącu i godzinie / średnia produkcja w całym roku (1 = średnia roczna).
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd

from . import fuel, pl_market, pl_weather, pse, store
from .model import _holiday_set

TZ = pl_market.TZ
# kolejność warstw i nazwy na stronie
SOURCES = {     # kolejność dobrana pod rozróżnialność sąsiednich kolorów (także dla daltonistów)
    "lignite": "Węgiel brunatny", "hard_coal": "Węgiel kamienny", "storage": "Magazyny i ESP", "gas": "Gaz", "hydro": "Woda",
    "other": "Inne cieplne", "biomass": "Biomasa", "wind_offshore": "Wiatr na morzu", "wind_onshore": "Wiatr na lądzie", "solar": "Fotowoltaika",
}
GROUP = {"hydro_ror": "hydro", "hydro_reservoir": "hydro", "hydro_other": "hydro", "hydro_pumped": "storage", "battery": "storage",
         "other_renewable": "biomass", "geothermal": "biomass", "oil": "other", "misc": "other", "waste": "other",
         "peat_shale": "other", "nuclear": "other"}
CAPTURE = ["solar", "wind_onshore", "wind_offshore", "gas", "hard_coal", "lignite", "biomass", "hydro", "storage", "load"]
MIN_MW = 15                 # średnia produkcja, poniżej której capture price nie jest liczony (np. rozruch farmy)
PRICE_FROM = pd.Timestamp("2017-02-28T23:00Z")   # wcześniej w ENTSO-E brakuje polskich cen nocnych (2016: ok. 27% godzin) – średnie byłyby zawyżone
BORDERS = {"de": "Niemcy", "cz": "Czechy", "sk": "Słowacja", "lt": "Litwa", "se": "Szwecja", "ua": "Ukraina"}


def r(v, n=1):
    return None if v is None or not np.isfinite(v) else (round(float(v), n) if n else int(round(float(v))))


def rl(s, n=1):
    return [r(v, n) for v in s]


# ---------- przygotowanie ----------

def prepare(raw: pd.DataFrame) -> pd.DataFrame:
    """Godziny UTC → ramka z grupami źródeł, sumą, obciążeniem rezydualnym i kluczami czasu polskiego."""
    d = pd.DataFrame(index=raw.index)
    for c in raw.columns:
        k = c if c in SOURCES else GROUP.get(c)
        if k:
            d[k] = d[k].add(raw[c], fill_value=0) if k in d else raw[c]
    # wiatr na morzu raportowany osobno dopiero od uruchomienia farm; zera przed startem = brak danych
    if "wind_offshore" in d:
        first = d.wind_offshore[d.wind_offshore > 1].index.min()
        d["wind_offshore"] = d.wind_offshore.where(d.index >= first) if first is not pd.NaT else np.nan
    have = d.notna().sum(axis=1) >= 4
    # fotowoltaika w ENTSO-E dopiero od wiosny 2020; wcześniej kolumna pusta, nie zero
    d["gen"] = d.sum(axis=1).where(have)
    for c in ("load", "storage_charge", "price", "price_de", "price_cz", "price_se4", "load_fc", "solar_fc",
              "wind_onshore_fc", "wind_offshore_fc", *[f"flow_{b}" for b in BORDERS]):
        d[c] = raw[c] if c in raw else np.nan
    d["price"] = d.price.where(d.index >= PRICE_FROM)
    d["wind"] = d[[c for c in ("wind_onshore", "wind_offshore") if c in d]].sum(axis=1, min_count=1)
    d["wind_fc"] = d[["wind_onshore_fc", "wind_offshore_fc"]].sum(axis=1, min_count=1)
    if "solar" not in d:
        d["solar"] = np.nan
    d["resid"] = d.load - d.wind - d.solar.fillna(0)
    d["resid_fc"] = d.load_fc - d.wind_fc - d.solar_fc.fillna(0)
    fl = d[[f"flow_{b}" for b in BORDERS]]
    d["imp"] = fl.sum(axis=1, min_count=4)
    loc = d.index.tz_convert(TZ)
    d["date"] = loc.strftime("%Y-%m-%d")
    d["month"] = d.date.str[:7]
    d["y"], d["m"], d["h"], d["wd"] = loc.year, loc.month, loc.hour, loc.weekday
    return d


def tb(s: pd.Series, n: int) -> float:
    v = np.sort(s.dropna().to_numpy())
    return float(v[-n:].mean() - v[:n].mean()) if len(v) >= 20 else np.nan


def daily(d: pd.DataFrame) -> pd.DataFrame:
    g = d.groupby("date")
    o = pd.DataFrame({"base": g.price.mean(), "n": g.price.count(), "min": g.price.min(), "max": g.price.max(),
                      "neg": g.price.apply(lambda s: int((s < 0).sum())), "tb2": g.price.apply(tb, n=2), "tb4": g.price.apply(tb, n=4)})
    wd = pd.to_datetime(o.index).weekday
    pk = d[(d.h >= 8) & (d.h < 20)].groupby("date").price.mean().reindex(o.index)
    op = d[(d.h < 8) | (d.h >= 20)].groupby("date").price.mean()
    o["day"], o["night"] = pk, op
    o["peak"] = pk.where(wd < 5)
    for k in ("price_de", "price_cz", "price_se4", "load", "wind", "solar", "resid", "load_fc", "wind_fc", "solar_fc", "resid_fc", "imp",
              *[f"flow_{b}" for b in BORDERS], *[s for s in SOURCES if s in d and s != "solar"]):
        o[k] = g[k].mean().where(g[k].count() >= 20)
    o.loc[o.n < 20, ["base", "min", "max", "tb2", "tb4", "day", "night", "peak"]] = np.nan
    return o


# ---------- capture price ----------

def capture(d: pd.DataFrame, by) -> pd.DataFrame:
    """Tabela: okres × (base, capture i wolumen każdego źródła). Okres bez min. 80% godzin danych źródła – puste."""
    p = d.price
    keys = d[by]
    out = pd.DataFrame({"base": p.groupby(keys).mean(), "hours": p.groupby(keys).count()})
    size = p.groupby(keys).size()
    for s in CAPTURE:
        if s not in d:
            continue
        q = d[s].clip(lower=0).where(p.notna())
        w = q.groupby(keys).sum(min_count=1)
        cov = d[s].notna().groupby(keys).mean()
        c = (q * p).groupby(keys).sum(min_count=1) / w.where(w > 0)
        ok = (cov >= 0.8) & (q.groupby(keys).mean() >= MIN_MW)
        out[s] = c.where(ok)
        out[f"{s}_gwh"] = (d[s].groupby(keys).mean() * size / 1000).where(cov >= 0.8)
    neg = (p < 0).groupby(keys).sum()
    out["neg"] = neg
    for s in ("solar", "wind"):
        if s in d:
            q = d[s].clip(lower=0).where(p.notna())
            out[f"{s}_negshare"] = 100 * q.where(p < 0, 0).groupby(keys).sum() / q.groupby(keys).sum().where(lambda x: x > 0)
    return out


def capture_block(d: pd.DataFrame, today: pd.Timestamp) -> dict:
    m = capture(d, "month")
    full = d.groupby("month").size()
    m = m[m.hours >= 0.9 * full]
    y = capture(d, "y")
    y = y[y.hours >= 24 * 60]
    names = [s for s in CAPTURE if s in m]
    # rok, w którym ceny zaczynają się później (2017: od marca) – etykieta z pierwszym miesiącem
    fm = d[d.price.notna()].groupby("y").m.min()
    part = [int(fm[k]) if fm[k] > 1 else None for k in y.index]

    def tab(t, idx):
        return {"idx": idx, "base": rl(t.base, 2), "neg": rl(t.neg, 0),
                "cp": {s: rl(t[s], 2) for s in names}, "gwh": {s: rl(t[f"{s}_gwh"], 0) for s in names},
                "negshare": {s: rl(t[f"{s}_negshare"], 1) for s in ("solar", "wind") if f"{s}_negshare" in t}}
    last12 = d[d.index >= d.index.max() - pd.Timedelta(days=365)].assign(k="12m")
    return {"sources": names, "month": tab(m, list(m.index)), "year": {**tab(y, [int(v) for v in y.index]), "from": part},
            "last12": tab(capture(last12, "k"), ["12m"]), "partial_year": int(today.year), "partial_month": today.strftime("%Y-%m")}


# ---------- profile ----------

def profile_block(d: pd.DataFrame) -> dict:
    """Profile 12 miesięcy × 24 godziny. Rok niepełny pomijany; „3 lata” = średnia z ostatnich 3 pełnych lat (rok = 1)."""
    out = {"years": {}, "series": {}}
    items = [s for s in ("solar", "wind_onshore", "wind_offshore", "gas", "hard_coal", "lignite", "biomass", "hydro", "load", "resid", "price") if s in d]
    now = d.index.max()
    last12 = d[d.index > now - pd.Timedelta(days=365)]
    for s in items:
        res = {}
        ok_years = []
        for y, g in d.groupby("y"):
            if g[s].notna().mean() < 0.95 or len(g) < 8700:
                continue
            ok_years.append(int(y))

        def shape(g):
            t = g.pivot_table(index="m", columns="h", values=s, aggfunc="mean").reindex(index=range(1, 13), columns=range(24))
            # średnia roczna z miesięcy ważona liczbą dni – nie zależy od luk
            days = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
            avg = float((t.mean(axis=1).to_numpy() * days).sum() / days.sum()) if t.notna().all().all() else np.nan
            return t, avg
        for y in ok_years[-6:]:
            t, a = shape(d[d.y == y])
            if np.isfinite(a) and a:
                res[str(y)] = {"avg": r(a, 1), "f": [rl(row / a, 3) for row in t.to_numpy()]}
        l3 = [res[str(y)]["f"] for y in ok_years[-3:] if str(y) in res]
        if l3:
            res["std"] = {"years": [y for y in ok_years[-3:] if str(y) in res], "f": np.round(np.mean(np.array(l3, dtype=float), axis=0), 3).tolist()}
        t, a = shape(last12)
        if np.isfinite(a) and a:
            res["12m"] = {"avg": r(a, 1), "f": [rl(row / a, 3) for row in t.to_numpy()]}
        if res:
            out["series"][s] = res
    # kształt ceny w dobie w kolejnych latach (% base roku)
    pr = {}
    for y, g in d.groupby("y"):
        if g.price.notna().sum() >= 24 * 300:
            h = g.groupby("h").price.mean()
            pr[int(y)] = rl(100 * h / g.price.mean(), 1)
    out["price_shape"] = pr
    return out


# ---------- miks ----------

def mix_block(d: pd.DataFrame) -> dict:
    src = [s for s in SOURCES if s in d]
    cols = src + ["load", "imp", "price"]
    act = d[d.gen.notna()]
    last = act.index.max()
    a = (last - pd.Timedelta(days=9)).tz_convert(TZ).normalize()
    h = d[(d.index >= a) & (d.index <= last)]          # od północy, żeby podpisy osi wypadały na początku dób
    hourly = {"start": h.index[0].strftime("%Y-%m-%dT%H:%MZ"), "n": len(h), "v": {c: rl(h[c], 1 if c == "price" else 0) for c in cols}}
    g = d.groupby("date")
    dd = g[src + ["load", "imp", "gen"]].mean() * g.size().to_numpy()[:, None] / 1000
    good = g.gen.count() >= 20
    dd = dd[good].tail(400)
    day = {"idx": list(dd.index), "v": {c: rl(dd[c], 1) for c in src + ["load", "imp"]}}

    def agg(key, min_share):
        gg = d.groupby(key)
        t = gg[src + ["load", "imp", "gen"]].mean() * gg.size().to_numpy()[:, None] / 1e6
        cov = gg.gen.count() / gg.size()
        t = t[cov >= min_share]
        for s in src:
            t[s] = t[s].where(gg[s].count().reindex(t.index) >= (0.3 if s in ("wind_offshore", "solar") else 0.5) * gg.size().reindex(t.index))
        return {"idx": [x if isinstance(x, str) else int(x) for x in t.index], "v": {c: rl(t[c], 3) for c in src + ["load", "imp", "gen"]}}
    # r/r w tym samym oknie: od 1 stycznia do ostatniej pełnej doby
    ld = pd.Timestamp(dd.index[-1])
    ytd = {}
    for y in (ld.year, ld.year - 1):
        end = f"{y}-{ld:%m-%d}"
        x = d[(d.date >= f"{y}-01-01") & (d.date <= end)]
        ytd[y] = {c: r(x[c].mean() * len(x) / 1e6, 2) for c in src + ["load", "imp", "gen"]}
    fl = d.groupby("month")[[f"flow_{b}" for b in BORDERS]].mean().mul(d.groupby("month").size(), axis=0) / 1000
    fl = fl.tail(36)
    return {"sources": {s: SOURCES[s] for s in src}, "hourly": hourly, "daily": day, "monthly": agg("month", 0.9), "yearly": agg("y", 0.95),
            "ytd": {"to": dd.index[-1], "years": [ld.year, ld.year - 1], "v": {str(k): v for k, v in ytd.items()}},
            "borders": {"names": BORDERS, "idx": list(fl.index), "v": {b: rl(fl[f"flow_{b}"], 0) for b in BORDERS}}}


# ---------- cenotwórczość ----------

class Curve:
    """Cena jako funkcja obciążenia rezydualnego z ostatnich tygodni: mediana ważona (jądro 0,9 GW, połowa wagi co 14 dni,
    osobno godziny dzienne/szczytowe przez dodatkową wagę podobnej pory), plus poprawka poziomu z ostatnich 2 dób."""

    def __init__(self, resid, price, hour, age_days, bw=900.0, half=14.0):
        ok = np.isfinite(resid) & np.isfinite(price)
        self.x, self.p, self.h = resid[ok], price[ok], hour[ok]
        self.w = 0.5 ** (age_days[ok] / half)
        self.bw = bw
        self.level = 0.0
        rec = age_days[ok] <= 2
        if rec.sum() >= 20:
            self.level = 0.6 * float(np.median(self.p[rec] - self.raw(self.x[rec], self.h[rec])))

    def raw(self, x, h):
        x, h = np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(h, float))
        out = np.full(len(x), np.nan)
        lo, hi = np.quantile(self.x, [0.005, 0.995])
        for i, (xi, hi_) in enumerate(zip(np.clip(x, lo, hi), h)):
            if not np.isfinite(xi):
                continue
            dh = np.abs(self.h - hi_)
            dh = np.minimum(dh, 24 - dh)
            k = self.w * np.exp(-0.5 * ((self.x - xi) / self.bw) ** 2) * np.exp(-0.5 * (dh / 3.0) ** 2)
            o = np.argsort(self.p)
            c = np.cumsum(k[o])
            if c[-1] <= 1e-9:
                continue
            out[i] = self.p[o][np.searchsorted(c, 0.5 * c[-1])]
        return out

    def __call__(self, x, h):
        return self.raw(x, h) + self.level


def fit_curve(d: pd.DataFrame, day: str, window: int = 56) -> Curve | None:
    """Krzywa znana przed aukcją na dzień `day`: tylko doby wcześniejsze."""
    a = (pd.Timestamp(day) - pd.Timedelta(days=window)).strftime("%Y-%m-%d")
    t = d[(d.date >= a) & (d.date < day) & d.price.notna() & d.resid_fc.notna()]
    if len(t) < 24 * 21:
        return None
    age = (pd.Timestamp(day) - pd.to_datetime(t.date)).dt.days.to_numpy(float) - 1
    return Curve(t.resid_fc.to_numpy(float), t.price.to_numpy(float), t.h.to_numpy(float), age)


def backtest(d: pd.DataFrame, days: int = 45, leads=(1, 3, 5)) -> dict:
    """Błąd bazowej ceny dobowej: krzywa + prognoza zapotrzebowania/wiatru/PV z dnia poprzedniego; odniesienie – cena sprzed `lead` dni.
    Prognoza zapotrzebowania i OZE na dalsze dni ma w praktyce większy błąd niż tu użyta (na dzień następny)."""
    dl = d.groupby("date").price.agg(["mean", "count"])
    ok = list(dl.index[dl["count"] >= 23])[-days:]
    out = {}
    for L in leads:
        e, b = [], []
        for x in ok:
            known = (pd.Timestamp(x) - pd.Timedelta(days=L - 1)).strftime("%Y-%m-%d")
            c = fit_curve(d, known)
            g = d[d.date == x]
            if c is None or g.resid_fc.notna().sum() < 23:
                continue
            f = np.nanmean(c(g.resid_fc.to_numpy(float), g.h.to_numpy(float)))
            prev = (pd.Timestamp(x) - pd.Timedelta(days=L)).strftime("%Y-%m-%d")
            if prev in dl.index and np.isfinite(f) and dl.loc[prev, "count"] >= 23:
                e.append(f - dl.loc[x, "mean"])
                b.append(dl.loc[prev, "mean"] - dl.loc[x, "mean"])
        if e:
            out[str(L)] = {"mae": r(np.mean(np.abs(e)), 1), "bias": r(np.mean(e), 1), "naive": r(np.mean(np.abs(b)), 1), "n": len(e)}
    return out


def _bucket(p: pd.Series, s: dict) -> pd.Series:
    """Przybliżenie: z kosztem której technologii zrównana jest cena godziny (progi w połowie między kosztami)."""
    lig, coal, gas = s["lignite"], s["coal"], s["gas"]
    lo, hi = sorted((coal, gas))
    first, second = ("coal", "gas") if coal <= gas else ("gas", "coal")
    lab = pd.Series("above", index=p.index)
    lab[p <= 1.15 * hi] = second
    lab[p <= (lo + hi) / 2] = first
    lab[p <= (lig + lo) / 2] = "lignite"
    lab[p <= 0.75 * lig] = "res"
    lab[p <= 0] = "neg"
    return lab.where(p.notna())


def drivers_block(d: pd.DataFrame, dl: pd.DataFrame, fm: pd.DataFrame, cur: dict, ttf: pd.Series) -> dict:
    # chmura punktów: ostatnie 45 dni
    days = sorted(d.date[d.price.notna() & d.resid_fc.notna()].unique())
    last = days[-1]
    a = days[max(0, len(days) - 45)]
    t = d[(d.date >= a) & d.price.notna() & d.resid_fc.notna()]
    scat = {"x": rl(t.resid_fc / 1000, 2), "p": rl(t.price, 1), "h": [int(v) for v in t.h], "last": [int(v == last) for v in t.date], "from": a, "to": last}
    c = fit_curve(d, (pd.Timestamp(last) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
    if c is not None:
        xs = np.linspace(np.quantile(c.x, .01), np.quantile(c.x, .99), 24)
        scat["curve"] = {"x": rl(xs / 1000, 2), "day": rl(c(xs, np.full(24, 12.0)), 1), "eve": rl(c(xs, np.full(24, 18.0)), 1)}
    # miesięczne koszty krańcowe i spready
    g = d.groupby("month")
    m = pd.DataFrame({"base": g.price.mean(), "cnt": g.price.count() / g.size(), "de": g.price_de.mean(), "cz": g.price_cz.mean(), "se4": g.price_se4.mean(),
                      "tb2": dl.groupby(dl.index.str[:7]).tb2.mean(), "tb4": dl.groupby(dl.index.str[:7]).tb4.mean(),
                      "neg": g.price.apply(lambda s: int((s < 0).sum())), "resid": g.resid.mean() / 1000})
    m = m[m.cnt >= 0.5]
    cw = {}
    for k in ("price_de", "price_cz"):
        z = d[[k, "price", "month"]].dropna()
        cw[k] = (100 * ((z[k] - z.price).abs() <= 1).groupby(z.month).mean()).reindex(m.index)
    costs, buckets = [], {}
    fm2 = fm.reindex(m.index).copy() if len(fm) else pd.DataFrame(index=m.index, columns=["gas", "coal", "eua", "eurusd"], dtype=float)
    if len(ttf):
        td = ttf.groupby(ttf.index.str[:7]).agg(["mean", "count"])
        for k, v in td.iterrows():
            if k in fm2.index and pd.isna(fm2.loc[k, "gas"]) and v["count"] >= 5:
                fm2.loc[k, "gas"] = v["mean"]
    fm2[["coal", "eurusd"]] = fm2[["coal", "eurusd"]].ffill(limit=2)
    for k in m.index:
        s = fuel.srmc(*(fm2.loc[k, c] for c in ("gas", "coal", "eua", "eurusd")))
        costs.append(s)
        if all(v is not None for v in s.values()):
            b = _bucket(d.price[d.month == k], s).value_counts(normalize=True) * 100
            buckets[k] = {q: r(b.get(q, 0), 1) for q in ("neg", "res", "lignite", "coal", "gas", "above")}
    cs = pd.DataFrame(costs, index=m.index, dtype=float)
    monthly = {"idx": list(m.index), **{k: rl(m[k], 1) for k in ("base", "de", "cz", "se4", "tb2", "tb4", "resid")}, "neg": rl(m.neg, 0),
               "gas": rl(cs.gas, 1), "coal": rl(cs.coal, 1), "lignite": rl(cs.lignite, 1),
               "css": rl(m.base - cs.gas, 1), "cds": rl(m.base - cs.coal, 1),
               "ihr": rl(m.base / fm2.gas.astype(float), 2), "ttf": rl(fm2.gas.astype(float), 1), "eua": rl(fm2.eua.astype(float), 1),
               "conv_de": rl(cw["price_de"], 0), "conv_cz": rl(cw["price_cz"], 0)}
    bk = {"idx": list(buckets), "v": {q: [buckets[k][q] for k in buckets] for q in ("neg", "res", "lignite", "coal", "gas", "above")}}
    return {"scatter": scat, "monthly": monthly, "buckets": bk}


def daily_block(dl: pd.DataFrame, cur: dict, ttf: pd.Series, n: int = 60) -> dict:
    x = dl[dl.base.notna()].tail(n)
    gas = ttf.reindex(sorted(set(ttf.index) | set(x.index))).ffill(limit=4).reindex(x.index) if len(ttf) else pd.Series(np.nan, index=x.index)
    co2 = _co2().reindex(sorted(set(_co2().index) | set(x.index))).ffill(limit=6).reindex(x.index)
    co2 = co2.fillna(cur.get("eua") if cur.get("eua") else np.nan)
    sg = gas / fuel.EFF_GAS + co2 * fuel.EF_GAS / fuel.EFF_GAS
    sc = pd.Series([fuel.srmc(None, cur.get("coal"), e, cur.get("eurusd"))["coal"] for e in co2], index=x.index, dtype=float)
    return {"idx": list(x.index), **{k: rl(x[k], 1) for k in ("base", "peak", "day", "night", "min", "max", "tb2", "tb4")}, "neg": rl(x.neg, 0),
            "de": rl(x.price_de, 1), "cz": rl(x.price_cz, 1), "se4": rl(x.price_se4, 1),
            **{k: rl(x[k] / 1000, 2) for k in ("load_fc", "wind_fc", "solar_fc", "resid_fc", "load", "wind", "solar", "resid", "imp")},
            "gas": rl(sg, 1), "coal": rl(sc, 1), "ttf": rl(gas, 1), "eua": rl(co2, 1), "css": rl(x.base - sg, 1), "cds": rl(x.base - sc, 1)}


def _co2() -> pd.Series:
    p = pse.FOLDER / "co2.csv"
    return pd.read_csv(p, index_col=0).iloc[:, 0] if p.exists() else pd.Series(dtype=float)


def today_block(d: pd.DataFrame, dl: pd.DataFrame) -> dict:
    """Ostatnie 3 doby z ceną: godzinowo ceny (PL, DE, CZ, SE4) i prognozy z aukcji; rozkład zmiany ceny dobowej."""
    days = list(dl.index[dl.base.notna()])[-3:]
    out = {"days": days, "h": {}}
    for x in days:
        g = d[d.date == x]
        out["h"][x] = {"hr": [int(v) for v in g.h], **{k: rl(g[k], 1) for k in ("price", "price_de", "price_cz", "price_se4")},
                       **{k: rl(g[k] / 1000, 2) for k in ("load_fc", "wind_fc", "solar_fc", "resid_fc")}}
    # rozkład zmian: cena(D) − cena(D−1), cena(D) − średnia z 7 poprzednich dni
    c = fit_curve(d, days[-1])
    dec = []
    if c is not None:
        f = {}
        for x in list(dl.index[dl.base.notna()])[-8:]:
            g = d[d.date == x]
            v = c.raw(g.resid_fc.to_numpy(float), g.h.to_numpy(float))
            f[x] = float(np.nanmean(v)) if np.isfinite(v).sum() >= 20 else np.nan
        ks = list(f)
        D = ks[-1]
        for lab, ref in (("dzień wcześniej", ks[-2:-1]), ("średnia z 7 poprzednich dni", ks[:-1])):
            pr = dl.loc[ref, "base"].mean()
            fr = np.nanmean([f[k] for k in ref])
            dp, dr = dl.loc[D, "base"] - pr, f[D] - fr
            dec.append({"ref": lab, "day": D, "delta": r(dp), "resid": r(dr), "rest": r(dp - dr),
                        "d_load": r((dl.loc[D, "load_fc"] - dl.loc[ref, "load_fc"].mean()) / 1000, 2),
                        "d_wind": r((dl.loc[D, "wind_fc"] - dl.loc[ref, "wind_fc"].mean()) / 1000, 2),
                        "d_solar": r((dl.loc[D, "solar_fc"] - dl.loc[ref, "solar_fc"].mean()) / 1000, 2),
                        "d_de": r(dl.loc[D, "price_de"] - dl.loc[ref, "price_de"].mean())})
    out["why"] = dec
    return out


# ---------- perspektywa ----------

def _ridge(X, y, w, lam=1e-3):
    A = X.T @ (X * w[:, None])
    return np.linalg.solve(A + lam * np.eye(X.shape[1]) * np.trace(A) / X.shape[1], X.T @ (w * y))


def res_models(d: pd.DataFrame, wx: pd.DataFrame, hist: pd.DataFrame) -> pd.DataFrame:
    """Wiatr i słońce (MW, godzinowo) z trzech modeli pogody: regresja produkcji na cechy pogody z ostatnich miesięcy (ERA5 + analiza)."""
    if wx.empty or hist.empty:
        return pd.DataFrame()
    h = hist.join(d[["wind", "solar"]], how="inner").dropna(subset=["cf_on"])
    end = h.index.max()
    out = []
    hw = h[(h.index > end - pd.Timedelta(days=150)) & h.wind.notna()]
    hs = h[(h.index > end - pd.Timedelta(days=90)) & h.solar.notna()]
    if len(hw) < 1000 or len(hs) < 1000:
        return pd.DataFrame()
    X = lambda q: np.column_stack([np.ones(len(q)), q.cf_on, q.cf_on ** 2, q.cf_on ** 3, q.cf_off.fillna(0)])  # noqa: E731
    bw = _ridge(X(hw), hw.wind.to_numpy(float), 0.5 ** ((end - hw.index).days.to_numpy(float) / 60), 1e-7)
    kS = float((hs.solar * hs.ghi).sum() / (hs.ghi ** 2).sum())
    for m, q in wx.groupby("model"):
        w = pd.DataFrame({"model": m, "wind": np.clip(X(q) @ bw, 0, None), "solar": np.clip(kS * q.ghi.to_numpy(float), 0, None), "temp": q.temp}, index=q.index)
        # modele różnią się systematycznie siłą wiatru – korekta na produkcji z ostatnich 2 tygodni (najwyżej ±40%)
        for k in ("wind", "solar"):
            j = pd.concat([w[k], d[k]], axis=1, keys=["m", "a"]).dropna()
            if len(j) >= 120 and j.m.sum() > 0 and m != "n":
                w[k] *= float(np.clip(j.a.sum() / j.m.sum(), 0.6, 1.4))
        out.append(w)
    return pd.concat(out)


def outlook_block(d: pd.DataFrame, dl: pd.DataFrame) -> dict:
    p = pse.FOLDER / "plan.csv"
    out: dict = {}
    today = pd.Timestamp.now(tz=TZ).strftime("%Y-%m-%d")
    wx, hist = pl_weather.read_forecast(), pl_weather.read_history()
    rm = res_models(d, wx, hist) if len(wx) else pd.DataFrame()
    if len(rm):
        rm["date"] = rm.index.tz_convert(TZ).strftime("%Y-%m-%d")
        g = rm.groupby(["model", "date"])
        t = g[["wind", "solar", "temp"]].mean()[g.size() >= 23].reset_index()
        t = t[t.date >= today]
        ds = sorted(t.date.unique())
        # norma: średnia ERA5 z tych samych dni kalendarza (±7 dni) przeliczona obecnym modelem
        out["models"] = {"idx": ds, **{m: {"wind": rl(q.set_index("date").wind.reindex(ds) / 1000, 2), "solar": rl(q.set_index("date").solar.reindex(ds) / 1000, 2),
                                          "temp": rl(q.set_index("date").temp.reindex(ds), 1)} for m, q in t.groupby("model")}}
        hh = hist.copy()
        loc = hh.index.tz_convert(TZ)
        hh["doy"], hh["y"] = loc.dayofyear, loc.year
        w = hist[["cf_on", "cf_off", "ghi", "temp"]].assign(model="n")
        nn = res_models(d, w, hist)
        norm = {"wind": [], "solar": [], "temp": []}
        for x in ds:
            k = pd.Timestamp(x).dayofyear
            dist = np.abs(hh.doy.to_numpy() - k)
            sel = np.minimum(dist, 366 - dist) <= 7
            q = nn[sel]
            norm["wind"].append(r(q.wind.mean() / 1000, 2)); norm["solar"].append(r(q.solar.mean() / 1000, 2)); norm["temp"].append(r(q.temp.mean(), 1))
        out["norm"] = {**norm, "years": f"{int(hh.y.min())}–{int(hh.y.max())}"}
    if p.exists():
        pl = pd.read_csv(p, index_col="utc")
        pl.index = pd.to_datetime(pl.index, utc=True)
        loc = pl.index.tz_convert(TZ)
        pl["h"], pl["date"] = loc.hour, loc.strftime("%Y-%m-%d")
        pl["resid"] = pl.load - pl.wind - pl.solar
        priced = set(dl.index[dl.base.notna()])
        c = fit_curve(d, (pd.Timestamp(max(priced)) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")) if priced else None
        # plan PSE i prognoza ENTSO-E mają różne definicje zapotrzebowania – poprawka z dni wspólnych
        j = pl.join(d[["resid_fc"]], how="inner").dropna(subset=["resid_fc", "resid"])
        shift = float((j.resid_fc - j.resid).median()) if len(j) >= 12 else 0.0
        rows = []
        for x, g in pl.groupby("date"):
            if len(g) < 23 or x < today:
                continue
            est = c(g.resid.to_numpy(float) + shift, g.h.to_numpy(float)) if c is not None and x not in priced else np.full(len(g), np.nan)
            wd = pd.Timestamp(x).weekday()
            dayh = ((g.h >= 8) & (g.h < 20)).to_numpy()
            rows.append({"date": x, "load": r(g.load.mean() / 1000, 2), "wind": r(g.wind.mean() / 1000, 2), "solar": r(g.solar.mean() / 1000, 2),
                         "resid": r(g.resid.mean() / 1000, 2), "resid_max": r(g.resid.max() / 1000, 2), "exchange": r(g.exchange.mean() / 1000, 2),
                         "margin": r((g.surplus - g.reserve).min() / 1000, 2), "margin_h": int(g.h.iloc[int(np.argmin((g.surplus - g.reserve).to_numpy()))]),
                         "base": r(np.nanmean(est)) if np.isfinite(est).any() else None, "day": r(np.nanmean(est[dayh])) if np.isfinite(est).any() else None,
                         "night": r(np.nanmean(est[~dayh])) if np.isfinite(est).any() else None, "wd": wd,
                         "actual": r(dl.base.get(x)) if x in priced else None})
        out["plan"] = {"published": str(pl.published.max())[:16], "shift": r(shift / 1000, 2), "rows": rows}
        pr = pse.FOLDER / "plan_runs.csv"
        if pr.exists():
            q = pd.read_csv(pr)
            q["d"] = q.issued.str[:10]
            iss = sorted(q.d.unique())
            if len(iss) >= 2:
                a, b = (q[q.d == i].drop_duplicates("date", keep="last").set_index("date") for i in (iss[-2], iss[-1]))
                k = sorted(set(a.index) & set(b.index))
                out["plan"]["change"] = {"from": iss[-2], "rows": {x: {c_: r((b.loc[x, c_] - a.loc[x, c_]) / 24, 2) for c_ in ("load", "wind", "solar")} for x in k}}
    out["backtest"] = backtest(d)
    return out


# ---------- rynek bilansujący, niedostępności ----------

def balance_block(d: pd.DataFrame) -> dict:
    b = pse.read_balance()
    if b.empty:
        return {}
    j = b.join(d[["price", "date", "month"]], how="left").dropna(subset=["date"])
    fxd = _fx_daily()
    rate = fxd.reindex(sorted(set(fxd.index) | set(j.date))).ffill().reindex(j.date).to_numpy() if len(fxd) else np.full(len(j), np.nan)
    j["cen_eur"] = j.cen / rate
    for c in ("wi_rb", "wi_rn", "pv_rb", "pv_rn"):
        if c not in j:
            j[c] = 0.0
    # PSE podaje redukcje ze znakiem minus; „bilans” i „sieć” razem
    j["wred"], j["pred"] = j[["wi_rb", "wi_rn"]].abs().sum(axis=1), j[["pv_rb", "pv_rn"]].abs().sum(axis=1)
    g = j.groupby("date")
    dd = pd.DataFrame({"cen": g.cen_eur.mean(), "da": g.price.mean(), "max": g.cen_eur.max(), "min": g.cen_eur.min(), "sk": g.sk.mean() / 1000, "n": g.cen.count()})
    dd = dd[dd.n >= 23].tail(45)
    m = j.groupby("month")
    mm = pd.DataFrame({"cen": m.cen_eur.mean(), "da": m.price.mean(), "wr": m.wred.sum() / 1000, "pr": m.pred.sum() / 1000, "absd": (j.cen_eur - j.price).abs().groupby(j.month).mean()})
    f = lambda t, n1=1: {c: rl(t[c], n1) for c in t if c != "n"}  # noqa: E731
    return {"daily": {"idx": list(dd.index), **f(dd, 2)}, "monthly": {"idx": list(mm.index), **f(mm)}}


def _fx_daily() -> pd.Series:
    p = store.DATA / "pl" / "eurpln.csv"
    return pd.read_csv(p, index_col=0).iloc[:, 0] if p.exists() else pd.Series(dtype=float)


def outages_block() -> dict:
    p = store.DATA / "pl" / "outages.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


# ---------- całość ----------

def block(log: list | None = None, ttf: pd.Series | None = None) -> dict:
    log = log if log is not None else []
    raw = pl_market.read()
    if raw.empty or "price" not in raw:
        return {}
    d = prepare(raw)
    dl = daily(d)
    ttf = fuel.ttf_daily(log) if ttf is None else ttf
    cur = fuel.current(log, ttf)
    out = {"fuel": cur, "errors": []}
    today = pd.Timestamp.now(tz=TZ)
    for k, fn in (("today", lambda: today_block(d, dl)), ("daily", lambda: daily_block(dl, cur, ttf)),
                  ("drivers", lambda: drivers_block(d, dl, fuel.read(), cur, ttf)), ("mix", lambda: mix_block(d)),
                  ("capture", lambda: capture_block(d, today)), ("profiles", lambda: profile_block(d)),
                  ("outlook", lambda: outlook_block(d, dl)), ("balance", lambda: balance_block(d)), ("outages", outages_block)):
        try:
            out[k] = fn()
        except Exception as e:
            out["errors"].append(f"{k}: {type(e).__name__}: {str(e)[:160]}")
            log.append(f"PL {k}: {type(e).__name__}: {str(e)[:160]}")
    act = d.index[d.gen.notna()]
    out["asof"] = {"price": dl.index[dl.base.notna()][-1], "gen": act.max().tz_convert(TZ).strftime("%Y-%m-%d %H:%M") if len(act) else None,
                   "first": str(d.date.iloc[0])}
    return out


def _n(v, n=1, sign=False):
    t = f"{abs(v):.{n}f}".replace(".", ",")
    return ("−" if v < 0 else "+" if sign else "") + t


def brief(p: dict) -> dict:
    """Skrót Polski do brief.json i wiadomości porannej: gotowe zdania z datą i jednostką oraz same liczby."""
    dd = p.get("daily") or {}
    if not dd.get("idx"):
        return {}
    i = len(dd["idx"]) - 1
    g = lambda k, j=i: dd[k][j] if dd.get(k) and j >= 0 else None  # noqa: E731
    day = lambda s: f"{s[8:10]}.{s[5:7]}"  # noqa: E731
    out = {"doba": dd["idx"][i], **{k: g(k) for k in ("base", "peak", "min", "max", "tb2", "neg", "de", "cz", "resid_fc", "wind_fc", "css", "cds")}}
    z = [f"Polska, base {day(dd['idx'][i])}: {_n(g('base'))} EUR/MWh"
         + (f" ({_n(g('base') - g('base', i - 1), sign=True)} wobec poprzedniej doby)" if g("base", i - 1) is not None else "")
         + (f", {_n(g('base') - g('de'), sign=True)} EUR/MWh wobec Niemiec" if g("de") is not None else "") + "."]
    if g("css") is not None and g("cds") is not None:
        z.append(f"Czysty spread base w Polsce: gaz {_n(g('css'), 0, True)}, węgiel {_n(g('cds'), 0, True)} EUR/MWh.")
    c = p.get("capture") or {}
    m = c.get("month") or {}
    if m.get("idx") and "solar" in m.get("cp", {}):
        k = len(m["idx"]) - (2 if m["idx"][-1] == c.get("partial_month") and len(m["idx"]) > 1 else 1)
        parts = [f"{lab} {_n(100 * m['cp'][s][k] / m['base'][k], 0)}%" for s, lab in (("solar", "fotowoltaika"), ("wind_onshore", "wiatr na lądzie"))
                 if m["cp"].get(s) and m["cp"][s][k] is not None and m["base"][k]]
        if parts:
            z.append(f"Capture rate w Polsce, {m['idx'][k][5:]}.{m['idx'][k][:4]}: " + ", ".join(parts) + " ceny base.")
    out["zdania"] = z
    if p.get("errors"):
        out["bledy"] = p["errors"]
    return out
