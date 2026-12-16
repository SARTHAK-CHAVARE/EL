// Host stand-in for LiquidCrystal_I2C (init/backlight API, as in the team's sketch). ~1.5 ms per character. Test-only.
#pragma once
#include "Arduino.h"
struct LiquidCrystal_I2C {
  char txt[2][17]; int c = 0, r = 0;
  LiquidCrystal_I2C(uint8_t, int, int) { clear(); }
  void init() {} void backlight() {}
  void clear() { memset(txt, ' ', sizeof txt); txt[0][16] = txt[1][16] = 0; c = r = 0; }
  void setCursor(int cc, int rr) { c = cc; r = rr; }
  void put(char ch) { g_virtual_us += 1500; if (c < 16) txt[r][c++] = ch; }
  void print(const char *s) { while (*s) put(*s++); }
  void print(double v, int d) { char b[32]; snprintf(b, sizeof b, "%.*f", d, v); print(b); }
};
