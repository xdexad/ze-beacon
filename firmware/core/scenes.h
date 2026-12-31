// The scenes. A scene is a pure function of time, seed and parameters: no hidden state, so boards with the same clock
// and seed show the same picture, and tests can look at any moment.
#ifndef ZE_SCENES_H
#define ZE_SCENES_H

#include "light.h"

#define COLOR_DEFAULT 0xFFFFFFFFu
#define TEXT_MAX 24

typedef struct {
  uint32_t color, color2;  // RRGGBB or COLOR_DEFAULT
  uint32_t seed;           // 0: by birth, from the chip's unique ID
  uint16_t speed;          // percent, 10..400
  uint16_t phase;          // place in the set, 0..999
  uint16_t n;              // a number the scene understands: progress, minutes, helpers
  uint8_t id;              // index into scene_table
  uint8_t level;           // percent of perceived brightness, 0..100
  char text[TEXT_MAX + 1];
} look_t;

// A pattern of the user: steps that repeat for ever. Each step fades from the one before it and then holds.
#define PATTERN_STEPS 20
#define PATTERN_STEP_MIN 50u     // ms, fade and hold together
#define PATTERN_STEP_MAX 60000u  // ms, each of the two
typedef struct {
  uint8_t tip[3], side[3];
  uint16_t fade, hold;
} step_t;
typedef struct {
  uint16_t n;  // 0: there is none
  step_t step[PATTERN_STEPS];
} pattern_t;
bool pattern_ok(pattern_t const *p);

enum { KIND_FESTIVE, KIND_CALM, KIND_SIGNAL, KIND_STATE };

typedef struct {
  uint32_t t;        // scene clock in ms, already multiplied by speed; common to all boards after "time"
  uint32_t elapsed;  // ms since this scene started, multiplied by speed
  uint32_t seed;
  px_t c1, c2;
  look_t const *look;
  pattern_t const *pattern;
} scene_in_t;

typedef struct {
  char const *name;
  uint32_t color, color2;
  void (*draw)(scene_in_t const *in, frame_t *out);
  uint8_t kind;
} scene_def_t;

extern scene_def_t const scene_table[];
extern uint8_t const scene_count;

#define SCENE_GARLAND 0  // the factory scene is the first entry
#define SCENE_CUSTOM 8   // plays the pattern; without one it looks like the garland
int scene_find(char const *name, bool state);  // -1: unknown
void look_init(look_t *look, int id);
void scene_draw(look_t const *look, pattern_t const *pattern, uint32_t birth_seed, uint64_t clock_ms, uint32_t elapsed_ms, frame_t *out);

#endif
