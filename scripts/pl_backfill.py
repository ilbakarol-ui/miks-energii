"""Jednorazowe uzupełnienie historii Polski: PSE (od 14.06.2024) i Open-Meteo ERA5 (od 2016) – uruchamiane w Actions.

python scripts/pl_backfill.py pse|wx
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mixtracker import pl_weather, pse  # noqa: E402

log: list = []
if sys.argv[1] == "pse":
    print(pse.update(log, pse.START))
else:
    print(pl_weather.update_forecast(log), pl_weather.update_history(log, 2016))
print("\n".join(log))
