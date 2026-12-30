// Settings and their storage: a log of fixed slots over two flash pages. A new record goes into a blank slot and is
// valid only with its checksum, so a power cut at any moment leaves the old or the new settings.
#ifndef ZE_SETTINGS_H
#define ZE_SETTINGS_H

#include "scenes.h"

#define NAME_MAX_LEN 24
#define SCENE_NAME_LEN 12
#define STORE_PAGE 2048u
#define STORE_PAGES 2u
#define STORE_SLOT 256u
#define STORE_SIZE (STORE_PAGE * STORE_PAGES)
#define STORE_VERSION 1u

typedef struct {
  char name[NAME_MAX_LEN + 1];
  look_t scene;         // played without a computer
  look_t idle;          // shown with a computer while no program speaks
  uint8_t bright;       // percent, perceived
  uint8_t limit;        // percent of full light: cap for everything
  uint8_t gain[3];      // percent, colour correction red green blue
  uint8_t touch;        // 0: gestures off
  uint16_t touch_step;  // counts below the baseline that make a touch
  uint32_t shown_build; // the image whose start show has been seen
} settings_t;

typedef struct {
  uint8_t const *mem;  // STORE_SIZE bytes that can be read directly, erased = 0xFF
  bool (*erase)(void *ctx, uint32_t page);
  bool (*program)(void *ctx, uint32_t offset, void const *data, uint32_t len);  // len: a multiple of 8
  void *ctx;
} store_t;

void settings_default(settings_t *s);
bool settings_load(store_t const *st, settings_t *s);  // false: nothing valid, *s holds the defaults
bool settings_save(store_t const *st, settings_t const *s);

#endif
