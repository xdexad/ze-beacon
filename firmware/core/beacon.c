#include "beacon.h"

#include <string.h>

enum { FADE_MS = 300, SAVE_MS = 2000, SHOW_STEP_MS = 400, FRAME_TTL_MS = 1000, HOT_C = 70, COOL_C = 65, HEAT_MIN = 20 };
enum { E_COMMAND = 1, E_ARGUMENT, E_NAME, E_RANGE, E_LENGTH, E_STORAGE };
static char const NO_PATTERN[] = "this board has no pattern yet, see pattern add";

// ---------------------------------------------------------------- reply text
static void put(beacon_t *b, char const *s) {
  while (*s && b->reply_len < REPLY_MAX - 3) b->reply[b->reply_len++] = *s++;
}
static void put_int(beacon_t *b, int32_t v) {
  char d[12];
  int i = sizeof d;
  uint32_t u = v < 0 ? 0u - (uint32_t) v : (uint32_t) v;
  d[--i] = 0;
  do d[--i] = (char) ('0' + u % 10u);
  while (u /= 10u);
  if (v < 0) d[--i] = '-';
  put(b, d + i);
}
static void put_uint(beacon_t *b, uint32_t v) {
  if (v >= 1000000000u) {
    put_int(b, (int32_t) (v / 1000000000u));
    v %= 1000000000u;
    for (uint32_t k = 100000000u; k > 1u && v < k; k /= 10u) put(b, "0");
  }
  put_int(b, (int32_t) v);
}
static void put_hex(beacon_t *b, uint32_t v, int digits) {
  char d[9];
  d[digits] = 0;
  for (int i = digits; i--; v >>= 4) d[i] = "0123456789abcdef"[v & 15u];
  put(b, d);
}
static void kv(beacon_t *b, char const *key, int32_t v) {
  put(b, " ");
  put(b, key);
  put(b, "=");
  put_int(b, v);
}
static void kvs(beacon_t *b, char const *key, char const *v) {
  put(b, " ");
  put(b, key);
  put(b, "=");
  put(b, v);
}
static void flush(beacon_t *b) {
  b->reply[b->reply_len++] = '\r';
  b->reply[b->reply_len++] = '\n';
  b->hw.send(b->hw.ctx, b->reply, b->reply_len);
  b->reply_len = 0;
}
static bool fail(beacon_t *b, int code, char const *text) {
  b->reply_len = 0;
  put(b, "err ");
  put_int(b, code);
  put(b, " ");
  put(b, text);
  return false;
}
static void event(beacon_t *b, char const *text) {
  if (!b->events) return;
  put(b, text);
  flush(b);
}

// ---------------------------------------------------------------- what is shown
static void cross_fade(beacon_t *b, uint32_t ms) {
  b->snap = b->drawn;
  b->fade_since = b->now;
  b->fade_ms = ms;
}
static void show(beacon_t *b, source_t source, look_t const *look, uint32_t ttl_ms) {
  if (look) b->look = *look;
  b->source = source;
  b->look_since = b->now;
  b->expires = ttl_ms ? b->now + ttl_ms : 0;
  cross_fade(b, FADE_MS);
}
static void show_base(beacon_t *b) { show(b, SRC_BASE, NULL, 0); }
static look_t const *base_look(beacon_t const *b) { return b->host ? &b->set.idle : &b->set.scene; }
static look_t const *shown_look(beacon_t const *b) {
  return b->source == SRC_SCENE || b->source == SRC_STATE ? &b->look : base_look(b);
}

static void changed(beacon_t *b) {
  b->dirty = true;
  b->dirty_since = b->now;
}
static bool store(beacon_t *b) {
  b->dirty = false;
  return settings_save(&b->hw.store, &b->set);
}

static void draw(beacon_t *b) {
  frame_t f;
  memset(&f, 0, sizeof f);
  if (b->source == SRC_RGB || b->source == SRC_FRAME) {
    f = b->frame;
  } else if (b->source == SRC_SELFTEST) {
    uint32_t const step = (uint32_t) (b->now - b->look_since) / SHOW_STEP_MS;
    px_t *const led = step < 3 ? &f.tip : &f.side;
    uint16_t *const ch[3] = {&led->r, &led->g, &led->b};
    if (step < 6) *ch[step % 3u] = 65535;
  } else if (b->source != SRC_BASE || b->host_known) {  // dark until it is clear whether a computer is there
    scene_draw(shown_look(b), &b->pattern, b->hw.birth_seed, b->now + (uint64_t) b->clock_offset, (uint32_t) (b->now - b->look_since), &f);
  }
  uint32_t const age = (uint32_t) (b->now - b->fade_since);
  if (age < b->fade_ms) {
    uint32_t const k = ease16(ramp16(age, b->fade_ms));
    f.tip = px_mix(b->snap.tip, f.tip, k);
    f.side = px_mix(b->snap.side, f.side, k);
  }
  b->drawn = f;
}

static void output(beacon_t *b, uint32_t dt) {
  // on / off and brightness move smoothly
  uint32_t const want = b->on && !b->in.suspended ? 65535u : 0u;
  uint32_t const step = dt * 65535u / 400u;
  if (b->power_q16 < want) b->power_q16 = want - b->power_q16 > step ? b->power_q16 + step : want;
  else b->power_q16 = b->power_q16 - want > step ? b->power_q16 - step : want;
  if (b->in.suspended) b->power_q16 = 0;
  uint32_t const target = b->bright * 256u;
  if (b->bright_q8 < target) b->bright_q8 += (target - b->bright_q8 + 7u) / 8u;
  else b->bright_q8 -= (b->bright_q8 - target + 7u) / 8u;

  uint32_t const power = ease16(b->power_q16);
  uint16_t const v[6] = {b->drawn.tip.r,  b->drawn.tip.g,  b->drawn.tip.b,
                         b->drawn.side.r, b->drawn.side.g, b->drawn.side.b};
  light_t x;
  for (int i = 0; i < 6; i++) x.ch[i] = lin(mul16(v[i], power));
  b->limited = limiter_run(&b->lim_scene, (uint32_t) b->now, &x);
  uint32_t common = lin(b->bright_q8 * 65535u / 25600u) >> 4;  // 14 bit
  common = common * b->set.limit / 100u * b->heat / 100u;
  for (int i = 0; i < 6; i++) x.ch[i] = (x.ch[i] * (common * b->set.gain[i % 3] / 100u)) >> 14;
  b->limited |= limiter_run(&b->lim_out, (uint32_t) b->now, &x);  // brightness and on / off count as well
  b->out = x;
}

// ---------------------------------------------------------------- finger
static void next_scene(beacon_t *b) {
  look_t look;
  int id = shown_look(b)->id;
  int const n = scene_count;
  for (int i = 1; i <= n; i++) {
    int const k = (id + i) % n;
    if (scene_table[k].kind == KIND_FESTIVE && (k != SCENE_CUSTOM || b->pattern.n)) {
      id = k;
      break;
    }
  }
  look_init(&look, id);
  if (b->host) {
    show(b, SRC_SCENE, &look, 0);
  } else {
    b->set.scene = look;
    changed(b);
    show_base(b);
  }
}

static void finger(beacon_t *b, touch_event_t e) {
  static char const *const text[] = {"", "!touch down", "!touch up", "!touch tap", "!touch double", "!touch hold", "!touch release"};
  if (e == TOUCH_NONE) return;
  event(b, text[e]);
  if (e == TOUCH_RELEASE) {
    if (b->held && !b->host) {
      b->set.bright = b->bright;
      changed(b);
    }
    b->held = false;
  }
  if (b->events || b->source == SRC_SELFTEST) return;  // a program listens and decides
  if (e == TOUCH_TAP) {
    if (b->on) next_scene(b);
    else b->on = true;
  } else if (e == TOUCH_DOUBLE) {
    b->on = !b->on;
  } else if (e == TOUCH_HOLD && b->on) {
    b->held = true;
    if (b->bright >= 100) b->ramp_up = false;
    else if (b->bright <= 10) b->ramp_up = true;
    else b->ramp_up = !b->ramp_up;
  }
}

static void ramp(beacon_t *b, uint32_t dt) {  // 5 to 100 % in about 3.5 s
  static uint32_t const each = 35;
  if (!b->held || b->now / each == (b->now - dt) / each) return;
  if (b->ramp_up && b->bright < 100) b->bright++;
  if (!b->ramp_up && b->bright > 5) b->bright--;
}

// ---------------------------------------------------------------- time
void beacon_init(beacon_t *b, beacon_hw_t const *hw) {
  memset(b, 0, sizeof *b);
  b->hw = *hw;
  (void) settings_load(&hw->store, &b->set);
  (void) pattern_load(&hw->store, &b->pattern);
  touch_init(&b->touch);
  limiter_init(&b->lim_scene);
  limiter_init(&b->lim_out);
  b->bright = b->set.bright;
  b->bright_q8 = b->bright * 256u;
  b->on = true;
  b->heat = 100;
  show_base(b);
  if (b->set.shown_build != hw->build) show(b, SRC_SELFTEST, NULL, 0);
}

static void watch_host(beacon_t *b) {
  bool const mounted = b->in.mounted;
  if (mounted) b->host_seen = b->now;
  bool host = b->host;
  bool known = b->host_known;
  if (mounted) {
    host = known = true;
  } else if (b->now - b->host_seen >= NO_HOST_MS) {
    host = false;
    known = true;
  }
  if (host == b->host && known == b->host_known) return;
  bool const lost = b->host && !host;
  b->host = host;
  b->host_known = known;
  if (lost) {  // the computer is gone: back to the lamp it was
    b->on = true;
    b->events = false;
    b->bright = b->set.bright;
  }
  if (b->source == SRC_BASE || (lost && b->source != SRC_SELFTEST)) show_base(b);
}

static void watch_heat(beacon_t *b) {  // one percent a second, too slow to be noticed
  if (b->now < b->next_heat) return;
  b->next_heat = b->now + 1000u;
  if (b->in.temp_c > HOT_C) {
    if (b->heat > HEAT_MIN) b->heat--;
    if (!b->hot) event(b, "!temp high");
    b->hot = true;
  } else if (b->in.temp_c < COOL_C) {
    if (b->heat < 100) b->heat++;
    if (b->hot) event(b, "!temp ok");
    b->hot = false;
  }
}

void beacon_tick(beacon_t *b, uint32_t dt, beacon_in_t const *in) {
  b->now += dt;
  b->in = *in;
  if (!in->port_open) b->events = false;  // the program that listened is gone
  watch_host(b);
  watch_heat(b);
  if (b->set.touch) finger(b, touch_sample(&b->touch, (uint32_t) b->now, in->touch_raw, b->set.touch_step));
  ramp(b, dt);
  if (b->expires && b->now >= b->expires) show_base(b);
  if (b->source == SRC_SELFTEST && b->now - b->look_since >= 6u * SHOW_STEP_MS) {
    if (b->set.shown_build != b->hw.build) {
      b->set.shown_build = b->hw.build;
      changed(b);
    }
    show_base(b);
  }
  if (b->dirty && b->now - b->dirty_since >= SAVE_MS) (void) store(b);
  draw(b);
  output(b, dt);
}

// ---------------------------------------------------------------- commands
static bool number(char const *s, uint32_t max, uint32_t *out) {
  uint32_t v = 0;
  if (!*s) return false;
  for (; *s; s++) {
    if (*s < '0' || *s > '9') return false;
    uint32_t const d = (uint32_t) (*s - '0');
    if (v > (max - d) / 10u) return false;
    v = v * 10u + d;
  }
  *out = v;
  return true;
}
static bool color(char const *s, uint32_t *out) {
  uint32_t v = 0;
  if (*s == '#') s++;
  if (strlen(s) != 6) return false;
  for (; *s; s++) {
    char const c = *s;
    uint32_t d;
    if (c >= '0' && c <= '9') d = (uint32_t) (c - '0');
    else if (c >= 'a' && c <= 'f') d = (uint32_t) (c - 'a') + 10u;
    else if (c >= 'A' && c <= 'F') d = (uint32_t) (c - 'A') + 10u;
    else return false;
    v = v << 4 | d;
  }
  *out = v;
  return true;
}
static char const *after(char const *s, char const *prefix) {
  size_t const n = strlen(prefix);
  return strncmp(s, prefix, n) ? NULL : s + n;
}
static bool word_ok(char const *s, size_t max) {
  if (!*s || strlen(s) > max) return false;
  for (; *s; s++) {
    if (!((*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') || *s == '-' || *s == '_' || *s == '.')) return false;
  }
  return true;
}

// Parameters of a look. Nothing is used until all of them are right. ttl may be NULL where it makes no sense.
static bool look_params(beacon_t *b, int argc, char **argv, look_t *look, uint32_t *ttl_s) {
  for (int i = 0; i < argc; i++) {
    char const *v;
    uint32_t n = 0;
    bool ok;
    if ((v = after(argv[i], "color="))) ok = color(v, &look->color);
    else if ((v = after(argv[i], "color2="))) ok = color(v, &look->color2);
    else if ((v = after(argv[i], "seed="))) ok = number(v, 0xFFFFFFFFu, &look->seed);
    else if ((v = after(argv[i], "speed="))) ok = number(v, 400, &n) && n >= 10, look->speed = (uint16_t) n;
    else if ((v = after(argv[i], "level="))) ok = number(v, 100, &n), look->level = (uint8_t) n;
    else if ((v = after(argv[i], "phase="))) ok = number(v, 999, &n), look->phase = (uint16_t) n;
    else if ((v = after(argv[i], "n="))) ok = number(v, 1000, &n), look->n = (uint16_t) n;
    else if (ttl_s && (v = after(argv[i], "ttl="))) ok = number(v, 86400, ttl_s) && *ttl_s;
    else if ((v = after(argv[i], "text="))) {
      ok = word_ok(v, TEXT_MAX);
      if (ok) strcpy(look->text, v);
    } else return fail(b, E_ARGUMENT, "unknown parameter");
    if (!ok) return fail(b, E_RANGE, "bad value");
  }
  return true;
}

static void put_look(beacon_t *b, look_t const *l) {
  char const *const sep = ",";
  put(b, scene_table[l->id].name);
  if (l->color != COLOR_DEFAULT) put(b, sep), put(b, "color="), put_hex(b, l->color, 6);
  if (l->color2 != COLOR_DEFAULT) put(b, sep), put(b, "color2="), put_hex(b, l->color2, 6);
  if (l->speed != 100) put(b, sep), put(b, "speed="), put_uint(b, l->speed);
  if (l->level != 100) put(b, sep), put(b, "level="), put_uint(b, l->level);
  if (l->seed) put(b, sep), put(b, "seed="), put_uint(b, l->seed);
  if (l->phase) put(b, sep), put(b, "phase="), put_uint(b, l->phase);
  if (l->n) put(b, sep), put(b, "n="), put_uint(b, l->n);
  if (l->text[0]) put(b, sep), put(b, "text="), put(b, l->text);
}

static bool c_id(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  put(b, "ok product=ze-beacon");
  kv(b, "proto", PROTOCOL_VERSION);
  kvs(b, "fw", FW_VERSION);
  kvs(b, "hw", b->hw.hardware);
  kvs(b, "serial", b->hw.serial);
  kvs(b, "name", b->set.name);
  kvs(b, "build", "");
  put_hex(b, b->hw.build, 8);
  return true;
}

static bool c_status(beacon_t *b, int argc, char **argv) {
  static char const *const src[] = {"base", "scene", "state", "rgb", "frame", "selftest"};
  (void) argc, (void) argv;
  put(b, "ok");
  kv(b, "vdda_mv", b->in.vdda_mv);
  kv(b, "vbus_mv", b->in.vbus_mv);
  kv(b, "temp_c", b->in.temp_c);
  kv(b, "touch", b->in.touch_raw);
  kv(b, "touch_base", (int32_t) (b->touch.base_q8 >> 8));
  kv(b, "touched", b->touch.pressed);
  kvs(b, "show", src[b->source]);
  kvs(b, "scene", "");
  put_look(b, shown_look(b));
  kv(b, "bright", b->bright);
  kv(b, "limit", b->set.limit);
  kv(b, "on", b->on);
  kv(b, "heat", b->heat);
  kv(b, "limited", b->limited);
  kv(b, "events", b->events);
  kvs(b, "tip", "");
  put_hex(b, (uint32_t) (b->drawn.tip.r >> 8) << 16 | (b->drawn.tip.g & 0xFF00u) | b->drawn.tip.b >> 8, 6);
  kvs(b, "side", "");
  put_hex(b, (uint32_t) (b->drawn.side.r >> 8) << 16 | (b->drawn.side.g & 0xFF00u) | b->drawn.side.b >> 8, 6);
  kvs(b, "uptime_ms", "");
  put_uint(b, (uint32_t) b->now);
  kvs(b, "reset", b->hw.reset);
  return true;
}

static bool ttl_arg(beacon_t *b, char const *arg, uint32_t *ttl_s) {
  char const *const v = after(arg, "ttl=");
  if (!v) return fail(b, E_ARGUMENT, "unknown parameter");
  if (!number(v, 86400, ttl_s) || !*ttl_s) return fail(b, E_RANGE, "bad value");
  return true;
}

static bool c_rgb(beacon_t *b, int argc, char **argv) {
  uint32_t c, ms = 0, ttl = 0;
  if (argc < 3) return fail(b, E_ARGUMENT, "rgb tip|side|all RRGGBB [ms] [ttl=s]");
  bool const all = !strcmp(argv[1], "all");
  bool const tip = all || !strcmp(argv[1], "tip"), side = all || !strcmp(argv[1], "side");
  if (!tip && !side) return fail(b, E_NAME, "tip, side or all");
  if (!color(argv[2], &c)) return fail(b, E_RANGE, "color is RRGGBB");
  int i = 3;
  if (i < argc && !after(argv[i], "ttl=") && !number(argv[i++], 600000, &ms)) return fail(b, E_RANGE, "bad fade time");
  if (i < argc && !ttl_arg(b, argv[i++], &ttl)) return false;
  if (i < argc) return fail(b, E_ARGUMENT, "too many arguments");
  if (b->source != SRC_RGB) memset(&b->frame, 0, sizeof b->frame);
  if (tip) b->frame.tip = px_rgb(c);
  if (side) b->frame.side = px_rgb(c);
  show(b, SRC_RGB, NULL, ttl * 1000u);
  b->fade_ms = ms;
  b->on = true;
  put(b, "ok");
  return true;
}

static bool c_frame(beacon_t *b, int argc, char **argv) {
  uint32_t t, s;
  if (argc != 3 || !color(argv[1], &t) || !color(argv[2], &s)) return fail(b, E_ARGUMENT, "frame RRGGBB RRGGBB");
  if (b->source != SRC_FRAME) show(b, SRC_FRAME, NULL, 0);
  b->frame.tip = px_rgb(t);
  b->frame.side = px_rgb(s);
  b->expires = b->now + FRAME_TTL_MS;
  put(b, "ok");
  return true;
}

static bool start_look(beacon_t *b, int argc, char **argv, bool state) {
  look_t look;
  uint32_t ttl = state ? STATE_TTL_S : 0;
  if (argc < 2) return fail(b, E_ARGUMENT, "name missing");
  int const id = scene_find(argv[1], state);
  if (id < 0) return fail(b, E_NAME, state ? "unknown state" : "unknown scene");
  if (id == SCENE_CUSTOM && !b->pattern.n) return fail(b, E_NAME, NO_PATTERN);
  look_init(&look, id);
  if (!look_params(b, argc - 2, argv + 2, &look, &ttl)) return false;
  bool const refresh = b->source == (state ? SRC_STATE : SRC_SCENE) && !memcmp(&look, &b->look, sizeof look);
  if (refresh) b->expires = ttl ? b->now + ttl * 1000u : 0;  // the same again: only the time starts anew
  else show(b, state ? SRC_STATE : SRC_SCENE, &look, ttl * 1000u);
  b->on = true;
  put(b, "ok");
  return true;
}
static bool c_scene(beacon_t *b, int argc, char **argv) { return start_look(b, argc, argv, false); }
static bool c_state(beacon_t *b, int argc, char **argv) { return start_look(b, argc, argv, true); }

static bool c_scenes(beacon_t *b, int argc, char **argv) {
  bool const festive = argc > 1 && !strcmp(argv[1], "festive");
  put(b, "ok");
  for (int i = 0; i < scene_count; i++) {
    if (scene_table[i].kind == KIND_STATE || (festive && scene_table[i].kind != KIND_FESTIVE)) continue;
    put(b, " ");
    put(b, scene_table[i].name);
  }
  return true;
}
static bool c_states(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  put(b, "ok");
  for (int i = 0; i < scene_count; i++) {
    if (scene_table[i].kind != KIND_STATE) continue;
    put(b, " ");
    put(b, scene_table[i].name);
  }
  return true;
}

static bool c_bright(beacon_t *b, int argc, char **argv) {
  uint32_t n;
  if (argc != 2 || !number(argv[1], 100, &n)) return fail(b, E_RANGE, "bright 0..100");
  b->bright = (uint8_t) n;
  put(b, "ok");
  return true;
}
static bool c_off(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  b->on = false;
  put(b, "ok");
  return true;
}
static bool c_on(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  b->on = true;
  put(b, "ok");
  return true;
}
static bool c_clear(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  if (b->source != SRC_BASE) show_base(b);
  put(b, "ok");
  return true;
}

// ---------------------------------------------------------------- the pattern of the user
static bool pattern_store(beacon_t *b) {
  if (b->pattern_new && !pattern_save(&b->hw.store, &b->pattern)) return false;
  b->pattern_new = false;
  return true;
}
static void pattern_drop(beacon_t *b) {
  if (b->pattern.n) b->pattern_new = true;
  memset(&b->pattern, 0, sizeof b->pattern);
}
static void split_rgb(uint32_t c, uint8_t out[3]) {
  out[0] = (uint8_t) (c >> 16);
  out[1] = (uint8_t) (c >> 8);
  out[2] = (uint8_t) c;
}
static void put_rgb(beacon_t *b, uint8_t const c[3]) {
  put(b, " ");
  put_hex(b, (uint32_t) c[0] << 16 | (uint32_t) c[1] << 8 | c[2], 6);
}

static bool c_pattern(beacon_t *b, int argc, char **argv) {
  static char const usage[] = "pattern new | add RRGGBB RRGGBB fade hold | run | get [i] | clear";
  char const *const what = argc > 1 ? argv[1] : "get";
  uint32_t i;
  if (!strcmp(what, "add")) {
    uint32_t tip, side, fade, hold;
    if (argc != 6) return fail(b, E_ARGUMENT, usage);
    if (!color(argv[2], &tip) || !color(argv[3], &side)) return fail(b, E_RANGE, "color is RRGGBB");
    if (!number(argv[4], PATTERN_STEP_MAX, &fade) || !number(argv[5], PATTERN_STEP_MAX, &hold) || fade + hold < PATTERN_STEP_MIN)
      return fail(b, E_RANGE, "fade and hold 0..60000 ms, together 50 or more");
    if (b->draft.n >= PATTERN_STEPS) return fail(b, E_RANGE, "20 steps at most");
    step_t *const s = &b->draft.step[b->draft.n++];
    split_rgb(tip, s->tip);
    split_rgb(side, s->side);
    s->fade = (uint16_t) fade;
    s->hold = (uint16_t) hold;
  } else if (!strcmp(what, "get") && argc == 3) {
    if (!number(argv[2], PATTERN_STEPS, &i) || i < 1 || i > b->pattern.n) return fail(b, E_RANGE, "no such step");
    step_t const *const s = &b->pattern.step[i - 1u];
    put(b, "ok");
    put_rgb(b, s->tip);
    put_rgb(b, s->side);
    put(b, " "), put_uint(b, s->fade);
    put(b, " "), put_uint(b, s->hold);
    return true;
  } else if (argc > 2) {
    return fail(b, E_ARGUMENT, usage);
  } else if (!strcmp(what, "new")) {
    memset(&b->draft, 0, sizeof b->draft);
  } else if (!strcmp(what, "run")) {
    look_t look;
    if (!b->draft.n) return fail(b, E_ARGUMENT, "no steps, use pattern add");
    if (memcmp(&b->pattern, &b->draft, sizeof b->draft)) b->pattern = b->draft, b->pattern_new = true;
    look_init(&look, SCENE_CUSTOM);
    show(b, SRC_SCENE, &look, 0);
    b->on = true;
  } else if (!strcmp(what, "clear")) {
    pattern_drop(b);
    cross_fade(b, FADE_MS);
    if (!pattern_store(b)) return fail(b, E_STORAGE, "flash write failed");
  } else if (strcmp(what, "get")) {
    return fail(b, E_ARGUMENT, usage);
  }
  put(b, "ok");
  bool const draft = !strcmp(what, "new") || !strcmp(what, "add");
  kv(b, "n", draft ? b->draft.n : b->pattern.n);
  kv(b, "max", PATTERN_STEPS);
  if (!draft) kv(b, "saved", !b->pattern_new);
  return true;
}

static char const *const keys[] = {"name", "scene", "idle", "bright", "limit", "gain", "touch", "touch_step"};
enum { K_NAME, K_SCENE, K_IDLE, K_BRIGHT, K_LIMIT, K_GAIN, K_TOUCH, K_STEP, K_COUNT };

static void put_key(beacon_t *b, int k) {
  settings_t const *const s = &b->set;
  put(b, " ");
  put(b, keys[k]);
  put(b, "=");
  switch (k) {
    case K_NAME: put(b, s->name); break;
    case K_SCENE: put_look(b, &s->scene); break;
    case K_IDLE: put_look(b, &s->idle); break;
    case K_BRIGHT: put_uint(b, s->bright); break;
    case K_LIMIT: put_uint(b, s->limit); break;
    case K_GAIN:
      for (int i = 0; i < 3; i++) {
        if (i) put(b, ",");
        put_uint(b, s->gain[i]);
      }
      break;
    case K_TOUCH: put_uint(b, s->touch); break;
    default: put_uint(b, s->touch_step); break;
  }
}
static int find_key(char const *s) {
  for (int k = 0; k < K_COUNT; k++) {
    if (!strcmp(keys[k], s)) return k;
  }
  return -1;
}

static bool c_get(beacon_t *b, int argc, char **argv) {
  int const k = argc == 2 ? find_key(argv[1]) : -1;
  if (argc > 2 || (argc == 2 && k < 0 && strcmp(argv[1], "all"))) return fail(b, E_NAME, "unknown key");
  put(b, "ok");
  for (int i = 0; i < K_COUNT; i++) {
    if (k < 0 || k == i) put_key(b, i);
  }
  return true;
}

static int split(char *s, char const *sep, char **argv, int max) {
  int n = 0;
  while (*s) {
    s += strspn(s, sep);
    if (!*s) break;
    if (n == max) return -1;
    argv[n++] = s;
    s += strcspn(s, sep);
    if (*s) *s++ = 0;
  }
  return n;
}

static bool c_set(beacon_t *b, int argc, char **argv) {
  uint32_t n;
  if (argc < 3) return fail(b, E_ARGUMENT, "set key value");
  int const k = find_key(argv[1]);
  char *const v = argv[2];
  if (k < 0) return fail(b, E_NAME, "unknown key");
  if (argc != 3) return fail(b, E_ARGUMENT, "one value, parts separated by commas");
  if (k == K_NAME) {
    if (!word_ok(v, NAME_MAX_LEN)) return fail(b, E_RANGE, "name: 1 to 24 of A-Z a-z 0-9 - _ .");
    memset(b->set.name, 0, sizeof b->set.name);
    strcpy(b->set.name, v);
  } else if (k == K_SCENE || k == K_IDLE) {
    char *part[12];
    look_t look;
    int const parts = split(v, ",", part, 12);
    int id = parts > 0 ? scene_find(part[0], false) : -1;
    if (id < 0 && parts > 0) id = scene_find(part[0], true);
    if (id < 0) return fail(b, E_NAME, "unknown scene");
    if (id == SCENE_CUSTOM && !b->pattern.n) return fail(b, E_NAME, NO_PATTERN);
    look_init(&look, id);
    if (!look_params(b, parts - 1, part + 1, &look, NULL)) return false;
    *(k == K_SCENE ? &b->set.scene : &b->set.idle) = look;
    if (b->source == SRC_BASE) show_base(b);
  } else if (k == K_GAIN) {
    char *part[3];
    uint32_t g[3];
    if (split(v, ",", part, 3) != 3) return fail(b, E_ARGUMENT, "gain red,green,blue");
    for (int i = 0; i < 3; i++) {
      if (!number(part[i], 100, &g[i])) return fail(b, E_RANGE, "gain 0..100");
    }
    for (int i = 0; i < 3; i++) b->set.gain[i] = (uint8_t) g[i];
  } else {
    static uint16_t const top[] = {100, 100, 0, 1, 2000}, low[] = {0, 1, 0, 0, 5};
    if (!number(v, top[k - K_BRIGHT], &n) || n < low[k - K_BRIGHT]) return fail(b, E_RANGE, "out of range");
    if (k == K_BRIGHT) b->set.bright = b->bright = (uint8_t) n;
    else if (k == K_LIMIT) b->set.limit = (uint8_t) n;
    else if (k == K_TOUCH) b->set.touch = (uint8_t) n;
    else b->set.touch_step = (uint16_t) n;
  }
  changed(b);
  put(b, "ok");
  return true;
}

static bool c_save(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  if (b->source == SRC_SCENE) {  // a state is never saved: a lamp must not say "working" for ever
    b->set.scene = b->look;
  } else if (b->source == SRC_RGB) {  // a plain colour becomes the scene "solid"
    look_init(&b->set.scene, scene_find("solid", false));
    b->set.scene.color = (uint32_t) (b->frame.tip.r >> 8) << 16 | (b->frame.tip.g & 0xFF00u) | b->frame.tip.b >> 8;
    b->set.scene.color2 = (uint32_t) (b->frame.side.r >> 8) << 16 | (b->frame.side.g & 0xFF00u) | b->frame.side.b >> 8;
  }
  b->set.bright = b->bright;
  // the pattern first: a power cut between the two must not leave a name without its picture
  if (b->set.scene.id == SCENE_CUSTOM && !pattern_store(b)) return fail(b, E_STORAGE, "flash write failed");
  if (!store(b)) return fail(b, E_STORAGE, "flash write failed");
  put(b, "ok");
  put_key(b, K_SCENE);
  return true;
}
static bool c_factory(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  uint32_t const shown = b->set.shown_build;
  settings_default(&b->set);
  b->set.shown_build = shown;
  b->bright = b->set.bright;
  pattern_drop(b);
  show_base(b);
  if (!pattern_store(b) || !store(b)) return fail(b, E_STORAGE, "flash write failed");
  put(b, "ok");
  return true;
}

static bool c_ping(beacon_t *b, int argc, char **argv) {
  if (argc > 2 || (argc == 2 && !word_ok(argv[1], 32))) return fail(b, E_ARGUMENT, "ping [token]");
  put(b, "ok pong ");
  put(b, argc == 2 ? argv[1] : "-");
  kvs(b, "t", "");
  put_uint(b, (uint32_t) (b->now + (uint64_t) b->clock_offset));
  return true;
}
static bool c_time(beacon_t *b, int argc, char **argv) {
  uint32_t t;
  if (argc != 2 || !number(argv[1], 0xFFFFFFFFu, &t)) return fail(b, E_RANGE, "time 0..4294967295");
  b->clock_offset = (int64_t) t - (int64_t) b->now;
  put(b, "ok");
  return true;
}
static bool c_events(beacon_t *b, int argc, char **argv) {
  if (argc != 2 || (strcmp(argv[1], "on") && strcmp(argv[1], "off"))) return fail(b, E_ARGUMENT, "events on|off");
  b->events = argv[1][1] == 'n';
  put(b, "ok");
  return true;
}
static bool c_selftest(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  b->on = true;
  show(b, SRC_SELFTEST, NULL, 0);
  put(b, "ok");
  return true;
}
static bool c_dfu(beacon_t *b, int argc, char **argv) {
  (void) argv;
  if (argc != 1) return fail(b, E_ARGUMENT, "dfu takes nothing");
  b->ask = ASK_DFU;
  put(b, "ok boot loader");
  return true;
}
static bool c_reboot(beacon_t *b, int argc, char **argv) {
  (void) argv;
  if (argc != 1) return fail(b, E_ARGUMENT, "reboot takes nothing");
  b->ask = ASK_REBOOT;
  put(b, "ok");
  return true;
}

static bool c_help(beacon_t *b, int argc, char **argv);

static struct {
  char const *name;
  bool (*run)(beacon_t *b, int argc, char **argv);
} const commands[] = {
    {"id", c_id},         {"status", c_status}, {"rgb", c_rgb},         {"frame", c_frame},   {"scene", c_scene},
    {"state", c_state},   {"scenes", c_scenes}, {"states", c_states},   {"bright", c_bright}, {"off", c_off},
    {"on", c_on},         {"clear", c_clear},   {"set", c_set},         {"get", c_get},       {"save", c_save},
    {"factory", c_factory}, {"ping", c_ping},   {"time", c_time},       {"events", c_events}, {"selftest", c_selftest},
    {"dfu", c_dfu},       {"reboot", c_reboot}, {"pattern", c_pattern}, {"help", c_help},
};

static bool c_help(beacon_t *b, int argc, char **argv) {
  (void) argc, (void) argv;
  put(b, "ok");
  for (size_t i = 0; i < sizeof commands / sizeof commands[0]; i++) put(b, " "), put(b, commands[i].name);
  return true;
}

static void run_line(beacon_t *b) {
  char *argv[16];
  int const argc = split(b->line, " \t", argv, 16);
  if (argc == 0) return;
  // A terminal in its default mode echoes our own replies back. Answering them would never end.
  if (argc > 0 && (!strcmp(argv[0], "ok") || !strcmp(argv[0], "err") || argv[0][0] == '!')) return;
  b->reply_len = 0;
  if (argc < 0) {
    (void) fail(b, E_ARGUMENT, "too many arguments");
  } else {
    size_t i = 0;
    while (i < sizeof commands / sizeof commands[0] && strcmp(commands[i].name, argv[0])) i++;
    if (i == sizeof commands / sizeof commands[0]) (void) fail(b, E_COMMAND, "unknown command, try help");
    else (void) commands[i].run(b, argc, argv);
  }
  flush(b);
}

void beacon_port_opened(beacon_t *b) {  // half a line of the last program is nobody's command
  b->line_len = 0;
  b->line_bad = false;
}

void beacon_input(beacon_t *b, char c) {
  if (c == '\r' || c == '\n') {
    if (b->line_bad) {
      b->reply_len = 0;
      (void) fail(b, E_LENGTH, "line too long or not text");
      flush(b);
    } else if (b->line_len) {
      b->line[b->line_len] = 0;
      run_line(b);
    }
    b->line_len = 0;
    b->line_bad = false;
  } else if (b->line_len >= LINE_MAX_LEN || (c < ' ' && c != '\t') || c > '~') {
    b->line_bad = true;
  } else {
    b->line[b->line_len++] = c;
  }
}
