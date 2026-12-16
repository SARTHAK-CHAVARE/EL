# Minimal physical rig: build and run guide (ROADMAP-FINAL P8)

**What it shows.** The schedules the optimiser computes for the demo's "three trade-off options" shop are played on three
real 12 V loads. The rig measures their combined power and compares measured energy and peak with the model's
prediction.

**Scale.** 15-minute slots become 10 s; 1 W on the rig stands for about 4.9 kW in the model.

**What it does not show.** It does not validate industrial savings: it is a 12 V, watt-scale check that the model's power
aggregation and the schedule timing hold physically.

**Two builds.** Sections 1–7 describe the original design (ESP32, three loads, one INA226 on the common line). The team
built a different one (Arduino Uno, two loads, one INA226 per load); section 8 covers it. The laptop scripts and the
dashboard work with both.

**Data rule.** Only rig measurements are results. The software's `--simulate` mode exists for testing and is always
labelled SIMULATED.

## 1. Parts
| Part | Qty | Role |
|---|---|---|
| ESP32 dev board + USB data cable | 1 | Plays the schedule, reads the sensor |
| INA226 module (CJMCU-226), shunt R100 (0.1 Ω) or R010 (0.01 Ω) | 1 | Measures total current and voltage on the 12 V line |
| Logic-level MOSFET module (AOD4184 / "D4184"), or a 3.3 V-compatible relay board | 3 | Switch one load each |
| Cement resistors 10 W: **82 Ω, 47 Ω, 33 Ω** | 1 each | Machines 1, 2, 3 |
| 12 V 2 A enclosed adapter + female barrel-jack screw connector | 1 | Supply |
| Screw terminals or Wago connectors, jumper wires (M-F), 22 AWG wire | some | Wiring |

At 12 V the three resistors draw 1.76, 3.06 and 4.36 W. That is the same 0.57 : 1 : 1.43 ratio as the example's
8.57, 15 and 21.43 kW machines.

## 2. Wiring
```
 12 V adapter (+) ──► INA226 IN+ ──[shunt]──► INA226 IN−  ══╦══► MOSFET 1  VIN+
                                         (also to VBS/VBUS)  ╠══► MOSFET 2  VIN+
                                                             ╚══► MOSFET 3  VIN+
 12 V adapter (−) ═════════════════════════════════════════════► MOSFET 1,2,3 VIN−   (common ground)

 MOSFET 1 OUT+ ── 82 Ω ── OUT−      (machine 1)
 MOSFET 2 OUT+ ── 47 Ω ── OUT−      (machine 2)
 MOSFET 3 OUT+ ── 33 Ω ── OUT−      (machine 3)

 ESP32 GPIO25 ─► MOSFET 1 SIG/PWM     ESP32 3V3 ─► INA226 VCC
 ESP32 GPIO26 ─► MOSFET 2 SIG/PWM     ESP32 GND ─► INA226 GND, and MOSFET 1/2/3 signal GND
 ESP32 GPIO27 ─► MOSFET 3 SIG/PWM     ESP32 GPIO21 ─► INA226 SDA,  GPIO22 ─► INA226 SCL
```
1. **All** load current must pass through the INA226. It sits between the adapter's + and the three modules' VIN+.
2. If the INA226 board has a **VBS / VBUS** pin, connect it to **IN−**. It measures the voltage the loads see.
3. **Common ground:** the ESP32 GND must connect to the adapter's −, through the module signal GND or a wire. Without
   it the MOSFETs will not switch.
4. Keep the ESP32 powered by USB from the laptop. Do **not** feed 12 V into the ESP32.
5. Labels differ between module makers: power in = VIN+/VIN−, load = OUT+/OUT−, control = SIG (or PWM, IN) plus GND.
   For a relay board, wire each resistor through the relay's COM/NO contacts in place of OUT+/OUT−.

**Safety:**
* The resistors reach 60–80 °C. Mount them on a tile or wood, away from wires and plastic, and do not touch them while
  running.
* Use only an enclosed adapter; never open a mains SMPS.
* Unplug the 12 V supply before rewiring.

## 3. Flash the firmware (Arduino IDE)
1. Arduino IDE → Boards Manager → install **"esp32 by Espressif Systems"**. Select board **"ESP32 Dev Module"** and the
   ESP32's COM port.
2. Open `09_hardware/firmware/esp32_scheduler/esp32_scheduler.ino` and upload. No extra libraries are needed.
3. Open the Serial Monitor at **115200 baud** with **"Newline"** line ending. Press EN/RESET on the board; you should see
   `READY esp32_scheduler v1 ina=ok`.
   * If it says `ina=err`, check SDA/SCL/VCC/GND to the INA226.

## 4. First checks by hand (Serial Monitor, 12 V adapter plugged in)
| Type | Expect |
|---|---|
| `PING` | `PONG esp32_scheduler v1` |
| `SHUNT 0.1` (or `0.01` for an R010 board) | `OK SHUNT 0.1000` |
| `SET 1`, then `MEASURE 2000` | about 1.7–1.8 W (82 Ω on) |
| `SET 2`, then `MEASURE 2000` | about 3.0–3.1 W (47 Ω) |
| `SET 4`, then `MEASURE 2000` | about 4.3–4.4 W (33 Ω) |
| `SET 7`, then `MEASURE 2000` | about 9 W (all three) |
| `OFF` | `OK OFF` |

The MEASURE reply is `M <samples> <avg W> <avg V> <avg A> <max W> <min W>`; expect about 225 samples in 2 s.

Close the Serial Monitor before the next step: only one program can use the port.

## 5. Run the protocol (laptop, in the EL folder, venv active)
```powershell
pip install -r requirements.txt                       # adds pyserial
python 07_src/testbed/run_physical.py --port COM5     # your ESP32 port (Device Manager → Ports)
python 07_src/testbed/plot_physical.py results/physical/<run folder printed above>
```
* **What it does:**
  1. Calibrates: idle plus each load, 3 × 3 s.
  2. Checks the total current against the INA226 limit.
  3. Solves the rig instance (about 10 s).
  4. Plays FCFS, energy-only (B) and peak-aware (C) schedules, 3 repeats each, 32 slots × 10 s: about **50 minutes**.
* **Output:** `results/physical/<timestamp>/` holds `calibration.json`, `rig_instance.json`, `schedules.json`,
  `slots.csv` (every measured slot) and `summary.json`. The script prints predicted vs measured energy and peak, plus the
  peak reduction of C vs B (predicted and measured).
* **Live demo version (about 4 minutes):** `--slot-ms 2000 --repeats 1`.
* **Software test without hardware:** `--simulate`. Output goes to `results/physical_SIMULATED/` and is never a result.

## 6. Troubleshooting
| Symptom | Fix |
|---|---|
| `timeout waiting for the rig` | Wrong COM port; Serial Monitor still open; firmware not flashed |
| A load measures about 0 W | That module's SIG/GND wiring, or the missing common ground (§2 point 3) |
| "too close to the INA226 limit" | The adapter voltage is high, so all three loads exceed the R100 board's 0.82 A. Use an R010 board with `--shunt 0.01`, or replace 33 Ω with 39 Ω (re-run; calibration adapts automatically). |
| Relay board: loads are on when they should be off (inverted) | It is a low-level-trigger board. Set `ACTIVE_LOW = true` near the top of the firmware and re-upload. Power the relay board's VCC from the ESP32's 5V/VIN pin. |
| Powers drift upward during a run | Resistors heating. Expected to be small; it is recorded and shows as slot error. |

## 7. What gets reported (and what not)
* **Reported:**
  * calibrated load powers;
  * per schedule and repeat: predicted vs measured energy and peak (peak = max slot-average power, as in the model);
  * slot-level error;
  * slot-start timing jitter;
  * maximum instantaneous sample (inrush is reported separately; the model ignores it);
  * the measured vs predicted peak reduction of C vs B.
* **Not claimed:** industrial savings, tariff measurements, or anything from `--simulate`.

## 8. The team's build: Arduino Uno, two loads, one INA226 per load
This is the circuit in the team's `Smart_Energy_Circuit.pdf`. The ESP32 on the breadboard is not part of it; lift it
out.

| Machine in the model | Uno pin | Switch | Load | Sensor | Display |
|---|---|---|---|---|---|
| 1 (bit 0 of the mask) | D5 | IRF520 module #1 | 15 Ω 25 W | INA226 #1, address 0x45 | LCD 0x27 |
| 2 (bit 1 of the mask) | D6 | IRF520 module #2 | 22 Ω 25 W | INA226 #2, address 0x44 | LCD 0x26 |

12 V adapter → fuse → both modules' VIN. Each module's V+ → its INA226 IN+ → IN− (VBS tied to IN−) → its resistor →
the module's V−. All grounds common. Uno on USB; 5 V, GND, A4 (SDA) and A5 (SCL) go to all four I2C boards.

### 8.1 Flash
1. Arduino IDE → Board **"Arduino Uno"** and its COM port.
2. Open `09_hardware/firmware/uno_scheduler/uno_scheduler.ino` and upload.
   * It needs only the **LiquidCrystal I2C** library, which the team's own sketch already uses.
   * No INA226 library: the firmware reads the sensor registers directly.
   * Without the LCD library, set `USE_LCD 0` at the top of the sketch.
3. Serial Monitor at **115200 baud**, **"Newline"**. Expect `READY uno_scheduler v1 ina=ok n_ina=2 loads=2`.

The team's original sketch (fixed 5 s cycle at 9600 baud) cannot take schedules from the laptop. Flash it back afterwards
if you want its stand-alone display.

### 8.2 First checks by hand (12 V adapter plugged in)
| Type | Expect |
|---|---|
| `SCAN` | `I2C 0x26 0x27 0x44 0x45` (a missing address = that board's wiring or address jumpers) |
| `SET 1`, then `MEASURE 2000` | about 9.5 W, 0.79 A (15 Ω on) |
| `SET 2`, then `MEASURE 2000` | about 6.5 W, 0.54 A (22 Ω) |
| `SET 3`, then `MEASURE 2000` | about 16 W (both) |
| `INFO` | ends in `sat=0` (no clipped readings) |
| `OFF` | `OK OFF` |

Expect about 225 samples in 2 s. These figures are for a 12.0 V adapter; yours will differ a little, and the calibration
uses what is measured.

Close the Serial Monitor before the next step.

### 8.3 Run
```powershell
python 07_src/testbed/run_physical.py --port COM5 --slot-ms 2000 --repeats 1   # live demo, about 4 minutes
python 07_src/testbed/run_physical.py --port COM5                              # full protocol, about 50 minutes
python 07_src/testbed/plot_physical.py results/physical/<run folder printed above>
```
* **Shop.** The script reads the firmware's INFO line, sees two loads and uses `examples/rig_2loads.json`: 6 jobs on 2
  machines under the KERC-shaped tariff.
* **Current check.** Each load is checked against its own sensor. The script stops if any reading was clipped.
* **What the model predicts.** In the software dry run (`--simulate --sim-loads 15.1,22.1`, not a measurement):
  * the energy-only schedule B runs both loads together (about 16 W);
  * the peak-aware schedule C never does (peak about 9.5 W);
  * the predicted peak cut is about 40 %.

  Your predicted figure comes from your calibration; the measured one from the rig.
* **Dashboard.** `python -m streamlit run 07_src/app/ui.py` → sidebar "View" → Study dashboard → Rig tab.
* **LCDs.** During a run each display shows its load's state and the slot number. Live volts and watts return after
  30 s without commands. The firmware never updates the displays while the laptop is talking to it, so the serial link
  stays reliable.

### 8.4 Cautions and troubleshooting
| Symptom | Fix |
|---|---|
| The resistors get very hot | Expected: 9.5 W and 6.5 W. Aluminium 25 W resistors reach 25 W only on a heatsink. Screw them to a metal plate, keep them off plastic and wires, and don't touch them during or just after a run. |
| "exceeded their INA226's measuring range" or `sat=` above 0 | The 15 Ω load draws 0.79 A, close to the R100 board's 0.82 A limit; an adapter above about 12.3 V pushes it over. Use an 18 Ω resistor for load 1, or an R010 board with `--shunt 0.01`. Calibration adapts automatically. |
| `READY ... ina=err n_ina=1` | One sensor is not answering: `SCAN` shows which address is missing. |
| "the firmware drives 2 loads but ... has 3 machines" | Leave out `--instance`, or give a 2-machine shop. |
| A display is blank or shows blocks | Turn the contrast screw on its backpack. If `SCAN` shows 0x3F instead of 0x27, change the address at the top of the sketch. |
| `timeout waiting for the rig` | Wrong COM port, the Serial Monitor is still open, or the sketch is not flashed. |

