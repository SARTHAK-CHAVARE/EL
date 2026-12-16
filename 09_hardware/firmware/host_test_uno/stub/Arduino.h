// Host stand-in for the Arduino AVR API (virtual clock: +40 us per micros() call). Test-only.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <string>
#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define HEX 16
using std::fabs; using std::isnan;
extern uint64_t g_virtual_us;
extern int g_pin[64];
inline uint32_t micros() { g_virtual_us += 40; return (uint32_t)g_virtual_us; }
inline uint32_t millis() { return (uint32_t)(micros() / 1000); }
inline void delay(unsigned long ms) { g_virtual_us += ms * 1000ULL; }
inline void pinMode(int, int) {}
inline void digitalWrite(int p, int v) { g_pin[p] = v; }
struct FakeSerial {
  std::deque<char> in; std::string out;
  void begin(long) {}
  int available() { return (int)in.size(); }
  int read() { if (in.empty()) return -1; char c = in.front(); in.pop_front(); return (unsigned char)c; }
  void print(const char *s) { out += s; }
  void print(char c) { out += c; }
  void print(int v, int b = 10) { pn((long)v, b); }
  void print(unsigned int v, int b = 10) { pn((long)v, b); }
  void print(long v, int b = 10) { pn(v, b); }
  void print(unsigned long v, int b = 10) { pn((long)v, b); }
  void print(double v, int d = 2) {
    if (std::isnan(v)) { out += "nan"; return; }
    char buf[64]; snprintf(buf, sizeof buf, "%.*f", d, v); out += buf; }
  void pn(long v, int b) { char buf[32]; snprintf(buf, sizeof buf, b == 16 ? "%lX" : "%ld", v); out += buf; }
  void println() { out += "\n"; }
  template <typename T> void println(T v) { print(v); out += "\n"; }
  void println(double v, int d) { print(v, d); out += "\n"; }
  void feed(const std::string &s) { for (char c : s) in.push_back(c); }
};
extern FakeSerial Serial;
