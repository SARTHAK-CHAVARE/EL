// uno_scheduler.ino - EL Tariff Opti physical rig, Arduino UNO version (v1), for the team's 2-load build
// (Smart_Energy_Circuit.pdf):
//   load 1 = 15 ohm 25 W, switched by IRF520 #1 from D5, measured by INA226 #1 at 0x45
//   load 2 = 22 ohm 25 W, switched by IRF520 #2 from D6, measured by INA226 #2 at 0x44
//   LCD 1 at 0x27 shows load 1, LCD 2 at 0x26 shows load 2. I2C on A4 (SDA) / A5 (SCL). Uno powered by USB.
//
// Speaks the same serial protocol as esp32_scheduler v1 (115200 baud, one command per line), so the laptop scripts
// (07_src/testbed/run_physical.py) and the dashboard work with it. Rig power = sum over both sensors of
// |shunt current| x bus voltage (VBS tied to IN-, i.e. the voltage at the load).
//
//   PING                     -> PONG uno_scheduler v1
//   INFO                     -> INFO shunt=.. slot_ms=.. n=.. ina=<ok|err> n_ina=<found> loads=2 sensors=perload sat=<n>
//   SCAN                     -> I2C <addresses found>          (expect 0x26 0x27 0x44 0x45)
//   SHUNT <ohm>              -> OK SHUNT <ohm>                  (0.1 for the R100 boards)
//   SET <mask>               -> OK SET <mask>                   (bit 0 = load 1 on D5, bit 1 = load 2 on D6)
//   OFF                      -> OK OFF
//   MEASURE <ms>             -> M <n> <avg_W> <avg_V> <avg_A> <max_W> <min_W>
//   SCHED <slot_ms> <n> <m1,...,mn> -> OK SCHED <n> <slot_ms>
//   RUN                      -> S <k> <mask> <n> <avg_W> <max_W> <min_W> <avg_V> <avg_A> <start_us>  (one per slot)
//                               then DONE <total_us>; all loads off afterwards. ABORT during a run stops it.
// sat in INFO = samples in the last MEASURE/RUN where a sensor hit its +-81.92 mV full scale (reading clipped).
#include <Arduino.h>
#include <Wire.h>

#define USE_LCD 1  // set to 0 if the LiquidCrystal_I2C library is missing
#if USE_LCD
#include <LiquidCrystal_I2C.h>
LiquidCrystal_I2C lcd1(0x27, 16, 2);
LiquidCrystal_I2C lcd2(0x26, 16, 2);
#endif

static const char FW_VERSION[] = "uno_scheduler v1";
static const uint8_t N_LOADS = 2;
static const uint8_t LOAD_PINS[N_LOADS] = {7, 8};
static const uint8_t INA_ADDR[N_LOADS] = {0x45, 0x44};
static const char *const LOAD_NAME[N_LOADS] = {"L1 15R", "L2 22R"};
static const int MAX_SLOTS = 96;
static const uint32_t MAX_RUN_MS = 30UL * 60UL * 1000UL;

static float shunt_ohm = 0.1f;
static uint32_t slot_ms = 10000;
static int n_slots = 0;
static uint8_t masks[MAX_SLOTS];
static bool ina_found[N_LOADS];
static uint8_t cur_mask = 0;
static unsigned long sat_count = 0;
static float last_w[N_LOADS] = {0, 0};
static float last_v = 0;

// Sample accumulator. Defined before the first function on purpose: the Arduino IDE inserts prototypes of all
// functions above the first one, and those prototypes use this type.
struct Acc {
  uint32_t n;
  double sp, sv, sa;
  double spl[N_LOADS];
  float pmax, pmin;
  void reset() {
    n = 0; sp = sv = sa = 0; pmax = -1e9f; pmin = 1e9f;
    for (uint8_t i = 0; i < N_LOADS; i++) spl[i] = 0;
  }
  float avgP() const { return n ? (float)(sp / n) : NAN; }
  float avgV() const { return n ? (float)(sv / n) : NAN; }
  float avgA() const { return n ? (float)(sa / n) : NAN; }
};

// ------------------------------------------------------------------ INA226 (registers, no extra library)
static bool inaWrite(uint8_t addr, uint8_t reg, uint16_t v) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write((uint8_t)(v >> 8));
  Wire.write((uint8_t)(v & 0xFF));
  return Wire.endTransmission() == 0;
}

static bool inaRead(uint8_t addr, uint8_t reg, uint16_t &v) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom(addr, (uint8_t)2) != 2) return false;
  uint16_t hi = Wire.read(), lo = Wire.read();
  v = (uint16_t)((hi << 8) | lo);
  return true;
}

// Present = manufacturer ID 0x5449 ("TI"). Config: AVG 4, 1.1 ms bus and shunt conversions, continuous (~113 Hz).
static bool inaInit(uint8_t addr) {
  uint16_t id;
  return inaRead(addr, 0xFE, id) && id == 0x5449 && inaWrite(addr, 0x00, 0x4327);
}

static uint8_t nFound() {
  uint8_t n = 0;
  for (uint8_t i = 0; i < N_LOADS; i++) n += ina_found[i];
  return n;
}

// ------------------------------------------------------------------ loads and accumulation
static void setMask(uint8_t m) {
  for (uint8_t i = 0; i < N_LOADS; i++) digitalWrite(LOAD_PINS[i], ((m >> i) & 1) ? HIGH : LOW);
  cur_mask = m;
}

// One sample of both sensors, taken when the first sensor has a new conversion. Returns false if none was ready.
static bool sampleInto(Acc &acc) {
  uint8_t first = ina_found[0] ? INA_ADDR[0] : INA_ADDR[1];
  uint16_t m;
  if (!inaRead(first, 0x06, m) || !(m & 0x0008)) return false;
  float p = 0, v = 0, a = 0, pl[N_LOADS];
  uint8_t nv = 0;
  for (uint8_t i = 0; i < N_LOADS; i++) {
    pl[i] = 0;
    if (!ina_found[i]) continue;
    uint16_t rs, rb;
    if (!inaRead(INA_ADDR[i], 0x01, rs) || !inaRead(INA_ADDR[i], 0x02, rb)) return false;
    int16_t s = (int16_t)rs;
    if (s >= 32760 || s <= -32760) sat_count++;
    float amps = fabs(s * 2.5e-6f / shunt_ohm);   // shunt LSB 2.5 uV; abs: works whichever way IN+/IN- face
    float volts = rb * 1.25e-3f;                  // bus LSB 1.25 mV
    pl[i] = volts * amps;
    p += pl[i]; a += amps; v += volts; nv++;
  }
  if (!nv) return false;
  acc.n++; acc.sp += p; acc.sv += v / nv; acc.sa += a;
  for (uint8_t i = 0; i < N_LOADS; i++) acc.spl[i] += pl[i];
  if (p > acc.pmax) acc.pmax = p;
  if (p < acc.pmin) acc.pmin = p;
  return true;
}

static void keepLast(const Acc &acc) {
  if (!acc.n) return;
  for (uint8_t i = 0; i < N_LOADS; i++) last_w[i] = (float)(acc.spl[i] / acc.n);
  last_v = acc.avgV();
}

// ------------------------------------------------------------------ LCDs
#if USE_LCD
static void lcdLoad(LiquidCrystal_I2C &lcd, uint8_t i, const char *tag) {
  lcd.setCursor(0, 0);
  lcd.print(LOAD_NAME[i]);
  lcd.print(((cur_mask >> i) & 1) ? " ON  " : " OFF ");
  lcd.print(tag);
  lcd.print("    ");
  lcd.setCursor(0, 1);
  if (!ina_found[i]) {
    lcd.print("sensor missing  ");
    return;
  }
  lcd.print(last_w[i], 2);
  lcd.print("W ");
  lcd.print(last_v, 1);
  lcd.print("V    ");
}
#endif

static void lcdShow(const char *tag) {
#if USE_LCD
  lcdLoad(lcd1, 0, tag);
  lcdLoad(lcd2, 1, tag);
#else
  (void)tag;
#endif
}

// ------------------------------------------------------------------ serial
static char line[220];
static int line_len = 0;

static bool readLine() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') { line[line_len] = 0; line_len = 0; return true; }
    if (line_len < (int)sizeof(line) - 1) line[line_len++] = (char)c;
  }
  return false;
}

static void printF(float x, int d) {   // prints nan for empty averages
  if (isnan(x)) Serial.print("nan"); else Serial.print(x, d);
}

static void printSlot(int k, uint8_t mask, const Acc &acc, uint32_t start_us) {
  Serial.print("S "); Serial.print(k); Serial.print(' '); Serial.print(mask); Serial.print(' ');
  Serial.print(acc.n); Serial.print(' ');
  printF(acc.avgP(), 4); Serial.print(' ');
  printF(acc.n ? acc.pmax : NAN, 4); Serial.print(' ');
  printF(acc.n ? acc.pmin : NAN, 4); Serial.print(' ');
  printF(acc.avgV(), 4); Serial.print(' ');
  printF(acc.avgA(), 5); Serial.print(' ');
  Serial.println(start_us);
}

static void runSchedule() {
  if (n_slots <= 0) { Serial.println("ERR no schedule"); return; }
  if (!nFound()) { Serial.println("ERR ina226 not found"); return; }
  sat_count = 0;
  Acc acc, prev;
  acc.reset(); prev.reset();
  uint8_t prev_mask = 0;
  uint32_t prev_start = 0;
  char tag[5];
  const uint32_t t0 = micros();
  for (int k = 0; k < n_slots; k++) {
    const uint32_t boundary = t0 + (uint32_t)k * slot_ms * 1000UL;
    while ((int32_t)(micros() - boundary) < 0) { }
    setMask(masks[k]);                       // switch first, then report and refresh the screens
    const uint32_t start = micros() - t0;
    if (k > 0) { printSlot(k - 1, prev_mask, prev, prev_start); keepLast(prev); }
    tag[0] = 'S'; tag[1] = '0' + ((k + 1) / 10) % 10; tag[2] = '0' + (k + 1) % 10; tag[3] = 0;
    lcdShow(tag);
    acc.reset();
    const uint32_t end = t0 + (uint32_t)(k + 1) * slot_ms * 1000UL;
    while ((int32_t)(micros() - end) < 0) {
      sampleInto(acc);
      if (readLine() && strcmp(line, "ABORT") == 0) {
        setMask(0);
        lcdShow("STOP");
        Serial.println("ABORTED");
        return;
      }
    }
    prev = acc; prev_mask = masks[k]; prev_start = start;
  }
  setMask(0);
  const uint32_t total = micros() - t0;
  keepLast(prev);
  lcdShow("DONE");                           // screens first: the laptop sends its next command after DONE
  printSlot(n_slots - 1, prev_mask, prev, prev_start);
  Serial.print("DONE "); Serial.println((unsigned long)total);
}

static void handle(char *cmd) {
  char *tok = strtok(cmd, " ");
  if (!tok) return;
  if (strcmp(tok, "PING") == 0) {
    Serial.print("PONG "); Serial.println(FW_VERSION);
  } else if (strcmp(tok, "INFO") == 0) {
    Serial.print("INFO shunt="); Serial.print(shunt_ohm, 4);
    Serial.print(" slot_ms="); Serial.print(slot_ms);
    Serial.print(" n="); Serial.print(n_slots);
    Serial.print(nFound() == N_LOADS ? " ina=ok" : " ina=err");
    Serial.print(" n_ina="); Serial.print(nFound());
    Serial.print(" loads="); Serial.print(N_LOADS);
    Serial.print(" sensors=perload sat="); Serial.println(sat_count);
  } else if (strcmp(tok, "SCAN") == 0) {
    Serial.print("I2C");
    for (uint8_t a = 1; a < 127; a++) {
      Wire.beginTransmission(a);
      if (Wire.endTransmission() == 0) { Serial.print(" 0x"); if (a < 16) Serial.print('0'); Serial.print(a, HEX); }
    }
    Serial.println();
  } else if (strcmp(tok, "SHUNT") == 0) {
    char *a = strtok(NULL, " ");
    float r = a ? atof(a) : 0;
    if (r <= 0) { Serial.println("ERR shunt must be > 0"); return; }
    shunt_ohm = r;
    Serial.print("OK SHUNT "); Serial.println(shunt_ohm, 4);
  } else if (strcmp(tok, "SET") == 0) {
    char *a = strtok(NULL, " ");
    int m = a ? atoi(a) : -1;
    if (m < 0 || m >= (1 << N_LOADS)) { Serial.println("ERR mask out of range"); return; }
    setMask((uint8_t)m);
    lcdShow("SET");
    Serial.print("OK SET "); Serial.println(m);
  } else if (strcmp(tok, "OFF") == 0) {
    setMask(0);
    lcdShow("OFF");
    Serial.println("OK OFF");
  } else if (strcmp(tok, "MEASURE") == 0) {
    char *a = strtok(NULL, " ");
    long ms = a ? atol(a) : 0;
    if (ms <= 0 || ms > 600000L) { Serial.println("ERR ms out of range"); return; }
    if (!nFound()) { Serial.println("ERR ina226 not found"); return; }
    sat_count = 0;
    Acc acc;
    acc.reset();
    const uint32_t t0 = millis();
    while ((uint32_t)(millis() - t0) < (uint32_t)ms) sampleInto(acc);
    keepLast(acc);
    lcdShow("MEAS");
    Serial.print("M "); Serial.print(acc.n); Serial.print(' ');
    printF(acc.avgP(), 4); Serial.print(' ');
    printF(acc.avgV(), 4); Serial.print(' ');
    printF(acc.avgA(), 5); Serial.print(' ');
    printF(acc.n ? acc.pmax : NAN, 4); Serial.print(' ');
    printF(acc.n ? acc.pmin : NAN, 4); Serial.println();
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
    Serial.print("OK SCHED "); Serial.print(n_slots); Serial.print(' '); Serial.println(slot_ms);
  } else if (strcmp(tok, "RUN") == 0) {
    runSchedule();
  } else {
    Serial.println("ERR unknown command");
  }
}

void setup() {
  for (uint8_t i = 0; i < N_LOADS; i++) { pinMode(LOAD_PINS[i], OUTPUT); }
  setMask(0);                                          // all loads off from power-up
  Serial.begin(115200);
  Wire.begin();
  Wire.setClock(100000);                               // 100 kHz: safe for the LCD backpacks
#if USE_LCD
  lcd1.init(); lcd1.backlight();
  lcd2.init(); lcd2.backlight();
  lcd1.print("EL Tariff Opti");
  lcd2.print(FW_VERSION);
#endif
  for (uint8_t i = 0; i < N_LOADS; i++) ina_found[i] = inaInit(INA_ADDR[i]);
  Serial.print("READY "); Serial.print(FW_VERSION);
  Serial.print(nFound() == N_LOADS ? " ina=ok" : " ina=err");
  Serial.print(" n_ina="); Serial.print(nFound());
  Serial.print(" loads="); Serial.println(N_LOADS);
  delay(800);
  lcdShow("IDLE");
}

// Idle: keep the screens live (twice a second), but only when the laptop has been quiet for 30 s. A screen refresh
// blocks ~50 ms and the Uno's serial buffer holds only 64 characters, so it must never overlap an incoming command.
void loop() {
  static Acc idle;
  static bool started = false;
  static uint32_t last = 0, last_cmd = 0;
  if (!started) { idle.reset(); started = true; last = last_cmd = millis(); }
  if (readLine()) { handle(line); idle.reset(); last = last_cmd = millis(); return; }
  if (nFound()) {
    const unsigned long s = sat_count;      // idle samples do not count towards INFO sat
    sampleInto(idle);
    sat_count = s;
  }
  if ((uint32_t)(millis() - last) >= 500) {
    if ((uint32_t)(millis() - last_cmd) >= 30000UL && Serial.available() == 0) {
      keepLast(idle);
      lcdShow("LIVE");
    }
    idle.reset();
    last = millis();
  }
}
