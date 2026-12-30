// The core of the firmware as a shared library: virtual Beacons for the simulator and the tests.
#include <stdlib.h>
#include <string.h>

#include "beacon.h"
#include "boot.h"

typedef struct {
  beacon_t b;
  beacon_in_t in;
  uint8_t mem[STORE_SIZE];
  int32_t cut;  // flash operations (one erase or 8 bytes) until the power is cut; negative: never
  char out[8192];
  uint32_t out_len;
  char serial[25];
} sim_t;

static bool spend(sim_t *s) {
  if (s->cut < 0) return true;
  if (s->cut == 0) return false;
  s->cut--;
  return true;
}
static bool mem_erase(void *ctx, uint32_t page) {
  sim_t *s = ctx;
  if (!spend(s)) {
    if (s->cut == 0) memset(s->mem + page * STORE_PAGE, 0xFF, STORE_PAGE / 2), s->cut = 0;  // half erased
    return false;
  }
  memset(s->mem + page * STORE_PAGE, 0xFF, STORE_PAGE);
  return true;
}
static bool mem_program(void *ctx, uint32_t offset, void const *data, uint32_t len) {
  sim_t *s = ctx;
  uint8_t const *src = data;
  for (uint32_t i = 0; i < len; i += 8) {
    if (!spend(s)) {
      memcpy(s->mem + offset + i, src + i, 3);  // torn in the middle
      return false;
    }
    for (int k = 0; k < 8; k++) {
      if (s->mem[offset + i + k] != 0xFF) return false;  // real flash refuses a second write
    }
    memcpy(s->mem + offset + i, src + i, 8);
  }
  return true;
}
static void collect(void *ctx, char const *text, uint32_t len) {
  sim_t *s = ctx;
  if (s->out_len + len > sizeof s->out) return;
  memcpy(s->out + s->out_len, text, len);
  s->out_len += len;
}

static void start(sim_t *s) {
  beacon_hw_t hw;
  memset(&hw, 0, sizeof hw);
  strcpy(hw.serial, s->serial);
  hw.birth_seed = crc32_ze(s->serial, (uint32_t) strlen(s->serial)) | 1u;
  hw.build = 0x51300000u;
  hw.reset = "power";
  hw.hardware = "sim";
  hw.store = (store_t){s->mem, mem_erase, mem_program, s};
  hw.send = collect;
  hw.ctx = s;
  s->out_len = 0;
  beacon_init(&s->b, &hw);
}

sim_t *sim_new(char const *serial) {
  sim_t *s = calloc(1, sizeof *s);
  if (!s) return NULL;
  strncpy(s->serial, serial, sizeof s->serial - 1);
  memset(s->mem, 0xFF, sizeof s->mem);
  s->cut = -1;
  s->in = (beacon_in_t){.vdda_mv = 3310, .vbus_mv = 5000, .touch_raw = 790, .temp_c = 27};
  start(s);
  return s;
}
void sim_free(sim_t *s) { free(s); }
void sim_reboot(sim_t *s) {
  s->cut = -1;
  start(s);
}
void sim_power_cut(sim_t *s, int32_t operations) { s->cut = operations; }
void sim_host(sim_t *s, int mounted, int suspended, int port_open) {
  if (port_open && !s->in.port_open) beacon_port_opened(&s->b);
  s->in.mounted = mounted;
  s->in.suspended = suspended;
  s->in.port_open = port_open;
}
void sim_sense(sim_t *s, int touch_raw, int temp_c) {
  s->in.touch_raw = (uint16_t) touch_raw;
  s->in.temp_c = (int16_t) temp_c;
}
void sim_run(sim_t *s, uint32_t ms) {
  for (; ms >= TICK_MS; ms -= TICK_MS) beacon_tick(&s->b, TICK_MS, &s->in);
}
void sim_input(sim_t *s, char const *data, uint32_t len) {
  while (len--) beacon_input(&s->b, *data++);
}
uint32_t sim_output(sim_t *s, char *to, uint32_t max) {
  uint32_t const n = s->out_len < max ? s->out_len : max;
  memcpy(to, s->out, n);
  memmove(s->out, s->out + n, s->out_len - n);
  s->out_len -= n;
  return n;
}
void sim_light(sim_t const *s, uint32_t out[6]) { memcpy(out, s->b.out.ch, sizeof s->b.out.ch); }
void sim_picture(sim_t const *s, uint16_t out[6]) { memcpy(out, &s->b.drawn, sizeof s->b.drawn); }
int sim_ask(sim_t *s) {  // 1: went to the boot loader, 2: rebooted
  int const a = s->b.ask;
  s->b.ask = ASK_NOTHING;
  return a;
}
uint8_t *sim_flash(sim_t *s) { return s->mem; }

// one more hour, or a week: moves the clocks without drawing
void sim_skip(sim_t *s, uint32_t ms) {
  s->b.now += ms;
  s->b.host_seen += ms;
}

static boot_keep_t keep;
int sim_boot(int power_on) { return boot_wants_rom(&keep, power_on != 0); }
void sim_boot_survived(void) { boot_survived(&keep); }
void sim_boot_garbage(uint32_t a, uint32_t b, uint32_t c) { keep = (boot_keep_t){a, b, c, 0}; }
