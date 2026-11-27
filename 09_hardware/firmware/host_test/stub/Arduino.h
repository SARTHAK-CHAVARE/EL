// Host-side stand-in for the Arduino/ESP32 API, ONLY for compiling and exercising esp32_scheduler.ino on a PC.
// A virtual clock advances 40 us per micros() call; nothing here talks to real hardware.
#pragma once
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <string>
#define HIGH 1
#define LOW 0
#define OUTPUT 1
extern uint64_t g_virtual_us;
extern int g_pin[64];
inline uint32_t micros() { g_virtual_us += 40; return (uint32_t)g_virtual_us; }
inline uint32_t millis() { return (uint32_t)(micros() / 1000); }
inline void pinMode(int, int) {}
inline void digitalWrite(int p, int v) { g_pin[p] = v; }
struct FakeSerial {
  std::deque<char> in;
  std::string out;
  void begin(long) {}
  int available() { return (int)in.size(); }
  int read() { if (in.empty()) return -1; char c = in.front(); in.pop_front(); return (unsigned char)c; }
  void println(const char *s) { out += s; out += "\n"; }
  int printf(const char *fmt, ...) {
    char buf[1024]; va_list ap; va_start(ap, fmt); int n = vsnprintf(buf, sizeof buf, fmt, ap); va_end(ap);
    out += buf; return n;
  }
  void feed(const std::string &s) { for (char c : s) in.push_back(c); }
};
extern FakeSerial Serial;
