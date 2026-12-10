"""Read-only access to everything the project has stored, for the dashboard (07_src/app/dashboard.py).

Nothing here computes new results: every number comes from files written by the study pipeline
(results/main_analysis, results/main_m3, results/main_m4, results/main_run), the rig (results/physical) or the docs.
"""
from __future__ import annotations

import csv
import json
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

BLOCKS = {"m3": "8 × 3 shop (540)", "m4": "12 × 4 shop (60)"}
DESIGN_OF = {"m3": "main-m3", "m4": "main-m4"}
SUBSETS = {"m3": {"cv<=0.35": "CV 0 and 0.35 (main)", "cv=0.75": "CV 0.75 (stress test)"},
           "m4": {"all": "All instances"}}
GROUPINGS = {"all": "Overall", "by_W": "By workload W", "by_gamma": "By peak/off-peak price ratio γ",
             "by_CV": "By machine power spread CV"}
ESTIMANDS = {
    "sav_B_pct": "Saving vs energy-only (%)",
    "sav_Bmin_pct": "Saving vs energy-only min-peak (%)",
    "ach_B_pct": "Achieved saving, all instances (%)",
    "opt_value_pct": "Best rule's extra cost (%)",
    "total_fcfs_c_pct": "Saving vs FCFS (%)",
    "bill_renegotiated_saving_inr": "Monthly saving, renegotiated (₹)",
    "bill_fixed_saving_inr": "Monthly saving, fixed contract (₹)",
}
GRID_RHO = ["1", "2", "5", "14", "50"]


def inr(x, places: int = 2) -> str:
    """Round half up, as the written results do (e.g. the exact median 3.175 shows as 3.18)."""
    from decimal import ROUND_HALF_UP, Decimal
    return f"{Decimal(str(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP):,}"


def rho_label(r: str, rho_inr: Optional[Dict[str, str]] = None) -> str:
    if r in GRID_RHO:
        return f"₹{r}/kW"
    d = r[2:4]
    pf = "0.9" if "pf" in r else "1"
    v = f" = ₹{float(Fraction(rho_inr[r])):.2f}" if rho_inr and r in rho_inr else ""
    return f"KERC, {d} days, PF {pf}{v}"


def available(root: Path = ROOT) -> bool:
    return (root / "results/main_analysis/summary.json").exists()


def summary(root: Path = ROOT) -> dict:
    return json.loads((root / "results/main_analysis/summary.json").read_text(encoding="utf-8"))


def table(block: str, name: str, root: Path = ROOT) -> pd.DataFrame:
    return pd.read_csv(root / "results/main_analysis" / block / f"{name}.csv",
                       dtype={"level": str, "rho": str, "w_target": str, "cv": str, "gamma": str})


def estimate(block: str, subset: str, estimand: str, rho: str, grouping: str = "all", level: str = "all",
             root: Path = ROOT) -> Optional[dict]:
    t = table(block, "summary_estimates", root)
    r = t[(t.subset == subset) & (t.estimand == estimand) & (t.rho == rho) & (t.grouping == grouping)
          & (t.level == level)]
    return None if r.empty else r.iloc[0].to_dict()


def headline(root: Path = ROOT) -> dict:
    """The numbers on the overview tiles, all read from the analysis outputs (8×3, CV <= 0.35, KERC rho, D 26)."""
    s = summary(root)["blocks"]
    q1 = table("m3", "q1_conflict", root)
    q2 = table("m3", "q2_break_even", root)
    q1m = q1[(q1.subset == "cv<=0.35") & (q1.grouping == "all")].iloc[0]
    q2m = q2[(q2.subset == "cv<=0.35") & (q2.grouping == "all") & (q2.reference == "B")].iloc[0]
    sav = estimate("m3", "cv<=0.35", "sav_B_pct", "eq26", root=root)
    ren = estimate("m3", "cv<=0.35", "bill_renegotiated_saving_inr", "eq26", root=root)
    fix = estimate("m3", "cv<=0.35", "bill_fixed_saving_inr", "eq26", root=root)
    opt = estimate("m3", "cv<=0.35", "opt_value_pct", "eq26", root=root)
    return dict(
        instances={b: s[b]["instances_present"] for b in s}, expected={b: s[b]["instances_expected"] for b in s},
        fronts_complete={b: s[b]["front_complete"] for b in s},
        cross_check={b: s[b]["cross_check"] for b in s}, problems=len(summary(root)["problems"]),
        rho_eq=float(Fraction(s["m3"]["rho_eq_inr"]["eq26"])),
        reduction_share=float(q1m.reduction_vs_B_share), break_even_median=float(q2m.exact_median),
        pays_share=float(q2m.share_pays_at_eq26), saving=sav, bill_renegotiated=ren, bill_fixed=fix, opt_value=opt,
        s3=s["m3"]["s3_at_eq26"]["cv<=0.35"]["share_best_rule_within_1pct"],
    )


def instance_detail(block: str, iid: str, root: Path = ROOT) -> dict:
    """Stored rows of one study instance: the trade-off front, the reference schedules and the per-rho results."""
    rows = []
    with open(root / f"results/main_{block}/parts/{iid}.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    def one(s):
        r = [x for x in rows if x["strategy"] == s]
        return r[0] if r else None

    pts = [dict(peak_kw=int(r["peak_w"]) / 1000, energy_inr=int(r["ec_int"]) / 6e6, makespan=int(r["makespan"]))
           for r in rows if r["strategy"] == "FRONT_PT"]
    refs = {}
    for s, label in (("B", "Energy-only optimum (B)"), ("B_minpeak", "Energy-only, min peak"), ("FCFS", "FCFS"),
                     ("EG", "Energy rule"), ("A", "Makespan optimum (A)")):
        r = one(s)
        if r and r["ec_int"]:
            refs[label] = dict(peak_kw=int(r["peak_w"]) / 1000, energy_inr=int(r["ec_int"]) / 6e6, status=r["status"])
    per_rho = table(block, "per_rho", root)
    inst = table(block, "instances", root)
    return dict(rows=rows, front=pts, refs=refs, instance=inst[inst.instance_id == iid].iloc[0].to_dict(),
                per_rho=per_rho[per_rho.instance_id == iid])


def study_instance_dict(block: str, iid: str) -> dict:
    """Regenerate a study instance (deterministic generator) as app JSON, so the scheduler can re-solve it live."""
    from app.io import instance_to_dict
    from experiments.design import DESIGNS, enumerate_tasks
    from experiments.generator import generate_instance
    design = DESIGNS[DESIGN_OF[block]]
    task = next(t for t in enumerate_tasks(design) if t.instance_id == iid)
    inst, _meta = generate_instance(design, task)
    d = instance_to_dict(inst, start_time="16:00")
    d["name"] = f"Study instance {DESIGN_OF[block]} / {iid}"
    return d


def rig_runs(root: Path = ROOT, include_simulated: bool = False) -> List[dict]:
    """Physical rig runs (results/physical/*). Simulated dry runs only on request, always flagged."""
    dirs = sorted((root / "results/physical").glob("*/summary.json"))
    if include_simulated:
        dirs += sorted((root / "results/physical_SIMULATED").glob("*/summary.json"))
    out = []
    for p in dirs:
        s = json.loads(p.read_text(encoding="utf-8"))
        out.append(dict(path=p.parent, name=p.parent.name, simulated=bool(s["meta"].get("simulated")),
                        summary=s))
    return sorted(out, key=lambda r: r["name"], reverse=True)


def documents(root: Path = ROOT) -> Dict[str, Path]:
    docs = {p.stem: p for p in sorted((root / "docs/handoff").glob("*.md"))}
    rig = root / "09_hardware/RIG-BUILD.md"
    if rig.exists():
        docs["RIG-BUILD"] = rig
    first = ["MAIN-RESULTS", "DEMO-SCRIPT", "RIG-BUILD", "SPEC-003-main-study", "OVERNIGHT-STATUS"]
    return {k: docs[k] for k in first if k in docs} | {k: v for k, v in docs.items() if k not in first}


def provenance(root: Path = ROOT) -> dict:
    env = root / "results/main_run/environment.json"
    inv = json.loads(env.read_text(encoding="utf-8"))["invocations"] if env.exists() else []
    last = inv[-1]["environment"] if inv else {}
    s = summary(root)["blocks"] if available(root) else {}
    return dict(invocations=len(inv), python=last.get("python", "").split()[0] if last else "",
                ortools=last.get("ortools"), platform=last.get("platform"), commit=last.get("git_commit"),
                workers=last.get("workers"),
                checks=[i.get("reproducibility_check", {}).get("passed") for i in inv],
                blocks={b: dict(design=v["design"], digest=v["digest"], present=v["instances_present"],
                                expected=v["instances_expected"], cpu_h=v["cpu_s"]["total"] / 3600)
                        for b, v in s.items()})
