// Exercises the firmware's serial protocol against the host stand-ins. Not a measurement of anything.
#include "Arduino.h"
#include "Wire.h"
uint64_t g_virtual_us = 0; int g_pin[64] = {0}; FakeSerial Serial; FakeWire Wire;
const int kLoadPins[4] = {25, 26, 27, 14};
double g_load_ohm[4] = {82.0, 47.0, 33.0, 1e9};
void setup(); void loop();
static std::string run_until(const char *cmd, const char *stop, uint64_t max_loops = 200000000ULL) {
  Serial.out.clear(); Serial.feed(std::string(cmd) + "\n");
  for (uint64_t i = 0; i < max_loops; i++) { loop(); if (Serial.out.find(stop) != std::string::npos) break; }
  return Serial.out;
}
int main() {
  setup();
  printf("%s", Serial.out.c_str());
  printf("%s", run_until("PING", "\n").c_str());
  printf("%s", run_until("SHUNT 0.1", "\n").c_str());
  printf("%s", run_until("SET 9", "\n").c_str());
  printf("%s", run_until("SET 7", "\n").c_str());
  printf("%s", run_until("MEASURE 500", "\n").c_str());
  printf("%s", run_until("SCHED 99 4 1,2,4,7", "\n").c_str());
  printf("%s", run_until("SCHED 1000 4 1,2,4", "\n").c_str());
  printf("%s", run_until("SCHED 1000 4 1,2,4,7", "\n").c_str());
  printf("%s", run_until("RUN", "DONE").c_str());
  printf("pins after run: %d %d %d\n", g_pin[25], g_pin[26], g_pin[27]);
  printf("%s", run_until("INFO", "\n").c_str());
  printf("%s", run_until("BOGUS", "\n").c_str());
  return 0;
}
