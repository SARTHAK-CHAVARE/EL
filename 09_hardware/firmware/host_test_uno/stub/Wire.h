// Host stand-in: I2C bus with INA226 at 0x45 (load 1, pin 5, 15 ohm) and 0x44 (load 2, pin 6, 22 ohm), LCD backpacks
// at 0x26/0x27. Loads are resistors on g_supply volts, high-side 0.1 ohm shunts. Test-only.
#pragma once
#include "Arduino.h"
extern double g_supply;
struct FakeWire {
  uint8_t addr = 0, ptr[128] = {0}, buf[3]; int n = 0; std::deque<uint8_t> rx; uint64_t last_conv[128] = {0};
  void begin() {}
  void setClock(unsigned long) {}
  static bool present(uint8_t a) { return a == 0x44 || a == 0x45 || a == 0x26 || a == 0x27; }
  void beginTransmission(uint8_t a) { addr = a; n = 0; }
  size_t write(uint8_t b) { if (n < 3) buf[n] = b; n++; return 1; }
  uint8_t endTransmission(bool = true) { if (!present(addr)) return 2; if (n >= 1) ptr[addr] = buf[0]; return 0; }
  static double amps(uint8_t a) {
    int pin = a == 0x45 ? 5 : 6; double r = a == 0x45 ? 15.0 : 22.0;
    return g_pin[pin] ? g_supply / (r + 0.1) : 0.0; }
  uint8_t requestFrom(uint8_t a, uint8_t cnt) {
    if (!(a == 0x44 || a == 0x45)) return 0;
    uint16_t v = 0; double i = amps(a);
    switch (ptr[a]) {
      case 0x01: { long raw = std::lround(i * 0.1 / 2.5e-6); if (raw > 32767) raw = 32767; v = (uint16_t)(int16_t)raw; break; }
      case 0x02: v = (uint16_t)std::lround((g_supply - i * 0.1) / 1.25e-3); break;
      case 0x06: if (g_virtual_us - last_conv[a] >= 8800) { last_conv[a] = g_virtual_us; v = 0x0008; } break;
      case 0xFE: v = 0x5449; break;
      case 0xFF: v = 0x2260; break;
    }
    rx.clear(); rx.push_back(v >> 8); rx.push_back(v & 0xFF); return cnt; }
  int read() { int b = rx.front(); rx.pop_front(); return b; }
};
extern FakeWire Wire;
