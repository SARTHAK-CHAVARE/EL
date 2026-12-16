"""Laptop side of the minimal physical rig: serial client for 09_hardware/firmware/esp32_scheduler, plus a simulator.

``SimulatedRig`` exists ONLY so this code can be tested without hardware. Everything it returns is marked
``simulated=True`` and run_physical.py refuses to write simulated data anywhere except a folder named *SIMULATED*.
Simulated numbers are never measurements and must never be reported as such.
"""
from __future__ import annotations

import random
import time
from typing import Dict, List, Sequence


class RigError(RuntimeError):
    pass


def parse_measure(line: str) -> Dict:
    p = line.split()
    if p[0] != "M" or len(p) != 7:
        raise RigError(f"bad MEASURE reply: {line!r}")
    return dict(n=int(p[1]), avg_w=float(p[2]), avg_v=float(p[3]), avg_a=float(p[4]), max_w=float(p[5]), min_w=float(p[6]))


def parse_slot(line: str) -> Dict:
    p = line.split()
    if p[0] != "S" or len(p) != 10:
        raise RigError(f"bad slot line: {line!r}")
    return dict(slot=int(p[1]), mask=int(p[2]), n=int(p[3]), avg_w=float(p[4]), max_w=float(p[5]), min_w=float(p[6]),
                avg_v=float(p[7]), avg_a=float(p[8]), start_us=int(p[9]))


class SerialRig:
    """The real rig over USB serial (pyserial). Opening the port resets the Arduino Uno and most ESP32 boards, hence
    the wait (and one retry if the board is still starting)."""
    simulated = False

    def __init__(self, port: str, baud: int = 115200, open_wait_s: float = 2.5):
        import serial                                    # pyserial; imported here so tests do not need a port
        self.ser = serial.Serial(port, baud, timeout=1)
        time.sleep(open_wait_s)
        self.ser.reset_input_buffer()
        try:
            self.version = self.ping()
        except RigError:                                 # board still in its bootloader / setup: give it a moment
            time.sleep(2.0)
            self.ser.reset_input_buffer()
            self.version = self.ping()

    def _send(self, line: str) -> None:
        self.ser.write((line + "\n").encode("ascii"))
        self.ser.flush()

    def _readline(self, deadline: float) -> str:
        while time.monotonic() < deadline:
            raw = self.ser.readline()
            if raw:
                s = raw.decode("ascii", "replace").strip()
                if s and not s.startswith("READY"):
                    return s
        raise RigError("timeout waiting for the rig (is the firmware flashed and the port right?)")

    def _expect(self, line: str, prefix: str, timeout_s: float = 5.0) -> str:
        self._send(line)
        s = self._readline(time.monotonic() + timeout_s)
        if s.startswith("ERR"):
            raise RigError(f"{line.split()[0]}: {s}")
        if not s.startswith(prefix):
            raise RigError(f"{line.split()[0]}: unexpected reply {s!r}")
        return s

    def ping(self) -> str:
        return self._expect("PING", "PONG").split(" ", 1)[1]

    def info(self) -> str:
        return self._expect("INFO", "INFO")

    def set_shunt(self, ohm: float) -> None:
        self._expect(f"SHUNT {ohm}", "OK SHUNT")

    def set_mask(self, mask: int) -> None:
        self._expect(f"SET {mask}", "OK SET")

    def off(self) -> None:
        self._expect("OFF", "OK OFF")

    def measure(self, ms: int) -> Dict:
        return parse_measure(self._expect(f"MEASURE {int(ms)}", "M ", timeout_s=ms / 1000 + 5))

    def run(self, slot_ms: int, masks: Sequence[int]) -> Dict:
        self._expect(f"SCHED {int(slot_ms)} {len(masks)} {','.join(map(str, masks))}", "OK SCHED")
        self._send("RUN")
        deadline = time.monotonic() + slot_ms * len(masks) / 1000 + 15
        slots: List[Dict] = []
        while True:
            s = self._readline(deadline)
            if s.startswith("S "):
                slots.append(parse_slot(s))
            elif s.startswith("DONE"):
                return dict(slots=slots, total_us=int(s.split()[1]))
            else:
                raise RigError(f"RUN: {s}")

    def close(self) -> None:
        try:
            self.off()
        finally:
            self.ser.close()


class SimulatedRig:
    """TEST DOUBLE: resistive loads on a 12 V rail with per-sample noise and slot-start jitter. NOT a measurement."""
    simulated = True
    version = "SIMULATED (no hardware)"

    def __init__(self, load_ohm: Sequence[float] = (82.0, 47.0, 33.0), volts: float = 12.0, noise: float = 0.005,
                 jitter_us: int = 300, seed: int = 0, per_load: bool = False):
        self.load_ohm, self.volts, self.noise, self.jitter_us = list(load_ohm), volts, noise, jitter_us
        self.rng = random.Random(seed)
        self.mask = 0
        self.per_load = per_load               # True: one simulated sensor per load (like uno_scheduler)
        self.shunt = 0.1
        self.sat = 0

    def _sat(self, mask: int, n: int) -> int:
        """Simulated clipped samples: a per-load sensor clips when its load exceeds 81.92 mV / shunt."""
        if not self.per_load:
            return 0
        over = any(self.volts / r > 0.08192 / self.shunt for i, r in enumerate(self.load_ohm) if (mask >> i) & 1)
        return n if over else 0

    def _power(self, mask: int) -> float:
        return sum(self.volts ** 2 / r for i, r in enumerate(self.load_ohm) if (mask >> i) & 1)

    def _samples(self, mask: int, ms: int) -> List[float]:
        p = self._power(mask)
        return [max(0.0, p * (1 + self.rng.gauss(0, self.noise))) for _ in range(max(1, int(ms / 8.8)))]

    def info(self) -> str:
        if not self.per_load:
            return "INFO SIMULATED"
        n = len(self.load_ohm)
        return f"INFO SIMULATED ina=ok n_ina={n} loads={n} sensors=perload sat={self.sat}"

    def set_shunt(self, ohm: float) -> None:
        self.shunt = ohm

    def set_mask(self, mask: int) -> None:
        self.mask = mask

    def off(self) -> None:
        self.mask = 0

    def measure(self, ms: int) -> Dict:
        s = self._samples(self.mask, ms)
        self.sat = self._sat(self.mask, len(s))
        return dict(n=len(s), avg_w=sum(s) / len(s), avg_v=self.volts, avg_a=sum(s) / len(s) / self.volts,
                    max_w=max(s), min_w=min(s), simulated=True)

    def run(self, slot_ms: int, masks: Sequence[int]) -> Dict:
        slots = []
        self.sat = 0
        for k, m in enumerate(masks):
            s = self._samples(m, slot_ms)
            self.sat += self._sat(m, len(s))
            slots.append(dict(slot=k, mask=m, n=len(s), avg_w=sum(s) / len(s), max_w=max(s), min_w=min(s),
                              avg_v=self.volts, avg_a=sum(s) / len(s) / self.volts,
                              start_us=k * slot_ms * 1000 + (self.rng.randint(0, self.jitter_us) if k else 80),
                              simulated=True))
        self.mask = 0
        return dict(slots=slots, total_us=len(masks) * slot_ms * 1000, simulated=True)

    def close(self) -> None:
        self.mask = 0
