"""Jednorazowe sprawdzenie źródeł (PSE, Open-Meteo) z serwera GitHub – tylko na gałęzi trader."""
import json, datetime as dt, requests
B="https://api.raporty.pse.pl/api"
out={}
PSE=True
try:
    r=requests.get(B+"/rce-pln",params={"$first":1},timeout=(10,30)); out["pse_test"]=[r.status_code,r.text[:300]]
except Exception as e: out["pse_test"]=str(e)[:300]; PSE=False
try:
    r=requests.get(B+"/$metadata",timeout=(5,30) if PSE else (1,2)); out["meta"]=[r.status_code,r.text[:60000]]
except Exception as e: out["meta"]=str(e)
try:
    r=requests.get(B+"/",timeout=(5,30) if PSE else (1,2)); out["root"]=[r.status_code,r.text[:20000]]
except Exception as e: out["root"]=str(e)
d=(dt.date.today()-dt.timedelta(days=2)).isoformat(); t=(dt.date.today()+dt.timedelta(days=1)).isoformat()
for ep in [] if not PSE else ["his-wlk-cal","rce-pln","crb-rozl","crb-prog","csdac-pln","poze-redoze","kse-load","pk5l-wp","pdgsz","sk","en-rozl","ro-rozl","zmb","cmbp-tp","price-fcst","rce-kb","pdgopkd","his-gen-pal","gen-jw","ogr-oper","przeplywy-mocy","popmb-rmb","kmb-kro-rozl","eb-rozl","unav-pk5l","his-obc","rcco2","rozl-oze","mbu-tu","mbp-tp","kmb-tp"]:
    o={}
    for day in (d,t):
        try:
            r=requests.get(f"{B}/{ep}",params={"$filter":f"business_date eq '{day}'","$first":3},timeout=(8,20))
            o[day]=[r.status_code,r.text[:1500]]
            if r.status_code==404: break
        except Exception as e: o[day]=str(e)[:200]
    out[ep]=o
for name,u,p in [("fc","https://api.open-meteo.com/v1/forecast",{"latitude":"54.9,54.2","longitude":"17.5,16.4","hourly":"wind_speed_100m,wind_gusts_10m,shortwave_radiation,global_tilted_irradiance,temperature_2m,cloud_cover,precipitation,snow_depth","models":"ecmwf_ifs025,icon_eu,gfs_seamless,icon_seamless","forecast_days":8}),
 ("prev","https://previous-runs-api.open-meteo.com/v1/forecast",{"latitude":54.2,"longitude":16.4,"hourly":"wind_speed_100m,wind_speed_100m_previous_day1,wind_speed_100m_previous_day2","past_days":3,"forecast_days":3}),
 ("arch","https://archive-api.open-meteo.com/v1/archive",{"latitude":54.9,"longitude":17.5,"hourly":"wind_speed_100m,shortwave_radiation,temperature_2m","start_date":"2016-01-01","end_date":"2016-01-02"}),
 ("histfc","https://historical-forecast-api.open-meteo.com/v1/forecast",{"latitude":54.9,"longitude":17.5,"hourly":"wind_speed_100m","start_date":"2022-01-01","end_date":"2022-01-02"})]:
    try:
        r=requests.get(u,params=p,timeout=90); out["om_"+name]=[r.status_code,r.text[:3000]]
    except Exception as e: out["om_"+name]=str(e)[:200]
for n,u in [("fred_coal_sa","https://fred.stlouisfed.org/graph/fredgraph.csv?id=PCOALSAUSDM"),("fred_ttf","https://fred.stlouisfed.org/graph/fredgraph.csv?id=PNGASEUUSDM"),("fred_fx","https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXUSEU"),("ngp","https://gasandregistry.eex.com/Gas/NGP/TTF_NGP_60_Days.csv"),("eua","https://public.eex-group.com/eex/eua-auction-report/emission-spot-primary-market-auction-report-2024-data.xlsx"),("instrat","https://energy-api.instrat.pl/api/coal/pscmi_1?all=1"),("prw","https://polskirynekwegla.pl/indeks-pscmi-1")]:
    try:
        r=requests.get(u,timeout=(8,40),headers={"User-Agent":"curl/8.5.0"}); out[n]=[r.status_code,r.text[:300] if "xlsx" not in u else len(r.content),r.text[-500:] if "xlsx" not in u else ""]
    except Exception as e: out[n]=str(e)[:200]
json.dump(out,open("data/pl/probe.json","w"),ensure_ascii=False,indent=1)
