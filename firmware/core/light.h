// Light arithmetic shared by the firmware and the PC simulator: colours, fades, random numbers, the flash limiter.
//
// Scenes work in "perceived" values, 0..65535 per channel, where equal steps look equal. lin() turns such a value into
// light, 0..LIGHT_MAX (18 bit). All of it is integer code, so the PC and the chip compute the same picture.
#ifndef ZE_LIGHT_H
#define ZE_LIGHT_H

#include <stdbool.h>
#include <stdint.h>

#define LIGHT_MAX 262143u

typedef struct { uint16_t r, g, b; } px_t;
typedef struct { px_t tip, side; } frame_t;
typedef struct { uint32_t ch[6]; } light_t;  // tip r g b, side r g b, 0..LIGHT_MAX

uint32_t hash32(uint32_t seed, uint32_t n);
uint32_t crc32_ze(void const *data, uint32_t len);  // the common CRC-32 (zlib)

uint32_t mul16(uint32_t a, uint32_t b);             // a * b / 65535, both 0..65535
uint32_t wave16(uint32_t phase);                    // raised cosine: phase 0..65535 -> 0..65535..0
uint32_t ease16(uint32_t x);                        // smooth start and end, 0..65535 -> 0..65535
uint32_t ramp16(uint32_t t, uint32_t len);          // t / len as 0..65535, clamped
uint32_t noise16(uint32_t seed, uint32_t t, uint32_t period);          // smooth random curve, 0..65535
uint32_t bump16(uint32_t t, uint32_t up, uint32_t hold, uint32_t down); // 0 -> 65535 -> 0 with soft edges

px_t px_rgb(uint32_t rrggbb);
px_t px_scale(px_t a, uint32_t k);                  // k 0..65535
px_t px_mix(px_t a, px_t b, uint32_t k);            // k = 0: a, 65535: b
px_t px_max(px_t a, px_t b);

uint32_t lin(uint32_t perceived);                   // gamma 2.2

// No light may flash more than three times in any second. The limiter looks at the sum of both LEDs, colour by colour,
// and refuses the rise that would start a fourth flash; everything slower or smaller passes unchanged.
typedef struct {
  uint32_t extreme[3];
  uint32_t rise_at[3][3];
  uint8_t rises[3];
  bool up[3];
} limiter_t;

#define FLASH_STEP (LIGHT_MAX * 2u / 10u)           // 10 % of both LEDs at full light
#define FLASH_WINDOW_MS 1050u

void limiter_init(limiter_t *l);
bool limiter_run(limiter_t *l, uint32_t now_ms, light_t *x);  // true: something was held back

#endif
