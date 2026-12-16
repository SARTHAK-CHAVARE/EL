#include "Arduino.h"
#include "Wire.h"
#include "LiquidCrystal_I2C.h"
uint64_t g_virtual_us = 0; int g_pin[64] = {0}; double g_supply = 12.0; FakeSerial Serial; FakeWire Wire;
void setup(); void loop();
extern LiquidCrystal_I2C lcd1, lcd2;
static std::string cmd(const char *c, const char *stop = "\n") {
  Serial.out.clear(); Serial.feed(std::string(c) + "\n");
  for (long i = 0; i < 200000000L; i++) { loop(); if (Serial.out.find(stop) != std::string::npos) break; }
  return Serial.out;
}
int main() {
  setup(); printf("%s", Serial.out.c_str());
  const char *cmds[] = {"PING", "INFO", "SCAN", "SHUNT 0.1", "SET 1", "MEASURE 500", "SET 2", "MEASURE 500",
                        "SET 3", "MEASURE 500", "OFF", "SCHED 99 4 1,2,3,0", "SCHED 1000 4 1,2,4,0",
                        "SCHED 1000 4 1,2,3,0"};
  for (const char *c : cmds) printf("%s", cmd(c).c_str());
  printf("%s", cmd("RUN", "DONE").c_str());
  printf("pins after run: %d %d\n", g_pin[5], g_pin[6]);
  printf("%s", cmd("INFO").c_str());
  g_supply = 12.6;  // R100 shunt limit 0.8192 A: 12.6/15.1 = 0.834 A must be flagged
  printf("%s", cmd("SET 1").c_str()); printf("%s", cmd("MEASURE 300").c_str()); printf("%s", cmd("INFO").c_str());
  g_supply = 12.0;
  printf("%s", cmd("OFF").c_str()); printf("%s", cmd("BOGUS").c_str());
  uint64_t t = g_virtual_us; while (g_virtual_us - t < 31000000ULL) loop();   // 31 s quiet -> live screens
  printf("LCD1 [%s|%s]\nLCD2 [%s|%s]\n", lcd1.txt[0], lcd1.txt[1], lcd2.txt[0], lcd2.txt[1]);
  return 0;
}
