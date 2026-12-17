"""B-20261216-2: spóźniony cron nocny po 12:30 UTC liczy popołudnie; B-20261216-3: przerwa Elexon widoczna 45 dni."""
import datetime as dt

import numpy as np
import pandas as pd

from mixtracker import elexon
from tests.test_workflow import WF, _repo, _step, _today, _wf


def _gate_out(script, cwd, **env):
    import os
    import subprocess
    out = cwd / "gh_output"
    out.write_text("")
    subprocess.run(["bash", "-e", "-c", script], cwd=cwd, check=True,
                   env={**os.environ, "GITHUB_OUTPUT": str(out), **env}, capture_output=True)
    return dict(line.split("=", 1) for line in out.read_text().split())


def test_late_night_cron_runs_afternoon(tmp_path):
    wf, _ = _wf("daily.yml")
    script = _step(wf, "update", "need")["run"]
    t = _today().isoformat()
    tomorrow = (_today() + dt.timedelta(days=1)).isoformat()
    night = _repo(tmp_path / "a", [f"Dane z {t}"], prices={"PL": t})
    o = _gate_out(script, night, SCHEDULE="53 0 * * *", GATE_HM="1455")
    assert o["run"] == "1" and o["afternoon"] == "1"
    o = _gate_out(script, night, SCHEDULE="53 0 * * *", GATE_HM="1156")      # przed publikacją cen
    assert o["run"] == "0" and o["afternoon"] == "0"
    o = _gate_out(script, night, SCHEDULE="23 3 * * *", GATE_HM="1455")      # zapas nocny – bez zmian
    assert o["run"] == "0"
    done = _repo(tmp_path / "b", [f"Dane z {t}", f"Dane z {t} (popołudnie)"], prices={"PL": tomorrow})
    o = _gate_out(script, done, SCHEDULE="53 0 * * *", GATE_HM="1455")
    assert o["run"] == "0"


def test_afternoon_flag_used_in_env():
    text = (WF / "daily.yml").read_text(encoding="utf-8")
    for key in ("AFTERNOON:", "SUFFIX:"):
        line = next(x for x in text.splitlines() if x.strip().startswith(key))
        assert "steps.need.outputs.afternoon == '1'" in line


def test_gap_note_45_days():
    idx = pd.date_range(end=pd.Timestamp("2026-12-16"), periods=40, freq="D")
    df = pd.DataFrame({"cov": np.ones(len(idx))}, index=idx)
    df.loc[pd.Timestamp("2026-12-01"):pd.Timestamp("2026-12-02"), "cov"] = 0
    note = elexon.gap_note(df, 0.8)
    assert note and "01.12–02.12" in note
