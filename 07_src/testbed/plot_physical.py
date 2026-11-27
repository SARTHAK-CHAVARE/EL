"""Figure for a physical run: predicted vs measured slot power for the energy-only (B) and peak-aware (C) schedules.

    python 07_src/testbed/plot_physical.py results/physical/<run>        # writes <run>/rig_profile.png

The title carries "SIMULATED (not a measurement)" whenever the run came from the simulator.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, ORANGE, INK, INK2, GRID_C, SURFACE = "#2a78d6", "#eb6834", "#1f1e1d", "#5f5e5a", "#e6e5e1", "#fcfcfb"


def main(argv=None) -> int:
    run = Path((argv or sys.argv[1:])[0])
    meta = json.loads((run / "summary.json").read_text(encoding="utf-8"))["meta"]
    with open(run / "slots.csv", newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["repeat"] == "1"]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), dpi=150, sharey=True)
    fig.patch.set_facecolor(SURFACE)
    for ax, (name, label, c) in zip(axes, [("B", "Energy-only schedule (B)", ORANGE), ("C", "Peak-aware schedule (C)", BLUE)]):
        r = [x for x in rows if x["schedule"] == name]
        k = [int(x["slot"]) + 1 for x in r]
        ax.set_facecolor(SURFACE)
        ax.step(k, [float(x["predicted_w"]) for x in r], where="mid", color=INK2, lw=1.2, label="predicted")
        ax.plot(k, [float(x["avg_w"]) for x in r], "o", color=c, ms=4, label="measured slot average")
        ax.set_title(label, fontsize=10, color=INK, loc="left")
        ax.set_xlabel(f"Slot (15 min in the model, {meta['slot_ms'] / 1000:g} s on the rig)", fontsize=8, color=INK2)
        ax.grid(axis="y", color=GRID_C, lw=0.8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(labelsize=8, colors=INK2)
    axes[0].set_ylabel("Rig power (W)", fontsize=8, color=INK2)
    axes[1].legend(frameon=False, fontsize=8, loc="upper right")
    tag = "SIMULATED (not a measurement): " if meta.get("simulated") else ""
    fig.suptitle(f"{tag}predicted vs measured power on the 12 V rig, repeat 1", fontsize=10.5, color=INK, x=0.01,
                 ha="left")
    fig.tight_layout()
    fig.savefig(run / "rig_profile.png")
    print(f"wrote {run / 'rig_profile.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
