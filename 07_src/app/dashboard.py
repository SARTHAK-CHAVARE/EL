"""Study dashboard: one screen over everything the project has stored (opened from the app's "View" switch).

Tabs: Overview (headline numbers and figures), Explore (any estimate, any grouping, any demand charge), Instances
(any of the 600 study instances, with "Open in scheduler"), Rig (physical runs), Documents, Data & provenance.
Read-only: every number comes from results/ via app.study.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app import study  # noqa: E402
from model.billing import PARTIAL_BILL_LABEL  # noqa: E402

RAMP = ["#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]          # ordinal (validated); single-series charts use [1]
BLUE, ORANGE, GREY, INK2, GRID_C = "#2a78d6", "#eb6834", "#8a8984", "#5f5e5a", "#e6e5e1"


@st.cache_data(show_spinner=False)
def _table(block: str, name: str) -> pd.DataFrame:
    return study.table(block, name)


@st.cache_data(show_spinner=False)
def _headline() -> dict:
    return study.headline()


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", color=GRID_C, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(labelsize=8, colors=INK2)


def _show(fig):
    st.pyplot(fig, width="stretch")
    plt.close(fig)


def _overview():
    h = _headline()
    n = h["instances"]
    c = st.columns(4)
    c[0].metric("Instances solved", f"{sum(n.values())}", help=f"8×3: {n['m3']}, 12×4: {n['m4']} "
                f"(designed: {sum(h['expected'].values())})")
    c[1].metric("Exact trade-off fronts", f"{sum(h['fronts_complete'].values())}/{sum(n.values())}",
                help="Front complete = every option proven optimal; the rest are reported as bounds")
    c[2].metric("Peak reduction possible", f"{h['reduction_share']:.0%}", help="8×3, CV ≤ 0.35: share of instances "
                "where a lower peak than the energy-only optimum exists")
    c[3].metric("Break-even (median)", f"₹{study.inr(h['break_even_median'])}/kW",
                help=f"Exact values; KERC-equivalent is ₹{h['rho_eq']:.2f}/kW per shift. Peak-aware pays at KERC "
                     f"rates in {h['pays_share']:.0%} of instances")
    s, r, f, o = h["saving"], h["bill_renegotiated"], h["bill_fixed"], h["opt_value"]
    c = st.columns(4)
    c[0].metric("Shift-cost saving at KERC rate", f"{s['mean_of_cell_means']:.1f} %",
                help=f"vs the energy-only optimum; 95 % interval {s['ci_lo']:.2f}–{s['ci_hi']:.2f} %; "
                     f"n = {int(s['n_valid'])} exact instances")
    c[1].metric("Saving/month, renegotiated", f"₹{study.inr(r['mean_of_cell_means'], 0)}",
                help="Contract demand renegotiated down to the new peak. " + PARTIAL_BILL_LABEL)
    c[2].metric("Saving/month, fixed contract", f"₹{study.inr(f['mean_of_cell_means'], 0)}",
                delta=f"{f['mean_of_cell_means'] - r['mean_of_cell_means']:,.0f} vs renegotiated",
                help="KERC bills at least 90 % of contract demand, so a fixed contract removes most of the saving")
    c[3].metric("Best simple rule's extra cost", f"{o['mean_of_cell_means']:.1f} %",
                help=f"Rule within 1 % of the optimum on {h['s3']:.0%} of instances")
    st.caption(f"8 jobs × 3 machines, machine power spread CV ≤ 0.35, KERC-equivalent demand charge "
               f"₹{h['rho_eq']:.2f}/kW per shift (26 shift-days, PF 1). Bills: {PARTIAL_BILL_LABEL} "
               f"Pipeline checks: {h['problems']} problems; front vs direct solve "
               f"{h['cross_check']['m3']['equal']}/{h['cross_check']['m3']['comparable']} (8×3) and "
               f"{h['cross_check']['m4']['equal']}/{h['cross_check']['m4']['comparable']} (12×4) equal.")
    figs = study.ROOT / "results/main_analysis/figures"
    names = [("f1_saving_vs_rho.png", "How the saving grows with the demand charge"),
             ("f2_break_even_ecdf.png", "Where cutting the peak starts to pay"),
             ("f3_decomposition.png", "Where the saving vs FCFS comes from"),
             ("f4_monthly_bill.png", "Monthly bill: renegotiated vs fixed contract demand")]
    for row in (names[:2], names[2:]):
        cols = st.columns(2)
        for col, (fn, cap) in zip(cols, row):
            if (figs / fn).exists():
                col.image(str(figs / fn), caption=cap, width="stretch")


def _explore():
    c = st.columns(4)
    block = c[0].selectbox("Shop size", list(study.BLOCKS), format_func=study.BLOCKS.get, key="ex_block")
    subset = c[1].selectbox("Instances", list(study.SUBSETS[block]), format_func=study.SUBSETS[block].get,
                            key="ex_subset")
    est = c[2].selectbox("Measure", list(study.ESTIMANDS), format_func=study.ESTIMANDS.get, key="ex_est")
    t = _table(block, "summary_estimates")
    t = t[(t.subset == subset) & (t.estimand == est)]
    groups = [g for g in study.GROUPINGS if g in set(t.grouping)]
    grouping = c[3].selectbox("Split", groups, format_func=study.GROUPINGS.get, key="ex_group")
    t = t[t.grouping == grouping]
    if t.empty:
        st.info("No values for this combination (bills exist only at the KERC-equivalent demand charges).")
        return
    grid = t[t.rho.isin(study.GRID_RHO)].assign(x=lambda d: d.rho.astype(float))
    if not grid.empty:
        fig, ax = plt.subplots(figsize=(8, 3.2), dpi=130)
        levels = sorted(grid.level.unique(), key=lambda v: (v != "all", v))
        for i, lv in enumerate(levels):
            g = grid[grid.level == lv].sort_values("x")
            col = RAMP[1] if len(levels) == 1 else RAMP[min(i, 3)] if len(levels) <= 4 else None
            ax.fill_between(g.x, g.ci_lo, g.ci_hi, color=col, alpha=0.18, lw=0)
            ax.plot(g.x, g.mean_of_cell_means, marker="o", ms=4, lw=2, color=col,
                    label="overall" if lv == "all" else lv)
        ax.set_xscale("log")
        ax.set_xticks([1, 2, 5, 14, 50], ["1", "2", "5", "14", "50"])
        ax.axvline(_headline()["rho_eq"], color=INK2, lw=1, ls=(0, (4, 3)))
        ax.set_xlabel("Demand charge (₹ per kW per shift, log scale); dashed line = KERC-equivalent", fontsize=8)
        ax.set_ylabel(study.ESTIMANDS[est].split(" (")[0], fontsize=8)
        _style(ax)
        if len(levels) > 1:
            ax.legend(frameon=False, fontsize=8, title=study.GROUPINGS[grouping], title_fontsize=8)
        fig.tight_layout()
        _show(fig)
    rho_inr = study.summary()["blocks"][block]["rho_eq_inr"]
    show = t.assign(**{"Demand charge": t.rho.map(lambda r: study.rho_label(r, rho_inr)),
                       "Group": t.level.where(t.level != "all", "overall")})
    cols = {"Demand charge": "Demand charge", "Group": "Group", "n_valid": "n (used)", "n_total": "n (all)",
            "mean_of_cell_means": "Mean", "ci_lo": "95 % low", "ci_hi": "95 % high", "median": "Median",
            "share_gt_0": "Share > 0"}
    out = show[list(cols)].rename(columns=cols)
    for k in ("n_unproven", "n_no_schedule", "n_missing"):
        if k in show and show[k].notna().any():
            out[f"excluded: {k[2:]}"] = show[k].fillna(0).astype(int)
    st.dataframe(out.round(3), hide_index=True, width="stretch")
    st.caption("Mean = average of the γ × W × CV cell means; 95 % = stratified bootstrap interval (describes the "
               "random instances, not a significance test). Exact values only, unless the measure says otherwise.")


def _instances():
    c = st.columns(5)
    block = c[0].selectbox("Shop size", list(study.BLOCKS), format_func=study.BLOCKS.get, key="in_block")
    it = _table(block, "instances")
    gam = c[1].selectbox("γ (price ratio)", sorted(it.gamma.unique()), key="in_g")
    w = c[2].selectbox("Workload W", sorted(it.w_target.unique(), key=float), key="in_w")
    cv = c[3].selectbox("CV", sorted(it.cv.unique(), key=float), key="in_cv")
    sub = it[(it.gamma == gam) & (it.w_target == w) & (it.cv == cv)].sort_values("instance_id")
    iid = c[4].selectbox("Instance", list(sub.instance_id), key="in_id")
    d = study.instance_detail(block, iid)
    r = d["instance"]
    k = st.columns(4)
    k[0].metric("Trade-off front", "exact" if r["front_complete"] else "bounds only",
                help=f"{int(r['front_n_points'])} option(s); {int(r['required_proven'])}/{int(r['required_solves'])} "
                     f"required solves proven")
    be = r["be_B_kind"]
    k[1].metric("Break-even demand charge", "no peak reduction" if be == "no_peak_reduction"
                else ("≤ " if be == "upper_bound" else "") + f"₹{study.inr(eval_fraction(r['be_B_inr']))}/kW")
    b = d["refs"].get("Energy-only optimum (B)")
    k[2].metric("Energy-only peak", f"{b['peak_kw']:g} kW" if b else "—")
    k[3].metric("Lowest peak on the front", f"{min(p['peak_kw'] for p in d['front']):g} kW" if d["front"] else "—")
    left, right = st.columns(2)
    with left:
        fig, ax = plt.subplots(figsize=(6, 3), dpi=130)
        if d["front"]:
            f = sorted(d["front"], key=lambda p: p["peak_kw"])
            ax.plot([p["peak_kw"] for p in f], [p["energy_inr"] for p in f], "o-", color=BLUE, lw=2, ms=6,
                    label="trade-off front (proven options)")
        for lab, col, mk in (("Energy-only optimum (B)", ORANGE, "s"), ("FCFS", GREY, "^"), ("Energy rule", INK2, "v")):
            p = d["refs"].get(lab)
            if p:
                ax.plot(p["peak_kw"], p["energy_inr"], mk, color=col, ms=7, label=lab)
        ax.set_xlabel("Peak demand (kW)", fontsize=8)
        ax.set_ylabel("Energy cost per shift (₹)", fontsize=8)
        _style(ax)
        ax.legend(frameon=False, fontsize=7)
        fig.tight_layout()
        _show(fig)
    with right:
        pr = d["per_rho"]
        rho_inr = study.summary()["blocks"][block]["rho_eq_inr"]
        view = pd.DataFrame({"Demand charge": pr.rho.map(lambda x: study.rho_label(x, rho_inr)),
                             "Saving %": pr.sav_B_pct, "Rule +%": pr.opt_value_pct, "Peak kW": pr.c_peak_kw})
        st.dataframe(view.round(2), hide_index=True, width="stretch", height=300)
    st.caption("Every value comes from the stored main-study rows for this instance (results/main_*/parts). "
               "Blank saving = not exact (front incomplete or a reference unproven).")
    if st.button("Open this instance in the scheduler", key="open_in_scheduler", on_click=_open_in_scheduler,
                 args=(block, iid)):
        pass
    if block == "m4":
        st.caption("12 × 4 instances can take a few minutes to solve live.")


def eval_fraction(s) -> float:
    from fractions import Fraction
    return float(Fraction(str(s)))


def _open_in_scheduler(block: str, iid: str):
    st.session_state["study_instance"] = study.study_instance_dict(block, iid)
    st.session_state["view"] = "Scheduler"
    st.session_state["source"] = "From study"


def _rig():
    sim = st.checkbox("Also show simulated dry runs (software tests, not measurements)", value=False)
    runs = study.rig_runs(include_simulated=sim)
    if not runs:
        st.info("No rig measurements yet. Build the rig (09_hardware/RIG-BUILD.md), then run "
                "`python 07_src/testbed/run_physical.py --port COMx`. Runs appear here automatically.")
        return
    pick = st.selectbox("Run", [r["name"] for r in runs],
                        format_func=lambda n: n + ("  [SIMULATED]" if next(r for r in runs if r["name"] == n)["simulated"] else ""))
    run = next(r for r in runs if r["name"] == pick)
    s = run["summary"]
    if run["simulated"]:
        st.error("SIMULATED: software dry run without hardware. These numbers are NOT measurements.")
    m = s["meta"]
    pr = s["peak_reduction_C_vs_B"]
    clipped = sum(r.get("sat", 0) for r in s["runs"])
    if clipped:
        st.warning(f"{clipped} sensor samples were clipped at the INA226's full scale in this run: the measured peaks "
                   "are understated. Lower the supply voltage or use a larger load resistor (RIG-BUILD.md).")
    if m.get("per_load_sensors"):
        st.caption(f"Rig: {m.get('loads', '?')} loads, one INA226 per load (firmware: {m.get('firmware', '?')})")
    c = st.columns(4)
    c[0].metric("Peak cut, predicted", f"{pr['predicted_pct']:.1f} %")
    c[1].metric("Peak cut, measured", f"{pr['measured_pct']:.1f} %",
                delta=f"{pr['measured_pct'] - pr['predicted_pct']:+.1f} pts vs predicted", delta_color="off")
    c[2].metric("Slot length on the rig", f"{m['slot_ms'] / 1000:g} s", help="Stands for 15 minutes in the model")
    c[3].metric("Repeats", m["repeats"])
    rows = []
    for name, lab in (("FCFS", "FCFS"), ("B", "Energy-only (B)"), ("C", "Peak-aware (C)")):
        g = s["by_schedule"][name]
        rows.append({"Schedule": lab, "Energy predicted (Wh)": g["energy_pred_wh"]["mean"],
                     "Energy measured (Wh)": g["energy_meas_wh"]["mean"], "Energy error (%)": g["energy_err_pct"]["mean"],
                     "Peak predicted (W)": g["peak_pred_w"]["mean"], "Peak measured (W)": g["peak_meas_w"]["mean"],
                     "Peak error (%)": g["peak_err_pct"]["mean"], "Max start jitter (µs)": g["max_start_jitter_us"]["max"]})
    st.dataframe(pd.DataFrame(rows).round(3), hide_index=True, width="stretch")
    png = run["path"] / "rig_profile.png"
    if png.exists():
        st.image(str(png), width="stretch")
    else:
        st.caption(f"Profile figure: `python 07_src/testbed/plot_physical.py {run['path'].relative_to(study.ROOT)}`")


def _documents():
    docs = study.documents()
    pick = st.selectbox("Document", list(docs), key="doc_pick")
    st.caption(f"{docs[pick].relative_to(study.ROOT)}")
    st.markdown(docs[pick].read_text(encoding="utf-8"))


def _provenance():
    p = study.provenance()
    c = st.columns(4)
    c[0].metric("Python", p["python"] or "—")
    c[1].metric("OR-Tools", p["ortools"] or "—")
    c[2].metric("Solver workers", p["workers"] or "—")
    c[3].metric("Reproducibility checks passed", f"{sum(1 for x in p['checks'] if x)}/{len(p['checks'])}")
    st.write(f"Platform: `{p['platform']}` · run from commit `{(p['commit'] or '')[:7]}` · "
             f"{p['invocations']} run invocation(s) recorded in `results/main_run/environment.json`.")
    st.dataframe(pd.DataFrame([dict(Block=study.BLOCKS[b], Design=v["design"], Digest=v["digest"],
                                    Instances=f"{v['present']}/{v['expected']}", **{"CPU hours": round(v["cpu_h"], 2)})
                               for b, v in p["blocks"].items()]), hide_index=True, width="stretch")
    st.caption("Raw rows: results/main_m3, results/main_m4 (one file per instance, plus results.csv and manifest.json). "
               "Analysis: results/main_analysis (07_src/scripts/main_report.py). Figures: main_figures.py.")


def render():
    st.title("Study dashboard")
    st.caption("Everything the project has stored, in one place: the main study (600 instances), the physical rig, "
               "and the documents. Read-only; numbers come straight from results/.")
    if not study.available():
        st.warning("No analysis found in results/main_analysis. Run 07_src/scripts/main_report.py first.")
        return
    tabs = st.tabs(["Overview", "Explore results", "Instances", "Rig", "Documents", "Data & provenance"])
    for tab, fn in zip(tabs, (_overview, _explore, _instances, _rig, _documents, _provenance)):
        with tab:
            fn()
