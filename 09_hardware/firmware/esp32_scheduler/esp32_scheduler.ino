// esp32_scheduler.ino - EL Tariff Opti minimal physical rig, firmware v1
//
// Plays a slot schedule on up to 4 switched 12 V loads (one per "machine") and measures the aggregate power on the
// common 12 V line with one INA226. The laptop (07_src/testbed/run_physical.py) sends commands over USB serial.
//
// Wiring (09_hardware/RIG-BUILD.md): INA226 SDA->GPIO21, SCL->GPIO22, VCC->3V3, GND->GND (address 0x40).
// MOSFET module SIG inputs: machine 1->GPIO25, 2->GPIO26, 3->GPIO27, 4->GPIO14. ESP32 GND = 12 V supply minus.
//
// Serial protocol (115200 baud, one command per line, replies start with a keyword):
//   PING                     -> PONG esp32_scheduler v1
//   INFO                     -> INFO shunt=<ohm> slot_ms=<ms> n=<slots> ina=<ok|err>
//   SHUNT <ohm>              -> OK SHUNT <ohm>          (0.1 for an R100 shunt, 0.01 for R010)
//   SET <mask>               -> OK SET <mask>           (bit m-1 = machine m on)
//   OFF                      -> OK OFF
//   MEASURE <ms>             -> M <n> <avg_W> <avg_V> <avg_A> <max_W> <min_W>   (current mask, for <ms> ms)
//   SCHED <slot_ms> <n> <m1,m2,...,mn>  -> OK SCHED <n> <slot_ms>
//   RUN                      -> one line per slot: S <k> <mask> <n> <avg_W> <max_W> <min_W> <avg_V> <avg_A> <start_us>
//                               then DONE <total_us>. All loads are off afterwards. "ABORT" during a run stops it.
// Errors: ERR <reason>. Power = bus voltage (load side) x shunt current; peak in the model = max slot-average power.
#include <Arduino.h>
#include <Wire.h>

static const char *FW_VERSION = "esp32_scheduler v1";
static const int N_LOADS = 4;
static const int LOAD_PINS[N_LOADS] = {25, 26, 27, 14};
// Set to true for relay boards that switch ON when their input is LOW ("low-level trigger"). MOSFET modules: false.
static const bool ACTIVE_LOW = false;
static const uint8_t INA_ADDR = 0x40;
static const int MAX_SLOTS = 96;
static const uint32_t MAX_RUN_MS = 30UL * 60UL * 1000UL;   // keeps micros() arithmetic far from wrap-around

static float shunt_ohm = 0.1f;
static uint32_t slot_ms = 10000;
static int n_slots = 0;
static uint8_t masks[MAX_SLOTS];
static bool ina_ok = false;

// Sample accumulator. Defined before the first function on purpose: the Arduino IDE inserts prototypes of all
// functions above the first one, and those prototypes use this type.
struct Acc {
  uint32_t n;
  double sp, sv, sa;
  float pmax, pmin;
  void reset() { n = 0; sp = sv = sa = 0; pmax = -1e9f; pmin = 1e9f; }
  void add(float v, float a) {
    float p = v * a;
    n++; sp += p; sv += v; sa += a;
    if (p > pmax) pmax = p;
    if (p < pmin) pmin = p;
  }
  float avgP() const { return n ? (float)(sp / n) : NAN; }
  float avgV() const { return n ? (float)(sv / n) : NAN; }
  float avgA() const { return n ? (float)(sa / n) : NAN; }
};

// ------------------------------------------------------------------ INA226
static bool inaWrite(uint8_t reg, uint16_t v) {
  Wire.beginTransmission(INA_ADDR);
  Wire.write(reg);
  Wire.write((uint8_t)(v >> 8));
  Wire.write((uint8_t)(v & 0xFF));
  return Wire.endTransmission() == 0;
}

static bool inaRead(uint8_t reg, uint16_t &v) {
  Wire.beginTransmission(INA_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;   // plain stop: works on every ESP32 Arduino core version
  if (Wire.requestFrom((int)INA_ADDR, 2) != 2) return false;
  uint16_t hi = Wire.read(), lo = Wire.read();
  v = (uint16_t)((hi << 8) | lo);
  return true;
}

// AVG = 4, bus and shunt conversion 1.1 ms, continuous shunt + bus: one new sample about every 8.8 ms (~113 Hz).
static bool inaInit() { return inaWrite(0x00, 0x4327); }

static bool inaReady() {            // conversion-ready flag (Mask/Enable register bit 3); reading clears it
  uint16_t m;
  return inaRead(0x06, m) && (m & 0x0008);
}

static bool inaSample(float &volts, float &amps) {
  uint16_t rs, rb;
  if (!inaRead(0x01, rs) || !inaRead(0x02, rb)) return false;
  amps = ((int16_t)rs) * 2.5e-6f / shunt_ohm;   // shunt voltage LSB 2.5 uV
  volts = rb * 1.25e-3f;                        // bus voltage LSB 1.25 mV
  return true;
}

// ------------------------------------------------------------------ loads and accumulation
static void setMask(uint8_t m) {
  for (int i = 0; i < N_LOADS; i++) digitalWrite(LOAD_PINS[i], (((m >> i) & 1) != ACTIVE_LOW) ? HIGH : LOW);
}

static void sampleInto(Acc &acc) {
  if (!inaReady()) return;
  float v, a;
  if (inaSample(v, a)) acc.add(v, a);
}

// ------------------------------------------------------------------ serial input
static char line[512];
static int line_len = 0;

static bool readLine() {           // non-blocking; true when a full line is in `line`
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') { line[line_len] = 0; line_len = 0; return true; }
    if (line_len < (int)sizeof(line) - 1) line[line_len++] = (char)c;
  }
  return false;
}

static void printSlot(int k, uint8_t mask, const Acc &acc, uint32_t start_us) {
  Serial.printf("S %d %u %lu %.4f %.4f %.4f %.4f %.5f %lu\n", k, (unsigned)mask, (unsigned long)acc.n, acc.avgP(),
                acc.n ? acc.pmax : NAN, acc.n ? acc.pmin : NAN, acc.avgV(), acc.avgA(), (unsigned long)start_us);
}

static void runSchedule() {
  if (n_slots <= 0) { Serial.println("ERR no schedule"); return; }
  if (!ina_ok) { Serial.println("ERR ina226 not found"); return; }
  Acc acc, prev;
  uint8_t prev_mask = 0;
  uint32_t prev_start = 0;
  const uint32_t t0 = micros();
  for (int k = 0; k < n_slots; k++) {
    const uint32_t boundary = t0 + (uint32_t)k * slot_ms * 1000UL;
    while ((int32_t)(micros() - boundary) < 0) { }
    setMask(masks[k]);                                   // switch first, report the finished slot afterwards
    const uint32_t start = micros() - t0;
    if (k > 0) printSlot(k - 1, prev_mask, prev, prev_start);
    acc.reset();
    const uint32_t end = t0 + (uint32_t)(k + 1) * slot_ms * 1000UL;
    while ((int32_t)(micros() - end) < 0) {
      sampleInto(acc);
      if (readLine() && strcmp(line, "ABORT") == 0) {
        setMask(0);
        Serial.println("ABORTED");
        return;
      }
    }
    prev = acc; prev_mask = masks[k]; prev_start = start;
  }
  setMask(0);
  printSlot(n_slots - 1, prev_mask, prev, prev_start);
  Serial.printf("DONE %lu\n", (unsigned long)(micros() - t0));
}

static void handle(char *cmd) {
  char *tok = strtok(cmd, " ");
  if (!tok) return;
  if (strcmp(tok, "PING") == 0) {
    Serial.printf("PONG %s\n", FW_VERSION);
  } else if (strcmp(tok, "INFO") == 0) {
    Serial.printf("INFO shunt=%.4f slot_ms=%lu n=%d ina=%s\n", shunt_ohm, (unsigned long)slot_ms, n_slots,
                  ina_ok ? "ok" : "err");
  } else if (strcmp(tok, "SHUNT") == 0) {
    char *a = strtok(NULL, " ");
    float r = a ? atof(a) : 0;
    if (r <= 0) { Serial.println("ERR shunt must be > 0"); return; }
    shunt_ohm = r;
    Serial.printf("OK SHUNT %.4f\n", shunt_ohm);
  } else if (strcmp(tok, "SET") == 0) {
    char *a = strtok(NULL, " ");
    int m = a ? atoi(a) : -1;
    if (m < 0 || m >= (1 << N_LOADS)) { Serial.println("ERR mask out of range"); return; }
    setMask((uint8_t)m);
    Serial.printf("OK SET %d\n", m);
  } else if (strcmp(tok, "OFF") == 0) {
    setMask(0);
    Serial.println("OK OFF");
  } else if (strcmp(tok, "MEASURE") == 0) {
    char *a = strtok(NULL, " ");
    long ms = a ? atol(a) : 0;
    if (ms <= 0 || ms > 600000) { Serial.println("ERR ms out of range"); return; }
    if (!ina_ok) { Serial.println("ERR ina226 not found"); return; }
    Acc acc;
    acc.reset();
    const uint32_t t0 = millis();
    while ((uint32_t)(millis() - t0) < (uint32_t)ms) sampleInto(acc);
    Serial.printf("M %lu %.4f %.4f %.5f %.4f %.4f\n", (unsigned long)acc.n, acc.avgP(), acc.avgV(), acc.avgA(),
                  acc.n ? acc.pmax : NAN, acc.n ? acc.pmin : NAN);
  } else if (strcmp(tok, "SCHED") == 0) {
    char *a = strtok(NULL, " "), *b = strtok(NULL, " "), *c = strtok(NULL, " ");
    long sm = a ? atol(a) : 0, n = b ? atol(b) : 0;
    if (sm < 100 || n <= 0 || n > MAX_SLOTS || !c) { Serial.println("ERR bad SCHED arguments"); return; }
    if ((uint32_t)sm * (uint32_t)n > MAX_RUN_MS) { Serial.println("ERR run longer than 30 min"); return; }
    int k = 0;
    for (char *m = strtok(c, ","); m; m = strtok(NULL, ",")) {
      int v = atoi(m);
      if (k >= n || v < 0 || v >= (1 << N_LOADS)) { Serial.println("ERR bad mask list"); return; }
      masks[k++] = (uint8_t)v;
    }
    if (k != n) { Serial.println("ERR mask count != n"); return; }
    slot_ms = (uint32_t)sm;
    n_slots = (int)n;
    Serial.printf("OK SCHED %d %lu\n", n_slots, (unsigned long)slot_ms);
  } else if (strcmp(tok, "RUN") == 0) {
    runSchedule();
  } else {
    Serial.println("ERR unknown command");
  }
}

void setup() {
  for (int i = 0; i < N_LOADS; i++) { pinMode(LOAD_PINS[i], OUTPUT); }
  setMask(0);                                         // all loads off from power-up
  Serial.begin(115200);
  Wire.begin(21, 22);
  Wire.setClock(400000);
  ina_ok = inaInit();
  Serial.printf("READY %s ina=%s\n", FW_VERSION, ina_ok ? "ok" : "err");
}

void loop() {
  if (readLine()) handle(line);
}
