#include "settings.h"

#include <string.h>

#define MAGIC 0x4E425A45u  // "EZBN"
#define SLOTS (STORE_SIZE / STORE_SLOT)
#define PER_PAGE (STORE_PAGE / STORE_SLOT)

typedef struct {
  uint32_t magic, version, seq;
  char scene_name[SCENE_NAME_LEN], idle_name[SCENE_NAME_LEN];  // names survive a changed scene table, numbers do not
  settings_t body;
} record_t;

typedef union {
  record_t rec;
  uint8_t raw[STORE_SLOT];
  uint32_t word[STORE_SLOT / 4];
} slot_t;
_Static_assert(sizeof(record_t) <= STORE_SLOT - 4, "record does not fit into a slot");

void settings_default(settings_t *s) {
  memset(s, 0, sizeof *s);
  strcpy(s->name, "beacon");
  look_init(&s->scene, SCENE_GARLAND);
  look_init(&s->idle, scene_find("idle", true));
  s->bright = 100;
  s->limit = 50;
  s->gain[0] = 100;
  s->gain[1] = 45;  // chosen by eye on board no. 1: with 87, the calculated value, warm tones looked green
  s->gain[2] = 100;
  s->touch = 1;
  s->touch_step = 40;
}

static bool valid(uint8_t const *p, slot_t *out) {
  memcpy(out, p, sizeof *out);
  return out->rec.magic == MAGIC && out->rec.version == STORE_VERSION &&
         out->word[STORE_SLOT / 4 - 1] == crc32_ze(out, STORE_SLOT - 4);
}

static int newest(store_t const *st, slot_t *out) {
  slot_t s;
  int best = -1;
  uint32_t best_seq = 0;
  for (uint32_t i = 0; i < SLOTS; i++) {
    if (!valid(st->mem + i * STORE_SLOT, &s)) continue;
    if (best < 0 || (int32_t) (s.rec.seq - best_seq) > 0) {
      best = (int) i;
      best_seq = s.rec.seq;
    }
  }
  if (best >= 0) (void) valid(st->mem + (uint32_t) best * STORE_SLOT, out);
  return best;
}

static void look_restore(look_t *look, char const *name, look_t const *fallback) {
  int id = scene_find(name, false);
  if (id < 0) id = scene_find(name, true);
  if (id < 0) *look = *fallback;
  else look->id = (uint8_t) id;
  look->text[TEXT_MAX] = 0;
}

bool settings_load(store_t const *st, settings_t *s) {
  slot_t slot;
  settings_default(s);
  if (newest(st, &slot) < 0) return false;
  settings_t const def = *s;
  *s = slot.rec.body;
  slot.rec.scene_name[SCENE_NAME_LEN - 1] = slot.rec.idle_name[SCENE_NAME_LEN - 1] = 0;
  s->name[NAME_MAX_LEN] = 0;
  look_restore(&s->scene, slot.rec.scene_name, &def.scene);
  look_restore(&s->idle, slot.rec.idle_name, &def.idle);
  return true;
}

static bool blank(uint8_t const *p) {
  for (uint32_t i = 0; i < STORE_SLOT; i++) {
    if (p[i] != 0xFF) return false;
  }
  return true;
}

bool settings_save(store_t const *st, settings_t const *s) {
  slot_t slot, check;
  int const last = newest(st, &slot);
  uint32_t const seq = last < 0 ? 1u : slot.rec.seq + 1u;
  memset(&slot, 0, sizeof slot);
  slot.rec.magic = MAGIC;
  slot.rec.version = STORE_VERSION;
  slot.rec.seq = seq;
  strncpy(slot.rec.scene_name, scene_table[s->scene.id].name, SCENE_NAME_LEN - 1);
  strncpy(slot.rec.idle_name, scene_table[s->idle.id].name, SCENE_NAME_LEN - 1);
  slot.rec.body = *s;
  slot.word[STORE_SLOT / 4 - 1] = crc32_ze(&slot, STORE_SLOT - 4);

  uint32_t const page = last < 0 ? 1u : (uint32_t) last / PER_PAGE;
  for (uint32_t i = last < 0 ? PER_PAGE : (uint32_t) last % PER_PAGE + 1u; i < PER_PAGE; i++) {
    uint32_t const at = (page * PER_PAGE + i) * STORE_SLOT;
    if (!blank(st->mem + at)) continue;  // an interrupted write
    if (st->program(st->ctx, at, &slot, STORE_SLOT) && valid(st->mem + at, &check) && check.rec.seq == seq) return true;
  }
  uint32_t const other = page ^ 1u;  // full: the other page holds only older records
  uint32_t const at = other * STORE_PAGE;
  return st->erase(st->ctx, other) && st->program(st->ctx, at, &slot, STORE_SLOT) && valid(st->mem + at, &check) &&
         check.rec.seq == seq;
}
