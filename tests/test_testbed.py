"""Physical-rig software (07_src/testbed, 09_hardware/firmware). No hardware: the simulator and the host stand-ins only
test the code; nothing here is a measurement."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "07_src"))
sys.path.insert(0, str(ROOT / "07_src" / "testbed"))

import protocol  # noqa: E402
import run_physical  # noqa: E402
from model.instance import Operation  # noqa: E402
from rig import parse_measure, parse_slot  # noqa: E402

FW = ROOT / "09_hardware" / "firmware"


def test_masks_and_prediction():
    ops = [Operation("J1", 1, 1, 2), Operation("J2", 3, 2, 3)]
    m = protocol.masks_from_schedule(ops, 4, [1, 2, 3])
    assert m == [0b001, 0b101, 0b100, 0]
    assert protocol.predicted_w(m, [1.0, 2.0, 4.0], 0.1) == [1.1, 5.1, 4.1, 0.1]
    with pytest.raises(ValueError):
        protocol.masks_from_schedule([Operation("J1", 1, 1, 2), Operation("J2", 1, 2, 2)], 3, [1, 2, 3])


def test_rig_instance_uses_measured_powers():
    base = json.loads((ROOT / "examples/shop_8x3_three_options.json").read_text(encoding="utf-8"))
    d, k = protocol.rig_instance_dict(base, [1.75, 3.0, 4.4], 0.02)
    assert k == pytest.approx(21.43 / 4.4)
    assert {tuple(sorted(j["power_kw"].items())) for j in d["jobs"]} == {
        (("1", round(1.75 * k, 3)), ("2", round(3.0 * k, 3)), ("3", 21.43))}
    assert d["base_load_kw"] == round(0.02 * k, 3) and d["name"].startswith("RIG:")
    bad = json.loads(json.dumps(base))
    bad["jobs"][0]["power_kw"]["1"] = 1.0
    with pytest.raises(ValueError):
        protocol.rig_instance_dict(bad, [1.75, 3.0, 4.4], 0.0)


def test_summarise_run_peak_is_max_slot_average():
    slots = [dict(slot=k, mask=1, n=100, avg_w=w, max_w=w + 1, min_w=w - 1, avg_v=12, avg_a=w / 12,
                  start_us=k * 1_000_000 + (300 if k else 80)) for k, w in enumerate([2.0, 4.0, 3.0])]
    s = protocol.summarise_run(slots, [2.0, 4.2, 3.0], 1000)
    assert s["peak_meas_w"] == 4.0 and s["peak_pred_w"] == 4.2
    assert s["peak_err_pct"] == pytest.approx(-100 * 0.2 / 4.2)
    assert s["max_start_jitter_us"] == 300 and s["max_sample_w"] == 5.0


def test_simulated_dry_run_is_marked_and_guarded(tmp_path, capsys):
    out = tmp_path / "x_SIMULATED"
    assert run_physical.main(["--simulate", "--slot-ms", "50", "--repeats", "1", "--out", str(out)]) == 0
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["meta"]["simulated"] is True and "NOT measurements" in s["meta"]["banner"]
    assert set((out / "slots.csv").read_text(encoding="utf-8").splitlines()[1].split(",")) >= {"True"}
    assert s["peak_reduction_C_vs_B"]["predicted_pct"] > 0
    assert "SIMULATED" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run_physical.main(["--simulate", "--out", str(tmp_path / "plain")])


@pytest.mark.skipif(shutil.which("g++") is None, reason="no C++ compiler")
def test_firmware_compiles_and_speaks_the_protocol(tmp_path):
    exe = tmp_path / "fw"
    subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I",
                    str(FW / "host_test" / "stub"), "-x", "c++", str(FW / "esp32_scheduler" / "esp32_scheduler.ino"),
                    "-x", "none", str(FW / "host_test" / "harness.cpp"), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=120).stdout.splitlines()
    assert out[0] == "READY esp32_scheduler v1 ina=ok" and "PONG esp32_scheduler v1" in out
    m = parse_measure(next(x for x in out if x.startswith("M ")))
    assert m["avg_w"] == pytest.approx(144 / 82 + 144 / 47 + 144 / 33, rel=0.02) and 50 <= m["n"] <= 60
    slots = [parse_slot(x) for x in out if x.startswith("S ")]
    assert [s["mask"] for s in slots] == [1, 2, 4, 7]
    assert [round(s["avg_w"], 1) for s in slots] == [1.8, 3.1, 4.4, 9.1]
    assert all(abs(s["start_us"] - k * 1_000_000) < 1000 for k, s in enumerate(slots))
    assert "pins after run: 0 0 0" in out and "ERR unknown command" in out
    assert "ERR bad SCHED arguments" in out and "ERR mask count != n" in out


def test_current_near_ina226_limit_is_refused(tmp_path, monkeypatch):
    import rig
    monkeypatch.setattr(run_physical, "SimulatedRig", lambda: rig.SimulatedRig(volts=12.7))   # 0.83 A all on
    with pytest.raises(rig.RigError, match="too close to the INA226 limit"):
        run_physical.main(["--simulate", "--slot-ms", "50", "--repeats", "1", "--out", str(tmp_path / "y_SIMULATED")])


def test_two_load_uno_rig_dry_run(tmp_path):
    """The team's build (uno_scheduler: 2 loads, one INA226 each): default shop follows the INFO line."""
    out = tmp_path / "uno_SIMULATED"
    assert run_physical.main(["--simulate", "--sim-loads", "15.1,22.1", "--slot-ms", "50", "--repeats", "1",
                              "--out", str(out)]) == 0
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["meta"]["instance_source"] == "examples/rig_2loads.json" and s["meta"]["loads"] == 2
    assert s["meta"]["per_load_sensors"] is True and all(r["sat"] == 0 for r in s["runs"])
    masks = json.loads((out / "schedules.json").read_text(encoding="utf-8"))["masks"]
    assert set(masks["C"]) <= {0, 1, 2} and 3 in masks["B"]          # C never runs both loads together
    assert s["peak_reduction_C_vs_B"]["predicted_pct"] > 30


def test_two_load_rig_refuses_clipping_and_wrong_shop(tmp_path):
    import rig
    with pytest.raises(rig.RigError, match="measuring range"):          # 12 V / 14 ohm = 0.86 A > 0.8192 A
        run_physical.main(["--simulate", "--sim-loads", "14,22", "--slot-ms", "50", "--repeats", "1",
                           "--out", str(tmp_path / "a_SIMULATED")])
    with pytest.raises(rig.RigError, match="drives 2 loads"):
        run_physical.main(["--simulate", "--sim-loads", "15.1,22.1", "--instance",
                           str(ROOT / "examples/shop_8x3_three_options.json"), "--out", str(tmp_path / "b_SIMULATED")])


def test_rig_2loads_shop_has_a_peak_trade_off():
    from app.core import analyse, choose, kerc_rho_paise
    from app.io import load_instance
    from model.billing import BillingAssumptions
    an = analyse(load_instance(json.loads((ROOT / "examples/rig_2loads.json").read_text(encoding="utf-8"))))
    assert an.front.complete and len(an.front.points) >= 2
    rec = choose(an, kerc_rho_paise(BillingAssumptions(26)))
    assert rec.proven_optimal and rec.metrics.peak_w < an.b_metrics.peak_w


@pytest.mark.skipif(shutil.which("g++") is None, reason="no C++ compiler")
def test_uno_firmware_compiles_and_speaks_the_protocol(tmp_path):
    exe = tmp_path / "uno"
    subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                    "-Wno-unused-function", "-I", str(FW / "host_test_uno" / "stub"), "-x", "c++",
                    str(FW / "uno_scheduler" / "uno_scheduler.ino"), "-x", "none",
                    str(FW / "host_test_uno" / "harness.cpp"), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=120).stdout.splitlines()
    assert out[0] == "READY uno_scheduler v1 ina=ok n_ina=2 loads=2" and "PONG uno_scheduler v1" in out
    assert "I2C 0x26 0x27 0x44 0x45" in out
    info = run_physical.rig_info(type("R", (), {"info": lambda self: next(x for x in out if x.startswith("INFO"))})())
    assert info["loads"] == "2" and info["sensors"] == "perload" and info["sat"] == "0"
    ms = [parse_measure(x) for x in out if x.startswith("M ")]
    assert [round(m["avg_w"], 1) for m in ms[:3]] == [9.5, 6.5, 16.0]
    slots = [parse_slot(x) for x in out if x.startswith("S ")]
    assert [s["mask"] for s in slots] == [1, 2, 3, 0] and slots[3]["avg_w"] == 0
    assert all(abs(s["start_us"] - k * 1_000_000) < 1000 for k, s in enumerate(slots))
    assert "pins after run: 0 0" in out and "ERR unknown command" in out and "ERR bad mask list" in out
    assert out.count("INFO shunt=0.1000 slot_ms=1000 n=4 ina=ok n_ina=2 loads=2 sensors=perload sat=35") == 1
    assert ms[3]["avg_a"] == pytest.approx(0.8192, abs=1e-3)              # 12.6 V on 15 ohm: clipped and flagged


def _arduino_ide_preprocess(ino: Path) -> str:
    """What the Arduino IDE does before compiling a sketch: prototypes of every top-level function go just above the
    first function definition. Types used in those prototypes must therefore be defined before that point."""
    import re
    lines = ino.read_text(encoding="utf-8").splitlines(keepends=True)
    sig = re.compile(r"^((?:static\s+)?(?:const\s+)?[A-Za-z_][\w:<>]*[\s*&]+)(\w+)\s*\(([^)]*)\)\s*(?:const\s*)?\{")
    protos, first = [], None
    for i, line in enumerate(lines):
        m = sig.match(line)
        if m and m.group(2) not in ("if", "for", "while", "switch"):
            first = i if first is None else first
            protos.append(f"{m.group(1)}{m.group(2)}({m.group(3)});\n")
    return "".join(["#include <Arduino.h>\n"] + lines[:first] + protos + lines[first:])


@pytest.mark.skipif(shutil.which("g++") is None, reason="no C++ compiler")
@pytest.mark.parametrize("sketch,stub", [("uno_scheduler", "host_test_uno"), ("esp32_scheduler", "host_test")])
def test_firmware_survives_arduino_ide_prototypes(tmp_path, sketch, stub):
    """Regression: the IDE's auto-prototypes broke the Uno build ('Acc' was not declared in this scope)."""
    src = tmp_path / f"{sketch}.cpp"
    src.write_text(_arduino_ide_preprocess(FW / sketch / f"{sketch}.ino"), encoding="utf-8")
    r = subprocess.run(["g++", "-std=c++17", "-fsyntax-only", "-I", str(FW / stub / "stub"), str(src)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:2000]
