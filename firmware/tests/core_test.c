// Runs the core under the address and undefined-behaviour sanitizers: every scene, random parameters, random input.
#include <stdio.h>

#include "../host/sim.c"

static uint32_t seed = 1;
static uint32_t rnd(uint32_t n) { return (seed = hash32(seed, 11)) % n; }

int main(void) {
  sim_t *s = sim_new("0123456789ABCDEF01234567");
  if (!s) return 1;
  sim_host(s, 1, 0, 1);
  pattern_t pattern = {.n = 0};
  for (int id = 0; id < scene_count; id++) {
    for (int k = 0; k < 40; k++) {
      look_t look;
      frame_t f;
      look_init(&look, id);
      look.speed = (uint16_t) (10u + rnd(391));
      look.level = (uint8_t) rnd(101);
      look.phase = (uint16_t) rnd(1000);
      look.n = (uint16_t) rnd(1001);
      look.seed = rnd(3) ? rnd(0xFFFFFFFFu) : 0;
      pattern.n = (uint16_t) rnd(PATTERN_STEPS + 1);
      for (uint32_t i = 0; i < pattern.n; i++) {
        pattern.step[i] = (step_t){.tip = {(uint8_t) rnd(256), 0, 255}, .fade = (uint16_t) rnd(60001), .hold = (uint16_t) (rnd(2) ? 50 : 60000)};
      }
      strcpy(look.text, rnd(2) ? "SOS-Z9.a" : "");
      uint64_t const base = (uint64_t) rnd(0xFFFFFFFFu) * (rnd(2) ? 1u : 3u);
      for (uint32_t t = 0; t < 20000; t += 10) scene_draw(&look, &pattern, 77, base + t, rnd(2) ? t : (uint32_t) base, &f);
    }
  }
  for (int i = 0; i < 200000; i++) {
    char const c = (char) rnd(256);
    sim_input(s, &c, 1);
    if (rnd(30) == 0) sim_input(s, "\n", 1);
    s->out_len = 0;
  }
  static char const *const words[] = {"scene", "state", "rgb", "set", "get", "garland", "morse", "all", "tip", "color=ff00ff", "speed=400",
                                      "n=1000", "text=ABC", "idle", "gain", "100,50,20", "ffffff", "ttl=9", "save", "pattern", "new", "add", "run", "clear", "custom", "20", "status", "99999999999"};
  for (int i = 0; i < 50000; i++) {
    for (uint32_t n = rnd(18); n; n--) {
      char const *w = words[rnd(sizeof words / sizeof words[0])];
      sim_input(s, w, (uint32_t) strlen(w));
      sim_input(s, rnd(9) ? " " : ",", 1);
    }
    sim_input(s, "\r\n", 2);
    sim_sense(s, (int) rnd(1000), (int) rnd(90));
    sim_run(s, rnd(200));
    s->out_len = 0;
  }
  sim_free(s);
  puts("core: ok");
  return 0;
}
