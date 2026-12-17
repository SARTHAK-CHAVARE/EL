"""Physical validation run on the minimal rig (ROADMAP-FINAL P8; wiring and steps in 09_hardware/RIG-BUILD.md).

    python 07_src/testbed/run_physical.py --port COM5                         # full protocol (~50 min at 10 s slots)
    python 07_src/testbed/run_physical.py --port COM5 --slot-ms 2000 --repeats 1   # quick live demo (~4 min)
    python 07_src/testbed/run_physical.py --simulate                          # dry run WITHOUT hardware (not data)
    python 07_src/testbed/run_physical.py --simulate --sim-loads 15.1,22.1    # dry run of the team's 2-load Uno build

Works with both firmwares: esp32_scheduler (3 loads, one INA226 on the common line) and uno_scheduler (the team's
build: 2 loads, one INA226 per load). The firmware's INFO line says which; the default shop follows the number of loads
(3 -> examples/shop_8x3_three_options.json, 2 -> examples/rig_2loads.json).

Steps:
1. Calibrate: idle and each load alone, 3 x 3 s each, measured by the INA226.
2. Rig instance: the chosen example with machine powers replaced by the measured ones (07_src/testbed/protocol.py).
3. Solve once (app.core.analyse); schedules: FCFS, energy-only B, and the peak-aware recommendation at the
   KERC-equivalent demand charge (D = 26, PF = 1).
4. Play each schedule `--repeats` times, interleaved (FCFS, B, C, FCFS, ...), 15-min slots compressed to --slot-ms.
5. Write everything to results/physical/<timestamp>/ and print predicted vs measured energy and peak.

Measured values come only from the rig. With --simulate, output goes to results/physical_SIMULATED/ and every file
says SIMULATED: those numbers test the software and are never results.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "07_src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core import analyse, choose, kerc_rho_paise  # noqa: E402
from app.io import instance_from_dict  # noqa: E402
from model import evaluate_schedule  # noqa: E402
from model.billing import BillingAssumptions  # noqa: E402
from protocol import aggregate, masks_from_schedule, predicted_w, rig_instance_dict, summarise_run  # noqa: E402
from rig import RigError, SerialRig, SimulatedRig  # noqa: E402

SIM_BANNER = "SIMULATED: software dry run without hardware. These numbers are NOT measurements."


def rig_info(rig) -> dict:
    """key=value fields of the firmware's INFO line ({} if it has none, e.g. esp32_scheduler v1)."""
    try:
        line = rig.info()
    except Exception:                                               # noqa: BLE001 - older firmware or link issue
        return {}
    return dict(kv.split("=", 1) for kv in line.split()[1:] if "=" in kv)


def calibrate(rig, n_loads: int, reps: int = 3, ms: int = 3000, settle_ms: int = 500, check_sat: bool = False) -> dict:
    out = {"idle": [], "loads": {i: [] for i in range(n_loads)}}
    for _ in range(reps):
        for mask, key in [(0, None)] + [(1 << i, i) for i in range(n_loads)]:
            rig.set_mask(mask)
            rig.measure(settle_ms)                                  # let the load settle, discard
            m = rig.measure(ms)
            if check_sat:                                           # samples clipped at the sensor's full scale
                m["sat"] = int(rig_info(rig).get("sat", 0))
            (out["idle"] if key is None else out["loads"][key]).append(m)
    rig.off()
    idle = sum(m["avg_w"] for m in out["idle"]) / reps
    load_w = [sum(m["avg_w"] for m in out["loads"][i]) / reps - idle for i in range(n_loads)]
    return dict(idle_w=idle, load_w=load_w, raw=out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--port", help="serial port of the rig's board (Arduino Uno or ESP32), e.g. COM5 or /dev/ttyUSB0")
    src.add_argument("--simulate", action="store_true", help="dry run with the software simulator (no hardware)")
    ap.add_argument("--instance", type=Path, default=None,
                    help="shop to schedule (default: the demo shop matching the rig's number of loads)")
    ap.add_argument("--shunt", type=float, default=0.1, help="INA226 shunt in ohm (R100 = 0.1, R010 = 0.01)")
    ap.add_argument("--slot-ms", type=int, default=10000)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--sim-loads", default=None, help=argparse.SUPPRESS)   # e.g. 15.1,22.1: simulated per-load rig
    a = ap.parse_args(argv)

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = a.out or (ROOT / ("results/physical_SIMULATED" if a.simulate else "results/physical") / stamp)
    if a.simulate and "SIMULATED" not in str(out):
        raise SystemExit("refusing to write simulated output outside a folder named *SIMULATED*")
    out.mkdir(parents=True, exist_ok=True)

    if a.simulate:
        rig = (SimulatedRig(load_ohm=[float(x) for x in a.sim_loads.split(",")], per_load=True) if a.sim_loads
               else SimulatedRig())
        print(SIM_BANNER)
    else:
        rig = SerialRig(a.port)
    try:
        info = rig_info(rig)
        per_load = info.get("sensors") == "perload"                 # uno_scheduler: one INA226 per load
        fw_loads = int(info["loads"]) if "loads" in info else None
        inst_path = a.instance or ROOT / ("examples/rig_2loads.json" if fw_loads == 2
                                          else "examples/shop_8x3_three_options.json")
        base = json.loads(inst_path.read_text(encoding="utf-8"))
        n_loads = len(base["machines"])
        if fw_loads is not None and fw_loads != n_loads:
            raise RigError(f"the firmware drives {fw_loads} loads but {inst_path.name} has {n_loads} machines; "
                           f"pass --instance with a {fw_loads}-machine shop")
        if per_load and info.get("ina") != "ok":
            raise RigError(f"firmware reports a missing INA226 sensor ({info}); type SCAN in the Serial Monitor")
        rig.set_shunt(a.shunt)
        print(f"rig: {rig.version}; {'one sensor per load' if per_load else 'one sensor on the common line'}; "
              f"calibrating {n_loads} loads ...")
        cal = calibrate(rig, n_loads, check_sat=per_load)
        print("  idle %.3f W; loads %s W" % (cal["idle_w"], ", ".join(f"{w:.3f}" for w in cal["load_w"])))
        if min(cal["load_w"]) <= 0.05:
            raise RigError("a load measured ~0 W: check its MOSFET module and wiring (see RIG-BUILD.md)")
        load_a = [sum(m["avg_a"] for m in cal["raw"]["loads"][i]) / len(cal["raw"]["loads"][i]) for i in range(n_loads)]
        limit = 0.08192 / a.shunt                     # INA226 full-scale shunt voltage 81.92 mV
        if per_load:                                  # each sensor carries one load; the firmware reports clipping
            print("  per-load currents: %s A (INA226 limit with a %g ohm shunt: %.3f A)"
                  % (", ".join(f"{x:.3f}" for x in load_a), a.shunt, limit))
            clipped = [i + 1 for i in range(n_loads) if any(m.get("sat", 0) for m in cal["raw"]["loads"][i])]
            if clipped:
                raise RigError(f"load(s) {clipped} exceeded their INA226's measuring range (readings clipped): lower the "
                               "supply voltage, use an R010 sensor board (--shunt 0.01) or a larger load resistor")
            if max(load_a) > 0.95 * limit:
                print("  note: a load is close to its sensor's limit; the firmware reports any clipping (sat)")
        else:
            amps = sum(load_a)
            print(f"  all loads together: {amps:.3f} A (INA226 limit with a {a.shunt} ohm shunt: {limit:.3f} A)")
            if amps > 0.95 * limit:
                raise RigError(f"all loads together draw {amps:.3f} A, too close to the INA226 limit {limit:.3f} A: the "
                               "peak would be clipped. Use an INA226 with an R010 shunt (--shunt 0.01) or a larger "
                               "resistor for the biggest load (RIG-BUILD.md, troubleshooting).")
        inst_d, k = rig_instance_dict(base, cal["load_w"], cal["idle_w"])
        inst = instance_from_dict(inst_d)
        print(f"solving the rig instance (K = {k:.1f} kW per rig W) ...")
        an = analyse(inst)
        rho = kerc_rho_paise(BillingAssumptions(26))
        rec = choose(an, rho)
        scheds = {"FCFS": an.rules["FCFS"], "B": an.b_schedule, "C": rec.schedule}
        if any(s is None for s in scheds.values()):
            raise RigError(f"a schedule is missing: { {k2: s is None for k2, s in scheds.items()} }")
        masks = {n: masks_from_schedule(s, inst.T, inst_d["machines"]) for n, s in scheds.items()}
        model = {n: evaluate_schedule(inst, s, rho) for n, s in scheds.items()}
        pred = {n: predicted_w(m, cal["load_w"], cal["idle_w"]) for n, m in masks.items()}
        meta = dict(simulated=bool(a.simulate), banner=SIM_BANNER if a.simulate else "", firmware=rig.version,
                    port=a.port, shunt_ohm=a.shunt, slot_ms=a.slot_ms, model_slot_min=inst_d["slot_minutes"],
                    repeats=a.repeats, instance_source=Path(inst_path).resolve().relative_to(ROOT).as_posix()
                    if Path(inst_path).resolve().is_relative_to(ROOT) else Path(inst_path).as_posix(), k_kw_per_w=k,
                    firmware_info=info, per_load_sensors=per_load, loads=n_loads,
                    rho_paise=rho, choice=rec.choice, proven_optimal=rec.proven_optimal,
                    front_complete=an.front.complete, started=stamp,
                    model=dict({n: dict(peak_w=m.peak_w, ec_int=m.ec_int, tec_int=m.tec_int) for n, m in model.items()}))
        (out / "calibration.json").write_text(json.dumps(dict(meta=meta, **{k2: v for k2, v in cal.items()}),
                                                         indent=1), encoding="utf-8")
        (out / "rig_instance.json").write_text(json.dumps(inst_d, indent=1), encoding="utf-8")
        (out / "schedules.json").write_text(json.dumps(dict(meta=meta, masks=masks, predicted_w=pred), indent=1),
                                            encoding="utf-8")
        runs, rows = [], []
        for r in range(a.repeats):
            for name in ("FCFS", "B", "C"):
                print(f"  repeat {r + 1}/{a.repeats}: playing {name} ({len(masks[name])} slots x {a.slot_ms} ms) ...")
                res = rig.run(a.slot_ms, masks[name])
                s = summarise_run(res["slots"], pred[name], a.slot_ms)
                if per_load:
                    s["sat"] = int(rig_info(rig).get("sat", 0))
                    if s["sat"]:
                        print(f"  WARNING: {s['sat']} clipped sensor samples in this run; its peak is understated")
                runs.append(dict(schedule=name, repeat=r + 1, **s))
                for sl, p in zip(res["slots"], pred[name]):
                    rows.append(dict(sl, schedule=name, repeat=r + 1, predicted_w=p, simulated=bool(a.simulate)))
        with open(out / "slots.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        summary = dict(meta=meta, runs=runs,
                       by_schedule={n: aggregate([x for x in runs if x["schedule"] == n]) for n in ("FCFS", "B", "C")})
        pk = {n: summary["by_schedule"][n]["peak_meas_w"]["mean"] for n in ("B", "C")}
        pp = {n: summary["by_schedule"][n]["peak_pred_w"]["mean"] for n in ("B", "C")}
        summary["peak_reduction_C_vs_B"] = dict(predicted_pct=100 * (pp["B"] - pp["C"]) / pp["B"],
                                                measured_pct=100 * (pk["B"] - pk["C"]) / pk["B"])
        (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    finally:
        rig.close()
    print(("\n" + SIM_BANNER) if a.simulate else "")
    print(f"{'schedule':8} {'energy pred/meas (Wh)':>24} {'err %':>7} {'peak pred/meas (W)':>20} {'err %':>7}")
    for n in ("FCFS", "B", "C"):
        g = summary["by_schedule"][n]
        print(f"{n:8} {g['energy_pred_wh']['mean']:11.4f} / {g['energy_meas_wh']['mean']:9.4f} "
              f"{g['energy_err_pct']['mean']:7.2f} {g['peak_pred_w']['mean']:9.3f} / {g['peak_meas_w']['mean']:7.3f} "
              f"{g['peak_err_pct']['mean']:7.2f}")
    pr = summary["peak_reduction_C_vs_B"]
    print(f"peak reduction of C vs B: predicted {pr['predicted_pct']:.1f} %, measured {pr['measured_pct']:.1f} %")
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
