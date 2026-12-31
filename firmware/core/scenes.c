#include "scenes.h"

#include <string.h>

enum { WARM = 0xFF9A3C, GOLD = 0xFFB020, RED = 0xFF1408, GREEN = 0x10D030, BLUE = 0x1838FF, VIOLET = 0x8020FF };
#define PCT(p) ((uint32_t) (p) * 65535u / 100u)

static px_t const black = {0, 0, 0};

// One soft event per slot of time, at a random moment inside the slot, or none. *rnd describes it for the caller.
static uint32_t spark(uint32_t seed, uint32_t t, uint32_t slot, uint32_t percent, uint32_t up, uint32_t hold, uint32_t down,
                      uint32_t *rnd) {
  uint32_t const h = hash32(seed, t / slot);
  uint32_t const len = up + hold + down;
  uint32_t const start = len < slot ? (h >> 8) % (slot - len) : 0;
  uint32_t const at = t % slot;
  *rnd = hash32(h, 7);
  if ((h & 255u) * 100u >= percent * 256u || at < start) return 0;
  return bump16(at - start, up, hold, down);
}

static uint32_t phase16(uint32_t t, uint32_t period) { return ramp16(t % period, period); }

static px_t hue(uint32_t h) {
  px_t const p = {(uint16_t) wave16(h + 32768u), (uint16_t) wave16(h + 32768u - 21845u), (uint16_t) wave16(h + 32768u + 21845u)};
  return p;
}

static px_t ornament(uint32_t rnd) {
  static uint32_t const c[4] = {RED, GREEN, BLUE, GOLD};
  return px_rgb(c[rnd & 3u]);
}

// ---------------------------------------------------------------- festive
static void garland_led(scene_in_t const *in, uint32_t lane, uint32_t slot, uint32_t base, px_t *out) {
  uint32_t rnd;
  uint32_t const s = in->seed + lane * 977u;
  uint32_t const b = base + mul16(noise16(s, in->t, 2300), PCT(16));
  *out = px_scale(in->c1, b);
  // now and then an ornament colour replaces the white
  uint32_t k = spark(s ^ 0xA5A5u, in->t, 9000 + lane * 1700u, 65, 700, 1100, 1500, &rnd);
  *out = px_mix(*out, px_scale(ornament(rnd), PCT(88)), k);
  // single soft sparkles
  k = spark(s ^ 0x5A5Au, in->t, slot, 72, 90, 40, 750, &rnd);
  *out = px_mix(*out, px_rgb(0xFFD8A0), mul16(k, PCT(55) + mul16(rnd & 0xFFFFu, PCT(45))));
}
static void d_garland(scene_in_t const *in, frame_t *out) {
  garland_led(in, 1, 2900, PCT(44), &out->tip);
  garland_led(in, 2, 3700, PCT(36), &out->side);
}

static void d_classic(scene_in_t const *in, frame_t *out) {
  uint32_t const turn = 16000;
  uint32_t const at = in->t % turn;
  uint32_t const s = in->seed & 3u;  // this bulb's place in the four colours
  uint32_t t = in->t, rnd, k;
  px_t a, b;
  switch ((in->t / turn) % 8u) {
    default:
    case 0:  // in waves: the colours follow each other, the side half a step behind
      k = ease16(phase16(t, 2400));
      a = px_mix(ornament(t / 2400 + s), ornament(t / 2400 + s + 1u), k);
      t += 1200;
      k = ease16(phase16(t, 2400));
      b = px_mix(ornament(t / 2400 + s), ornament(t / 2400 + s + 1u), k);
      break;
    case 1:  // sequential: one after the other
      a = px_scale(ornament(t / 2000 + s), bump16(t % 2000, 150, 600, 250));
      t += 1000;
      b = px_scale(ornament(t / 2000 + s + 1u), bump16(t % 2000, 150, 600, 250));
      break;
    case 2:  // slo-glo
      a = px_scale(ornament(t / 4000 + s), wave16(phase16(t, 4000)));
      b = px_scale(ornament(t / 4000 + s + 2u), wave16(phase16(t, 4000)));
      break;
    case 3:  // chasing: tip and side change places
      k = ease16(ramp16(t % 700, 180));
      k = (t / 700) & 1u ? k : 65535u - k;
      a = px_scale(ornament(t / 1400 + s), k);
      b = px_scale(ornament(t / 1400 + s), 65535u - k);
      break;
    case 4:  // slow fade, all in warm white
      a = b = px_scale(in->c1, wave16(phase16(t, 6000)));
      break;
    case 5:  // twinkle
      a = px_mix(px_scale(ornament(s), PCT(45)), px_rgb(0xFFFFFF), spark(in->seed, t, 1500, 80, 60, 40, 400, &rnd));
      b = px_mix(px_scale(ornament(s + 1u), PCT(45)), px_rgb(0xFFFFFF), spark(in->seed + 9u, t, 1900, 80, 60, 40, 400, &rnd));
      break;
    case 6:  // combination: two colours breathe against each other
      k = wave16(phase16(t, 3200));
      a = px_mix(ornament(s), ornament(s + 1u), k);
      b = px_mix(ornament(s + 1u), ornament(s), k);
      break;
    case 7:  // steady on
      a = ornament(s);
      b = ornament(s + 2u);
      break;
  }
  k = bump16(at, 400, turn - 800, 400);  // from one programme to the next through the dark
  out->tip = px_scale(a, k);
  out->side = px_scale(b, k);
}

static void d_tree(scene_in_t const *in, frame_t *out) {
  static uint32_t const orn[4] = {RED, GOLD, BLUE, 0xE02080};
  uint32_t rnd;
  uint32_t const slot = 6500;
  px_t const needle = px_mix(in->c1, px_rgb(0x28B018), noise16(in->seed, in->t, 5200));
  out->tip = px_scale(needle, PCT(30) + mul16(noise16(in->seed + 1u, in->t, 3100), PCT(28)));
  out->side = px_scale(needle, PCT(34) + mul16(noise16(in->seed + 2u, in->t, 3900), PCT(30)));
  uint32_t const k = spark(in->seed ^ 0x77u, in->t, slot, 85, 900, 1300, 1900, &rnd);
  px_t *const where = rnd & 256u ? &out->tip : &out->side;
  *where = px_mix(*where, px_rgb(orn[rnd & 3u]), k);
}

static void d_snow(scene_in_t const *in, frame_t *out) {
  uint32_t rnd;
  px_t const sky = px_scale(in->c2, PCT(20) + mul16(noise16(in->seed, in->t, 6000), PCT(12)));
  uint32_t const slot = 2600, late = 420;
  uint32_t const a = spark(in->seed + 3u, in->t + late, slot, 82, 260, 80, 620, &rnd);
  uint32_t const size = PCT(45) + mul16(rnd & 0xFFFFu, PCT(55));
  uint32_t const b = spark(in->seed + 3u, in->t, slot, 82, 300, 160, 1300, &rnd);  // lands and melts
  uint32_t const size_b = PCT(40) + mul16(rnd & 0xFFFFu, PCT(45));
  out->tip = px_mix(sky, in->c1, mul16(a, size));
  out->side = px_mix(sky, in->c1, mul16(b, size_b));
}

static void d_candle(scene_in_t const *in, frame_t *out) {
  uint32_t const slow = noise16(in->seed, in->t, 1700);
  uint32_t const mid = noise16(in->seed + 1u, in->t, 430);
  uint32_t const fast = noise16(in->seed + 2u, in->t, 110);
  uint32_t rnd;
  uint32_t const draught = spark(in->seed + 3u, in->t, 7000, 60, 160, 120, 900, &rnd);
  uint32_t v = PCT(62) + mul16(slow, PCT(18)) + mul16(mid, PCT(12)) + mul16(fast, PCT(5));
  v = mul16(v, 65535u - mul16(draught, PCT(34)));
  px_t const flame = px_mix(in->c2, in->c1, v);  // a small flame is redder
  out->tip = px_scale(flame, v);
  out->side = px_scale(px_mix(in->c2, in->c1, mul16(v, PCT(70))), mul16(v, PCT(62)));
}

static void d_champagne(scene_in_t const *in, frame_t *out) {
  uint32_t rnd, side = 0, tip = 0;
  for (uint32_t i = 0; i < 3; i++) {  // three streams of bubbles, each passes the side first
    uint32_t const slot = 1900 + i * 730u, s = in->seed + i * 31u, late = 380;
    uint32_t a = spark(s, in->t + late, slot, 70, 140, 40, 460, &rnd);
    a = mul16(a, PCT(35) + mul16(rnd & 0xFFFFu, PCT(40)));
    uint32_t b = spark(s, in->t, slot, 70, 110, 30, 560, &rnd);
    b = mul16(b, PCT(55) + mul16(rnd & 0xFFFFu, PCT(45)));
    if (a > side) side = a;
    if (b > tip) tip = b;
  }
  px_t const wine = px_scale(in->c1, PCT(30) + mul16(noise16(in->seed, in->t, 4100), PCT(10)));
  out->side = px_mix(wine, in->c1, side);
  out->tip = px_mix(wine, in->c2, tip);
}

static void d_fireworks(scene_in_t const *in, frame_t *out) {
  static uint32_t const shell[6] = {0xFF3018, 0xFFC040, 0x30FF50, 0x3060FF, 0xC040FF, 0xFFFFFF};
  uint32_t const slot = 5200;
  uint32_t const h = hash32(in->seed, in->t / slot);
  uint32_t const wait = (h >> 4) % 1200u;
  uint32_t const at = in->t % slot;
  px_t const col = px_rgb(shell[h % 6u]);
  out->tip = out->side = black;
  if (at < wait) return;
  uint32_t t = at - wait;
  if (t < 800) {  // the rocket climbs from the side to the tip
    px_t const trail = px_rgb(0xFF7018);
    out->side = px_scale(trail, mul16(bump16(t, 120, 200, 480), PCT(45)));
    out->tip = px_scale(trail, mul16(ramp16(t, 800), PCT(30)));
    return;
  }
  t -= 800;
  uint32_t const burst = t < 60 ? ramp16(t, 60) : 65535u - ramp16(t - 60, 1500);
  uint32_t const fade = mul16(burst, burst);
  px_t const flash = px_mix(px_rgb(0xFFF0D0), col, ramp16(t, 260));
  out->tip = px_scale(flash, fade);
  out->side = px_scale(col, mul16(t < 160 ? ramp16(t, 160) : 65535u - ramp16(t - 160, 1700), PCT(80)));
  if (t > 500) {  // embers
    uint32_t const left = 65535u - ramp16(t - 500, 2600);
    uint32_t const glow = mul16(left, PCT(22) + mul16(noise16(in->seed + 5u, in->t, 90), PCT(20)));
    out->tip = px_max(out->tip, px_scale(px_rgb(0xFF6010), glow));
    out->side = px_max(out->side, px_scale(px_rgb(0xFF4808), mul16(glow, PCT(80))));
  }
}

static void d_aurora(scene_in_t const *in, frame_t *out) {
  px_t const teal = px_rgb(0x10C0A0);
  for (uint32_t i = 0; i < 2; i++) {
    uint32_t const s = in->seed + i * 101u;
    px_t c = px_mix(in->c1, teal, noise16(s, in->t, 9000));
    c = px_mix(c, in->c2, ease16(noise16(s + 1u, in->t, 13000)));
    c = px_scale(c, PCT(26) + mul16(noise16(s + 2u, in->t, 7000), PCT(56)));
    if (i) out->side = c;
    else out->tip = c;
  }
}

// ---------------------------------------------------------------- calm
static void d_ocean(scene_in_t const *in, frame_t *out) {
  uint32_t const swell = wave16(phase16(in->t, 7000));
  uint32_t const late = wave16(phase16(in->t + 5600, 7000));
  px_t const foam = px_rgb(0x90E8FF);
  out->side = px_scale(px_mix(in->c1, in->c2, swell), PCT(35) + mul16(swell, PCT(40)));
  out->tip = px_scale(px_mix(in->c1, in->c2, late), PCT(30) + mul16(late, PCT(45)));
  if (late > PCT(80)) out->tip = px_mix(out->tip, foam, mul16((late - PCT(80)) * 5u > 65535u ? 65535u : (late - PCT(80)) * 5u, PCT(45)));
}

static void d_sunrise(scene_in_t const *in, frame_t *out) {  // n: minutes, 20 when not given
  static uint32_t const sky[5] = {0x100004, 0x601008, 0xD04010, 0xFF9030, 0xFFE0A8};
  uint32_t const total = (in->look->n ? in->look->n : 20u) * 60000u;
  uint32_t const x = ramp16(in->elapsed, total);
  uint32_t const pos = mul16(x, 65535u) * 4u;
  uint32_t const i = pos >> 16;
  out->tip = px_mix(px_rgb(sky[i]), px_rgb(sky[i < 4 ? i + 1 : 4]), pos & 0xFFFFu);
  uint32_t const low = pos > 32768u ? pos - 32768u : 0;  // the side is the horizon: a little behind
  uint32_t const j = low >> 16;
  out->side = px_mix(px_rgb(sky[j]), px_rgb(sky[j < 4 ? j + 1 : 4]), low & 0xFFFFu);
}

static void d_rain(scene_in_t const *in, frame_t *out) {
  uint32_t rnd;
  px_t const cloud = px_scale(in->c1, PCT(24) + mul16(noise16(in->seed, in->t, 5000), PCT(14)));
  uint32_t const a = spark(in->seed + 1u, in->t + 160, 1300, 75, 40, 20, 320, &rnd);
  uint32_t const b = spark(in->seed + 1u, in->t, 1300, 75, 60, 40, 700, &rnd);
  out->tip = px_mix(cloud, in->c2, mul16(a, PCT(38)));
  out->side = px_mix(cloud, in->c2, mul16(b, PCT(50)));
}

static void d_embers(scene_in_t const *in, frame_t *out) {
  uint32_t rnd;
  uint32_t const a = noise16(in->seed, in->t, 2600), b = noise16(in->seed + 1u, in->t, 3300);
  out->tip = px_scale(px_mix(in->c1, in->c2, a), PCT(24) + mul16(a, PCT(34)));
  out->side = px_scale(px_mix(in->c1, in->c2, b), PCT(28) + mul16(b, PCT(38)));
  uint32_t const pop = spark(in->seed + 2u, in->t, 5500, 60, 50, 30, 600, &rnd);
  out->tip = px_mix(out->tip, px_rgb(0xFFA030), mul16(pop, PCT(60)));
}

static void d_heartbeat(scene_in_t const *in, frame_t *out) {
  uint32_t const at = in->t % 1100u;
  uint32_t const lub = bump16(at, 70, 30, 220);
  uint32_t const dub = at >= 330u ? mul16(bump16(at - 330u, 70, 30, 380), PCT(66)) : 0;
  uint32_t const v = PCT(12) + mul16(lub > dub ? lub : dub, PCT(88));
  out->tip = px_scale(in->c1, v);
  out->side = px_scale(in->c1, mul16(v, PCT(70)));
}

static void d_rainbow(scene_in_t const *in, frame_t *out) {
  uint32_t const h = phase16(in->t, 12000) + in->look->phase * 65u;
  out->tip = hue(h);
  out->side = hue(h + 5000u);
}

// ---------------------------------------------------------------- signals and moving effects
static void d_solid(scene_in_t const *in, frame_t *out) {
  out->tip = in->c1;
  out->side = in->look->color2 == COLOR_DEFAULT ? in->c1 : in->c2;
}

static void d_breathe(scene_in_t const *in, frame_t *out) {
  uint32_t const v = PCT(14) + mul16(wave16(phase16(in->t, 4500)), PCT(86));
  out->tip = out->side = px_scale(in->c1, v);
}

static void d_pulse(scene_in_t const *in, frame_t *out) {  // a message: one soft knock every two seconds
  uint32_t const k = bump16(in->elapsed % 2000u, 180, 120, 900);
  out->tip = px_scale(in->c1, PCT(12) + mul16(k, PCT(88)));
  out->side = px_scale(in->c1, PCT(10) + mul16(k, PCT(45)));
}

static uint32_t travel(scene_in_t const *in, uint32_t period, uint32_t lag) {  // 0..65535, moves with the phase
  return (phase16(in->t, period) + 131072u - in->look->phase * 65u - lag) & 0xFFFFu;
}

static void d_wave(scene_in_t const *in, frame_t *out) {
  out->tip = px_mix(in->c2, in->c1, wave16(travel(in, 5000, 0)));
  out->side = px_mix(in->c2, in->c1, wave16(travel(in, 5000, 5000)));
}

static uint32_t comet(uint32_t x) {  // a sharp head and a tail of a third of the way
  if (x < 2500u) return ease16(x * 26u);
  if (x < 24000u) {
    uint32_t const k = 65535u - ramp16(x - 2500u, 21500u);
    return mul16(k, k);
  }
  return 0;
}
static void d_chase(scene_in_t const *in, frame_t *out) {
  px_t const base = px_scale(in->c2, PCT(100));
  out->tip = px_mix(base, in->c1, comet(travel(in, 3600, 0)));
  out->side = px_mix(base, in->c1, mul16(comet(travel(in, 3600, 1200)), PCT(75)));
}

static void d_progress(scene_in_t const *in, frame_t *out) {  // n: percent
  uint32_t const n = in->look->n > 100u ? 100u : in->look->n;
  out->tip = px_mix(in->c1, in->c2, n * 65535u / 100u);
  out->side = px_scale(out->tip, PCT(14) + mul16(wave16(phase16(in->t, 3500)), PCT(40)));
}

static char const morse_tab[37][6] = {".-",    "-...",  "-.-.",  "-..",   ".",     "..-.",  "--.",   "....",  "..",    ".---",
                                      "-.-",   ".-..",  "--",    "-.",    "---",   ".--.",  "--.-",  ".-.",   "...",   "-",
                                      "..-",   "...-",  ".--",   "-..-",  "-.--",  "--..",  "-----", ".----", "..---", "...--",
                                      "....-", ".....", "-....", "--...", "---..", "----.", "?"};
static char const *morse_code(char c) {
  if (c >= 'a' && c <= 'z') return morse_tab[c - 'a'];
  if (c >= 'A' && c <= 'Z') return morse_tab[c - 'A'];
  if (c >= '0' && c <= '9') return morse_tab[26 + c - '0'];
  return "";
}
static void d_morse(scene_in_t const *in, frame_t *out) {  // 200 ms a dot: slow enough for the flash limit
  char const *const text = in->look->text[0] ? in->look->text : "ZE";
  uint32_t total = 7;
  for (char const *p = text; *p; p++) {
    char const *m = morse_code(*p);
    if (!*m) total += 4;
    else {
      for (; *m; m++) total += *m == '-' ? 4u : 2u;
      total += 2;
    }
  }
  uint32_t const now = in->elapsed / 200u % total;
  uint32_t at = 0;
  bool on = false;
  for (char const *p = text; *p && at <= now; p++) {
    char const *m = morse_code(*p);
    if (!*m) at += 4;
    else {
      for (; *m; m++) {
        uint32_t const len = *m == '-' ? 3u : 1u;
        if (now >= at && now < at + len) on = true;
        at += len + 1u;
      }
      at += 2;
    }
  }
  out->tip = on ? in->c1 : black;
  out->side = px_scale(in->c1, on ? PCT(40) : PCT(8));
}

bool pattern_ok(pattern_t const *p) {
  if (p->n > PATTERN_STEPS) return false;
  for (uint32_t i = 0; i < p->n; i++) {
    step_t const *const s = &p->step[i];
    if (s->fade > PATTERN_STEP_MAX || s->hold > PATTERN_STEP_MAX || s->fade + s->hold < PATTERN_STEP_MIN) return false;
  }
  return true;
}

static px_t px_bytes(uint8_t const c[3]) { return px_rgb((uint32_t) c[0] << 16 | (uint32_t) c[1] << 8 | c[2]); }

static void d_custom(scene_in_t const *in, frame_t *out) {
  pattern_t const *const p = in->pattern;
  if (!p || p->n == 0) {
    d_garland(in, out);
    return;
  }
  uint32_t total = 0, i = 0;
  for (uint32_t k = 0; k < p->n; k++) total += (uint32_t) p->step[k].fade + p->step[k].hold;  // up to 2.4 million
  uint32_t at = (in->t % total + total / 1000u * in->look->phase) % total;
  while (at >= (uint32_t) p->step[i].fade + p->step[i].hold) at -= (uint32_t) p->step[i].fade + p->step[i].hold, i++;
  step_t const *const to = &p->step[i];
  step_t const *const from = &p->step[(i ? i : p->n) - 1u];
  uint32_t const k = at < to->fade ? ease16(ramp16(at, to->fade)) : 65535u;
  out->tip = px_mix(px_bytes(from->tip), px_bytes(to->tip), k);
  out->side = px_mix(px_bytes(from->side), px_bytes(to->side), k);
}

// ---------------------------------------------------------------- states: different in pattern as well as in colour
static void d_idle(scene_in_t const *in, frame_t *out) {
  out->tip = px_scale(in->c1, PCT(16) + mul16(wave16(phase16(in->t, 9000)), PCT(12)));
  out->side = black;
}

static void d_working(scene_in_t const *in, frame_t *out) {  // slow breathing; n helpers: that many extra pulses on the side
  uint32_t const at = in->t % 5000u;
  uint32_t const v = PCT(16) + mul16(wave16(ramp16(at, 5000)), PCT(74));
  uint32_t const n = in->look->n > 5u ? 5u : in->look->n;
  out->tip = px_scale(in->c1, v);
  if (n == 0) {
    out->side = px_scale(in->c1, mul16(v, PCT(70)));
  } else {
    uint32_t const i = at / 600u;
    uint32_t const k = i <= n ? bump16(at % 600u, 150, 60, 330) : 0;
    out->side = px_scale(in->c2, PCT(10) + mul16(k, PCT(60)));
  }
}

static void d_waiting(scene_in_t const *in, frame_t *out) {  // double knock
  uint32_t const at = in->t % 2400u;
  uint32_t const a = bump16(at, 120, 80, 260);
  uint32_t const b = at >= 480u ? bump16(at - 480u, 120, 80, 420) : 0;
  uint32_t const v = PCT(14) + mul16(a > b ? a : b, PCT(86));
  out->tip = out->side = px_scale(in->c1, v);
}

static void d_done(scene_in_t const *in, frame_t *out) {  // one swell, then a steady dim light
  uint32_t const t = in->elapsed;
  uint32_t v = PCT(34);
  if (t < 700) v = ease16(ramp16(t, 700));
  else if (t < 2900) v = 65535u - mul16(ease16(ramp16(t - 700, 2200)), PCT(66));
  out->tip = px_scale(in->c1, v);
  out->side = px_scale(in->c1, mul16(v, PCT(70)));
}

static void d_error(scene_in_t const *in, frame_t *out) {  // two slow pulses and a hold
  uint32_t const at = in->t % 6000u;
  uint32_t v;
  if (at < 1000) v = bump16(at, 250, 250, 500);
  else if (at < 2000) v = bump16(at - 1000, 250, 250, 500);
  else v = bump16(at - 2000, 250, 3000, 750);
  out->tip = out->side = px_scale(in->c1, PCT(8) + mul16(v, PCT(92)));
}

static void d_busy(scene_in_t const *in, frame_t *out) {
  out->tip = in->c1;
  out->side = px_scale(in->c1, PCT(60));
}

scene_def_t const scene_table[] = {
    {"garland", WARM, 0, d_garland, KIND_FESTIVE},
    {"classic", WARM, 0, d_classic, KIND_FESTIVE},
    {"tree", 0x087018, 0, d_tree, KIND_FESTIVE},
    {"snow", 0xE0F0FF, 0x2050C0, d_snow, KIND_FESTIVE},
    {"candle", 0xFFA030, 0xE03000, d_candle, KIND_FESTIVE},
    {"champagne", 0xFFA028, 0xFFE0A0, d_champagne, KIND_FESTIVE},
    {"fireworks", 0, 0, d_fireworks, KIND_FESTIVE},
    {"aurora", 0x20E060, 0x7020E0, d_aurora, KIND_FESTIVE},
    {"custom", WARM, 0, d_custom, KIND_FESTIVE},  // SCENE_CUSTOM
    {"ocean", 0x0428A0, 0x10A0C0, d_ocean, KIND_CALM},
    {"sunrise", 0, 0, d_sunrise, KIND_CALM},
    {"rain", 0x305080, 0xB0D8FF, d_rain, KIND_CALM},
    {"embers", 0xA01000, 0xFF5008, d_embers, KIND_CALM},
    {"heartbeat", 0xFF1020, 0, d_heartbeat, KIND_CALM},
    {"rainbow", 0, 0, d_rainbow, KIND_CALM},
    {"solid", 0xFFC890, 0, d_solid, KIND_SIGNAL},
    {"breathe", 0x3060FF, 0, d_breathe, KIND_SIGNAL},
    {"pulse", 0x2AABEE, 0, d_pulse, KIND_SIGNAL},
    {"wave", WARM, 0x301000, d_wave, KIND_SIGNAL},
    {"chase", 0xFFD090, 0x200800, d_chase, KIND_SIGNAL},
    {"progress", 0x1838FF, 0x10D030, d_progress, KIND_SIGNAL},
    {"morse", 0xFFC890, 0, d_morse, KIND_SIGNAL},
    {"idle", 0xFF9A3C, 0, d_idle, KIND_STATE},
    {"working", 0x2050FF, 0x40A0FF, d_working, KIND_STATE},
    {"waiting", 0xFF8C00, 0, d_waiting, KIND_STATE},
    {"done", 0x10D030, 0, d_done, KIND_STATE},
    {"error", 0xFF1000, 0, d_error, KIND_STATE},
    {"busy", 0xFF1000, 0, d_busy, KIND_STATE},
    {"notice", 0x2AABEE, 0, d_pulse, KIND_STATE},
};
uint8_t const scene_count = sizeof scene_table / sizeof scene_table[0];

int scene_find(char const *name, bool state) {
  for (int i = 0; i < scene_count; i++) {
    if ((scene_table[i].kind == KIND_STATE) == state && !strcmp(scene_table[i].name, name)) return i;
  }
  return -1;
}

void look_init(look_t *look, int id) {
  memset(look, 0, sizeof *look);
  look->id = (uint8_t) id;
  look->color = look->color2 = COLOR_DEFAULT;
  look->speed = 100;
  look->level = 100;
}

void scene_draw(look_t const *look, pattern_t const *pattern, uint32_t birth_seed, uint64_t clock_ms, uint32_t elapsed_ms, frame_t *out) {
  scene_def_t const *const def = &scene_table[look->id < scene_count ? look->id : 0];
  scene_in_t in;
  in.t = (uint32_t) (clock_ms * look->speed / 100u);
  in.elapsed = (uint32_t) ((uint64_t) elapsed_ms * look->speed / 100u);
  in.seed = look->seed ? look->seed : birth_seed;
  in.c1 = px_rgb(look->color == COLOR_DEFAULT ? def->color : look->color);
  in.c2 = px_rgb(look->color2 == COLOR_DEFAULT ? def->color2 : look->color2);
  in.look = look;
  in.pattern = pattern;
  def->draw(&in, out);
  uint32_t const k = PCT(look->level > 100u ? 100u : look->level);
  out->tip = px_scale(out->tip, k);
  out->side = px_scale(out->side, k);
}
