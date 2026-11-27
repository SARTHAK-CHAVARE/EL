"""Pure functions of the physical protocol (ROADMAP-FINAL P8): schedule -> load masks, predicted rig power, the rig
instance built from MEASURED load powers, and the measured-vs-predicted comparison. No hardware access here."""
from __future__ import annotations

import copy
from statistics import mean, pstdev
from typing import Dict, List, Sequence


def masks_from_schedule(ops, T: int, machines: Sequence[int]) -> List[int]:
    """Bit i of slot t's mask = machine sorted(machines)[i] busy in slot t (1-based inclusive operation slots)."""
    bit = {m: i for i, m in enumerate(sorted(machines))}
    masks = [0] * T
    for op in ops:
        for t in range(op.start, op.end + 1):
            if masks[t - 1] >> bit[op.machine_id] & 1:
                raise ValueError(f"machine {op.machine_id} double-booked in slot {t}")
            masks[t - 1] |= 1 << bit[op.machine_id]
    return masks


def predicted_w(masks: Sequence[int], load_w: Sequence[float], idle_w: float) -> List[float]:
    """Predicted slot power on the rig: idle + sum of the calibrated powers of the loads that are on."""
    return [idle_w + sum(w for i, w in enumerate(load_w) if m >> i & 1) for m in masks]


def rig_instance_dict(base: dict, load_w: Sequence[float], idle_w: float) -> tuple:
    """The instance actually scheduled on the rig: ``base`` with every machine's power replaced by its MEASURED power,
    scaled by K [kW per rig W] so that the largest machine keeps its nominal kW. Base load = measured idle x K.
    Returns (instance dict, K). Requires machine-only powers (every job has the same power on a given machine)."""
    machines = sorted(int(m) for m in base["machines"])
    if len(load_w) != len(machines):
        raise ValueError(f"{len(load_w)} calibrated loads for {len(machines)} machines")
    vecs = {tuple(sorted((int(m), float(p)) for m, p in j["power_kw"].items())) for j in base["jobs"]}
    if len(vecs) != 1:
        raise ValueError("job power differs between jobs on the same machine: one fixed load per machine cannot "
                         "emulate this instance")
    nominal = dict(next(iter(vecs)))
    k = max(nominal.values()) / max(load_w)
    kw = {m: round(w * k, 3) for m, w in zip(machines, load_w)}
    d = copy.deepcopy(base)
    for j in d["jobs"]:
        j["power_kw"] = {str(m): kw[int(m)] for m in j["power_kw"]}
    d["base_load_kw"] = round(max(idle_w, 0.0) * k, 3)
    d["name"] = (f"RIG: {base.get('name', '')} | machine powers from calibration "
                 f"({', '.join(f'{w:.3f} W' for w in load_w)}; idle {idle_w:.3f} W) x {k:.1f} kW/W")
    return d, k


def summarise_run(slots: List[Dict], pred_w: Sequence[float], slot_ms: int) -> Dict:
    """Energy and peak, predicted vs measured, for one execution of one schedule (peak = max slot-average power,
    the model's definition). Energy uses each slot's measured duration (next start - start)."""
    starts = [s["start_us"] for s in slots]
    dur_s = [(b - a) / 1e6 for a, b in zip(starts, starts[1:])] + [slot_ms / 1000]
    e_meas = sum(s["avg_w"] * d for s, d in zip(slots, dur_s)) / 3600
    e_pred = sum(p * slot_ms / 1000 for p in pred_w) / 3600
    pk_meas = max(s["avg_w"] for s in slots)
    pk_pred = max(pred_w)
    jitter = [abs(st - k * slot_ms * 1000) for k, st in enumerate(starts)]
    slot_err = [s["avg_w"] - p for s, p in zip(slots, pred_w)]
    return dict(energy_pred_wh=e_pred, energy_meas_wh=e_meas, energy_err_pct=100 * (e_meas - e_pred) / e_pred,
                peak_pred_w=pk_pred, peak_meas_w=pk_meas, peak_err_pct=100 * (pk_meas - pk_pred) / pk_pred,
                max_sample_w=max(s["max_w"] for s in slots), max_slot_abs_err_w=max(abs(e) for e in slot_err),
                rms_slot_err_w=(mean(e * e for e in slot_err)) ** 0.5, max_start_jitter_us=max(jitter),
                samples_per_slot_min=min(s["n"] for s in slots))


def aggregate(rows: List[Dict]) -> Dict:
    """Mean, sd and range over repeats of each numeric field."""
    out = {}
    for k in rows[0]:
        v = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
        if v and len(v) == len(rows):
            out[k] = dict(mean=mean(v), sd=pstdev(v), min=min(v), max=max(v))
    return out
