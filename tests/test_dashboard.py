"""Study dashboard (07_src/app/dashboard.py) and its read-only data layer (07_src/app/study.py)."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "07_src"))

from app import study  # noqa: E402
from app.io import load_instance  # noqa: E402


def test_headline_numbers_come_from_the_analysis_files():
    h = study.headline()
    s = json.loads((ROOT / "results/main_analysis/summary.json").read_text(encoding="utf-8"))["blocks"]
    assert h["instances"] == {"m3": s["m3"]["instances_present"], "m4": s["m4"]["instances_present"]}
    assert h["fronts_complete"] == {"m3": s["m3"]["front_complete"], "m4": s["m4"]["front_complete"]}
    t = study.table("m3", "summary_estimates")
    row = t[(t.subset == "cv<=0.35") & (t.estimand == "sav_B_pct") & (t.rho == "eq26") & (t.grouping == "all")]
    assert h["saving"]["mean_of_cell_means"] == row.iloc[0].mean_of_cell_means
    assert h["problems"] == 0 and 0 < h["reduction_share"] <= 1


def test_instance_detail_matches_stored_rows():
    d = study.instance_detail("m3", "g0w0c0s000")
    assert len(d["front"]) == sum(r["strategy"] == "FRONT_PT" for r in d["rows"]) >= 1
    assert "Energy-only optimum (B)" in d["refs"] and len(d["per_rho"]) == 11
    assert d["instance"]["instance_id"] == "g0w0c0s000"


def test_study_instance_regenerates_as_app_json():
    inst = load_instance(study.study_instance_dict("m3", "g0w0c0s000"))
    assert (len(inst.jobs), len(inst.machines), inst.T) == (8, 3, 32)


def test_rig_runs_flag_simulated_and_hide_them_by_default(tmp_path):
    run = tmp_path / "results/physical_SIMULATED/x"
    run.mkdir(parents=True)
    (run / "summary.json").write_text(json.dumps({"meta": {"simulated": True}}), encoding="utf-8")
    assert study.rig_runs(tmp_path) == []
    r = study.rig_runs(tmp_path, include_simulated=True)
    assert len(r) == 1 and r[0]["simulated"] is True


def test_documents_list_starts_with_the_key_docs():
    docs = list(study.documents())
    assert docs[:3] == ["MAIN-RESULTS", "DEMO-SCRIPT", "RIG-BUILD"] and "SPEC-003-main-study" in docs


def test_dashboard_renders_and_opens_a_study_instance_in_the_scheduler():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "07_src/app/ui.py"), default_timeout=300).run()
    at.radio(key="view").set_value("Study dashboard").run()
    assert not at.exception
    m = {x.label: x.value for x in at.metric}
    assert m["Instances solved"] == "600" and m["Exact trade-off fronts"].endswith("/600")
    assert any("No rig measurements yet" in i.value for i in at.info)
    at.button(key="open_in_scheduler").click().run()
    assert not at.exception
    assert at.radio(key="view").value == "Scheduler" and at.radio(key="source").value == "From study"
    assert "Peak demand" in {x.label for x in at.metric}
