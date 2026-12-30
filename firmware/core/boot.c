#include "boot.h"

static void put(boot_keep_t *keep, uint32_t starts) {
  keep->starts = starts;
  keep->starts_check = ~starts;
}

bool boot_wants_rom(boot_keep_t *keep, bool power_on) {
  if (keep->request == BOOT_REQUEST) {
    keep->request = 0;
    put(keep, 0);
    return true;
  }
  if (power_on || keep->starts != ~keep->starts_check) put(keep, 0);
  if (keep->starts >= BOOT_MAX_STARTS) {
    put(keep, 0);
    return true;
  }
  put(keep, keep->starts + 1u);
  return false;
}

void boot_survived(boot_keep_t *keep) { put(keep, 0); }
