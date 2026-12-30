#include "light.h"

#include <string.h>

#include "light_tables.h"

uint32_t hash32(uint32_t seed, uint32_t n) {
  uint32_t x = seed ^ (n * 0x9E3779B1u);
  x ^= x >> 16;
  x *= 0x7FEB352Du;
  x ^= x >> 15;
  x *= 0x846CA68Bu;
  x ^= x >> 16;
  return x;
}

uint32_t crc32_ze(void const *data, uint32_t len) {
  uint8_t const *p = data;
  uint32_t crc = 0xFFFFFFFFu;
  while (len--) {
    crc ^= *p++;
    for (int i = 0; i < 8; i++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}

uint32_t mul16(uint32_t a, uint32_t b) {
  uint32_t const x = a * b;  // fits: 65535 * 65535 < 2^32
  return (x + (x >> 16) + 1u) >> 16;
}

uint32_t wave16(uint32_t phase) {
  phase &= 0xFFFFu;
  if (phase >= 0x8000u) phase = 0x10000u - phase;  // 0..0x8000
  uint32_t const i = phase >> 9;
  uint32_t const f = phase & 511u;
  if (i >= 64u) return 65535u;
  return cos_tab[i] + ((((uint32_t) cos_tab[i + 1] - cos_tab[i]) * f) >> 9);
}

uint32_t ease16(uint32_t x) { return x >= 65535u ? 65535u : wave16(x >> 1); }

uint32_t ramp16(uint32_t t, uint32_t len) {
  if (len == 0 || t >= len) return 65535u;
  if (len > 65535u) {
    uint32_t const k = len / 65535u + 1u;
    t /= k;
    len /= k;
    if (t >= len) return 65535u;
  }
  return t * 65535u / len;
}

uint32_t noise16(uint32_t seed, uint32_t t, uint32_t period) {
  if (period == 0) period = 1;
  uint32_t const i = t / period;
  uint32_t const a = hash32(seed, i) >> 16;
  uint32_t const b = hash32(seed, i + 1u) >> 16;
  uint32_t const k = ease16(ramp16(t % period, period));
  return mul16(a, 65535u - k) + mul16(b, k);
}

uint32_t bump16(uint32_t t, uint32_t up, uint32_t hold, uint32_t down) {
  if (t < up) return ease16(ramp16(t, up));
  t -= up;
  if (t < hold) return 65535u;
  t -= hold;
  if (t < down) return ease16(65535u - ramp16(t, down));
  return 0;
}

px_t px_rgb(uint32_t c) {
  px_t const p = {(uint16_t) (((c >> 16) & 255u) * 257u), (uint16_t) (((c >> 8) & 255u) * 257u),
                  (uint16_t) ((c & 255u) * 257u)};
  return p;
}

px_t px_scale(px_t a, uint32_t k) {
  px_t const p = {(uint16_t) mul16(a.r, k), (uint16_t) mul16(a.g, k), (uint16_t) mul16(a.b, k)};
  return p;
}

static uint16_t mix1(uint32_t a, uint32_t b, uint32_t k) {
  uint32_t const v = mul16(a, 65535u - k) + mul16(b, k);
  return (uint16_t) (v > 65535u ? 65535u : v);
}

px_t px_mix(px_t a, px_t b, uint32_t k) {
  px_t const p = {mix1(a.r, b.r, k), mix1(a.g, b.g, k), mix1(a.b, b.b, k)};
  return p;
}

px_t px_max(px_t a, px_t b) {
  px_t const p = {a.r > b.r ? a.r : b.r, a.g > b.g ? a.g : b.g, a.b > b.b ? a.b : b.b};
  return p;
}

uint32_t lin(uint32_t v) {
  if (v >= 65535u) return LIGHT_MAX;
  uint32_t const i = v >> 9;
  uint32_t const f = v & 511u;
  return gamma_tab[i] + (((gamma_tab[i + 1] - gamma_tab[i]) * f) >> 9);
}

void limiter_init(limiter_t *l) { memset(l, 0, sizeof *l); }

bool limiter_run(limiter_t *l, uint32_t now, light_t *x) {
  bool held = false;
  for (int c = 0; c < 3; c++) {
    uint32_t sum = x->ch[c] + x->ch[c + 3];
    while (l->rises[c] && now - l->rise_at[c][0] >= FLASH_WINDOW_MS) {  // forget the oldest rise
      l->rise_at[c][0] = l->rise_at[c][1];
      l->rise_at[c][1] = l->rise_at[c][2];
      l->rises[c]--;
    }
    if (l->up[c]) {
      if (sum > l->extreme[c]) {
        l->extreme[c] = sum;
      } else if (l->extreme[c] - sum >= FLASH_STEP) {
        l->up[c] = false;
        l->extreme[c] = sum;
      }
      continue;
    }
    if (sum < l->extreme[c]) {
      l->extreme[c] = sum;
    } else if (sum - l->extreme[c] >= FLASH_STEP) {
      if (l->rises[c] < 3) {
        l->rise_at[c][l->rises[c]++] = now;
        l->up[c] = true;
        l->extreme[c] = sum;
      } else {  // the fourth flash in a second: stay just below the step
        uint32_t const cap = l->extreme[c] + FLASH_STEP - 1u;
        uint32_t const k = (cap >> 4) * 4096u / (sum >> 4);
        x->ch[c] = (x->ch[c] >> 6) * k >> 6;
        x->ch[c + 3] = (x->ch[c + 3] >> 6) * k >> 6;
        held = true;
      }
    }
  }
  return held;
}
