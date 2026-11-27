// Host-side INA226 model on a fake I2C bus: loads are resistors on a 12 V rail switched by the load pins.
#pragma once
#include "Arduino.h"
extern const int kLoadPins[4];
extern double g_load_ohm[4];
struct FakeWire {
  uint8_t ptr = 0; int written = 0; uint8_t txbuf[3]; std::deque<uint8_t> rx; uint64_t last_conv = 0;
  void begin(int, int) {}
  void setClock(long) {}
  void beginTransmission(uint8_t) { written = 0; }
  void write(uint8_t b) { if (written < 3) txbuf[written] = b; written++; }
  uint8_t endTransmission(bool = true) { if (written >= 1) ptr = txbuf[0]; return 0; }
  double current() { double a = 0; for (int i = 0; i < 4; i++) if (g_pin[kLoadPins[i]]) a += 12.0 / (g_load_ohm[i] + 0.1 * 0); return a; }
  int requestFrom(int, int n) {
    uint16_t v = 0;
    double a = current();
    if (ptr == 0x01) v = (uint16_t)(int16_t)std::lround(a * 0.1 / 2.5e-6);
    else if (ptr == 0x02) v = (uint16_t)std::lround((12.0 - a * 0.1) / 1.25e-3);
    else if (ptr == 0x06) { if (g_virtual_us - last_conv >= 8800) { last_conv = g_virtual_us; v = 0x0008; } }
    rx.clear(); rx.push_back(v >> 8); rx.push_back(v & 0xFF);
    return n;
  }
  int read() { int b = rx.front(); rx.pop_front(); return b; }
};
extern FakeWire Wire;
