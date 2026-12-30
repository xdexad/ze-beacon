// The way back, part that decides. The block lives in RAM that a reset keeps and a power cycle loses.
#ifndef ZE_BOOT_H
#define ZE_BOOT_H

#include <stdbool.h>
#include <stdint.h>

#define BOOT_REQUEST 0xB007DF11u
#define BOOT_CLEAN 0xC1EA4001u
#define BOOT_MAX_STARTS 3u     // this many starts in a row without surviving go to the ROM loader
#define BOOT_SURVIVED_MS 10000u

typedef struct {
  uint32_t request;       // BOOT_REQUEST: go to the ROM loader
  uint32_t starts;        // starts that have not survived yet
  uint32_t starts_check;  // ~starts, so that random RAM is not taken for a count
  uint32_t clean;         // BOOT_CLEAN: a reset after a jump from the ROM loader has been made
} boot_keep_t;

bool boot_wants_reset(boot_keep_t *keep, bool jumped);     // never twice in a row
bool boot_wants_rom(boot_keep_t *keep, bool power_on);  // call once at every start
void boot_survived(boot_keep_t *keep);

#endif
