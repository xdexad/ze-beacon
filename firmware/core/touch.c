#include "touch.h"

#include <string.h>

enum { SETTLE = 30, AGREE = 3, HOLD_MS = 600, DOUBLE_MS = 320, STUCK_MS = 20000 };

void touch_init(touch_t *t) { memset(t, 0, sizeof *t); }

touch_event_t touch_sample(touch_t *t, uint32_t now, uint32_t raw, uint32_t step) {
  if (t->samples < SETTLE) {  // the first 0.3 s give the baseline
    if (t->samples++ == 0) {
      t->base_q8 = raw << 8;
      t->smooth_q4 = raw << 4;
    }
    t->base_q8 += ((raw << 8) >> 3) - (t->base_q8 >> 3);
    t->smooth_q4 = raw << 4;
    t->since = now;
    return TOUCH_NONE;
  }
  t->smooth_q4 += ((raw << 4) >> 1) - (t->smooth_q4 >> 1);
  uint32_t const v = t->smooth_q4 >> 4;
  uint32_t const base = t->base_q8 >> 8;
  uint32_t const drop = base > v ? base - v : 0;
  bool const touched = t->pressed ? drop * 5u > step * 3u : drop >= step;

  if (!t->pressed) {
    if (v > base) t->base_q8 += ((v << 8) - t->base_q8) >> 5;  // up quickly: the finger was there at power-on
    else if (!touched) t->base_q8 -= (t->base_q8 - (v << 8)) >> 9;  // down slowly: warmth, damp
  }

  if (touched == t->pressed) {
    t->agree = 0;
  } else if (++t->agree >= AGREE) {
    uint32_t const length = now - t->since;
    t->agree = 0;
    t->pressed = touched;
    t->since = now;
    if (touched) return TOUCH_DOWN;
    if (t->held) {
      t->held = false;
      return TOUCH_RELEASE;
    }
    if (length < HOLD_MS + 100u) {
      if (t->tapped) {
        t->tapped = false;
        return TOUCH_DOUBLE;
      }
      t->tapped = true;
    }
    return TOUCH_UP;
  }

  uint32_t const age = now - t->since;
  if (t->pressed) {
    if (!t->held && age >= HOLD_MS) {
      t->held = true;
      t->tapped = false;
      return TOUCH_HOLD;
    }
    if (age >= STUCK_MS) {  // no finger stays this long: something else changed, take it as the new normal
      t->base_q8 = v << 8;
      t->pressed = false;
      t->held = false;
      t->since = now;
      return TOUCH_RELEASE;
    }
  } else if (t->tapped && age >= DOUBLE_MS) {
    t->tapped = false;
    return TOUCH_TAP;
  }
  return TOUCH_NONE;
}
