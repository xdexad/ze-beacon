// From raw touch readings to gestures. A finger lowers the reading; how much depends on the cap, so the threshold is a
// step below a slowly moving baseline, never an absolute value.
#ifndef ZE_TOUCH_H
#define ZE_TOUCH_H

#include <stdbool.h>
#include <stdint.h>

typedef enum { TOUCH_NONE, TOUCH_DOWN, TOUCH_UP, TOUCH_TAP, TOUCH_DOUBLE, TOUCH_HOLD, TOUCH_RELEASE } touch_event_t;

typedef struct {
  uint32_t base_q8;    // baseline, 1/256 counts
  uint32_t smooth_q4;  // reading, lightly smoothed
  uint32_t since;      // time of the last change
  uint16_t samples;
  uint8_t agree;       // readings in a row that contradict the present state
  bool pressed, held, tapped;
} touch_t;

void touch_init(touch_t *t);
touch_event_t touch_sample(touch_t *t, uint32_t now_ms, uint32_t raw, uint32_t step);  // every 10 ms

#endif
