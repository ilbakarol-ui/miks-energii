"""Pogoda dla Polski do zakładek tradera (D-20261226-1): Open-Meteo (CC BY 4.0), trzy modele i historia ERA5.

Punkty i wagi: config/pl_points.csv (przybliżony rozkład mocy wiatrowej i słonecznej oraz ludności).
Cechy godzinowe dla całego kraju (UTC): cf_on, cf_off (wskaźnik wykorzystania mocy z wiatru na 100 m, 0–1),
ghi (W/m²), temp (°C), cloud (%), snow (cm).

data/pl/wx/fc.csv.gz      ostatnia prognoza godzinowa: model, utc, cechy
data/pl/wx/runs.csv       średnie dobowe z kolejnych wydań (do zmian „wydanie do wydania”), ostatnie 45 dni
data/pl/wx/era5-RRRR.csv.gz  historia godzinowa
"""
from __future__ import annotations

import datetime as dt
import time

import numpy as np
import pandas as pd

from . import store
from .pl_market import TZ
from .weather import ARCHIVE_URL, FORECAST_URL, _get, turbine_cf

FOLDER = store.DATA / "pl" / "wx"
POINTS = store.ROOT / "config" / "pl_points.csv"
MODELS = {"ecmwf_ifs025": "ECMWF", "icon_seamless": "ICON", "gfs_seamless": "GFS"}
DAYS = 10
PAST = 14            # wstecz – do kalibracji każdego modelu na rzeczywistej produkcji
RUNS_KEEP = 45
VARS = ["wind_speed_100m", "shortwave_radiation", "temperature_2m", "cloud_cover", "snow_depth"]
FEATURES = ["cf_on", "cf_off", "ghi", "temp", "cloud", "snow"]


def points() -> pd.DataFrame:
    return pd.read_csv(POINTS)


def combine(frames: list[pd.DataFrame], pts: pd.DataFrame) -> pd.DataFrame:
    """Średnie ważone punktów. Punkt bez danych wypada z wagą; godzina bez żadnego punktu = puste."""
    def wavg(col, weight, fn=lambda v: v):
        num = den = 0
        for f, w in zip(frames, pts[weight]):
            if w <= 0 or col not in f:
                continue
            v = pd.Series(fn(f[col].to_numpy(dtype=float)), index=f.index)
            num = v.mul(w).fillna(0) + num
            den = v.notna().mul(w) + den
        if isinstance(den, int):
            return None
        return num / den.where(den >= 0.5 * pts[weight].sum())
    out = {"cf_on": wavg("wind_speed_100m", "wind_on", turbine_cf), "cf_off": wavg("wind_speed_100m", "wind_off", turbine_cf),
           "ghi": wavg("shortwave_radiation", "solar"), "temp": wavg("temperature_2m", "temp"),
           "cloud": wavg("cloud_cover", "solar"), "snow": wavg("snow_depth", "solar", lambda v: v * 100)}
    df = pd.DataFrame({k: v for k, v in out.items() if v is not None})
    df.index.name = "utc"
    return df


def _frames(js: list[dict], cols: list[str], suffix: str = "") -> list[pd.DataFrame]:
    out = []
    for j in js:
        h = j.get("hourly") or {}
        idx = pd.to_datetime(h.get("time", []), utc=True)
        out.append(pd.DataFrame({c: pd.array(h[c + suffix], dtype="float") for c in cols if h.get(c + suffix) is not None}, index=idx))
    return out


def _params(pts, cols):
    return {"latitude": ",".join(f"{v:.2f}" for v in pts.lat), "longitude": ",".join(f"{v:.2f}" for v in pts.lon),
            "hourly": ",".join(cols), "wind_speed_unit": "ms", "timezone": "GMT"}


def update_forecast(log: list, get=_get, now: pd.Timestamp | None = None) -> bool:
    pts = points()
    now = now or pd.Timestamp.now(tz="UTC")
    parts = []
    for m, name in MODELS.items():
        try:
            js = get(FORECAST_URL, {**_params(pts, VARS), "models": m, "forecast_days": DAYS, "past_days": PAST})
            df = combine(_frames(js, VARS), pts).dropna(subset=["temp"])
            if df.empty:
                raise RuntimeError("pusta odpowiedź")
            df.insert(0, "model", name)
            parts.append(df)
        except Exception as e:
            log.append(f"PL pogoda: {name}: {type(e).__name__}: {str(e)[:120]}")
    if not parts:
        return False
    FOLDER.mkdir(parents=True, exist_ok=True)
    df = pd.concat(parts)
    o = df.round(3).copy()
    o.index = o.index.strftime("%Y-%m-%dT%H:%MZ")
    o.index.name = "utc"
    o.to_csv(FOLDER / "fc.csv.gz", compression={"method": "gzip", "mtime": 0})
    # migawka dobowa wydania
    loc = df[df.index >= now.normalize() - pd.Timedelta(days=1)].copy()
    loc["date"] = loc.index.tz_convert(TZ).strftime("%Y-%m-%d")
    g = loc.groupby(["model", "date"])[FEATURES[:4]].agg(["mean", "count"])
    full = g[("temp", "count")] >= 23
    d = g.xs("mean", axis=1, level=1)[full].round(4).reset_index()
    d.insert(0, "issued", now.strftime("%Y-%m-%dT%H:%MZ"))
    p = FOLDER / "runs.csv"
    if p.exists():
        d = pd.concat([pd.read_csv(p), d])
    cut = (now - pd.Timedelta(days=RUNS_KEEP)).strftime("%Y-%m-%dT%H:%MZ")
    d[d.issued >= cut].to_csv(p, index=False)
    return True


def update_history(log: list, since: int | None = None, get=_get, today: dt.date | None = None, pause: float = 62) -> int:
    """ERA5: brakujące lata (od `since`) i ostatnie 30 dni bieżącego roku. Rok × 19 punktów ≈ 500 jednostek limitu Open-Meteo."""
    pts = points()
    today = today or dt.date.today()
    end = today - dt.timedelta(days=6)          # ERA5 ma ok. 5 dni opóźnienia
    FOLDER.mkdir(parents=True, exist_ok=True)
    cols = VARS[:3]
    n = 0
    years = range(since, end.year + 1) if since else [end.year]
    for y in years:
        p = FOLDER / f"era5-{y}.csv.gz"
        a, b = dt.date(y, 1, 1), min(dt.date(y, 12, 31), end)
        old = _read(p) if p.exists() else pd.DataFrame()
        if len(old):
            last = old.index.max().date()
            if last >= b:
                continue
            a = max(a, last - dt.timedelta(days=30))
        try:
            js = get(ARCHIVE_URL, {**_params(pts, cols), "start_date": a.isoformat(), "end_date": b.isoformat()})
            df = combine(_frames(js, cols), pts).dropna(subset=["temp"])
        except Exception as e:
            log.append(f"PL ERA5 {y}: {type(e).__name__}: {str(e)[:120]}")
            continue
        if len(old):
            df = pd.concat([old[~old.index.isin(df.index)], df]).sort_index()
        o = df.round(3).copy()
        o.index = o.index.strftime("%Y-%m-%dT%H:%MZ")
        o.index.name = "utc"
        o.to_csv(p, compression={"method": "gzip", "mtime": 0})
        n += 1
        if len(years) > 1:
            time.sleep(pause)
    return n


def _read(p) -> pd.DataFrame:
    df = pd.read_csv(p, index_col="utc")
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def read_history() -> pd.DataFrame:
    fs = sorted(FOLDER.glob("era5-*.csv.gz"))
    return pd.concat([_read(f) for f in fs]) if fs else pd.DataFrame()


def read_forecast() -> pd.DataFrame:
    p = FOLDER / "fc.csv.gz"
    return _read(p) if p.exists() else pd.DataFrame()


def read_runs() -> pd.DataFrame:
    p = FOLDER / "runs.csv"
    return pd.read_csv(p) if p.exists() else pd.DataFrame()
