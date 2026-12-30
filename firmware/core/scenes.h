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

enum { KIND_FESTIVE, KIND_CALM, KIND_SIGNAL, KIND_STATE };

typedef struct {
  uint32_t t;        // scene clock in ms, already multiplied by speed; common to all boards after "time"
  uint32_t elapsed;  // ms since this scene started, multiplied by speed
  uint32_t seed;
  px_t c1, c2;
  look_t const *look;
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
int scene_find(char const *name, bool state);  // -1: unknown
void look_init(look_t *look, int id);
void scene_draw(look_t const *look, uint32_t birth_seed, uint64_t clock_ms, uint32_t elapsed_ms, frame_t *out);

#endif
