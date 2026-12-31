#include "settings.h"

#include <string.h>

#define PER_PAGE (STORE_PAGE / STORE_SLOT)
#define SLOTS (2u * PER_PAGE)

typedef struct {
  uint32_t magic, first;  // first page
} log_t;
static log_t const settings_log = {0x4E425A45u, 2}, pattern_log = {0x50425A45u, 0};  // "EZBN", "EZBP"

typedef struct {
  uint32_t magic, version, seq;
  char scene_name[SCENE_NAME_LEN], idle_name[SCENE_NAME_LEN];  // names survive a changed scene table, numbers do not
  settings_t body;
} record_t;
typedef struct {
  uint32_t magic, version, seq;
  pattern_t body;
} pattern_record_t;

typedef union {
  record_t rec;
  pattern_record_t pat;
  uint8_t raw[STORE_SLOT];
  uint32_t word[STORE_SLOT / 4];
} slot_t;
_Static_assert(sizeof(record_t) <= STORE_SLOT - 4, "record does not fit into a slot");
_Static_assert(sizeof(pattern_record_t) <= STORE_SLOT - 4, "pattern does not fit into a slot");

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

static bool valid(log_t const *log, uint8_t const *p, slot_t *out) {
  memcpy(out, p, sizeof *out);
  return out->rec.magic == log->magic && out->rec.version == STORE_VERSION &&
         out->word[STORE_SLOT / 4 - 1] == crc32_ze(out, STORE_SLOT - 4);
}

static int newest(store_t const *st, log_t const *log, slot_t *out) {
  uint8_t const *const mem = st->mem + log->first * STORE_PAGE;
  slot_t s;
  int best = -1;
  uint32_t best_seq = 0;
  for (uint32_t i = 0; i < SLOTS; i++) {
    if (!valid(log, mem + i * STORE_SLOT, &s)) continue;
    if (best < 0 || (int32_t) (s.rec.seq - best_seq) > 0) {
      best = (int) i;
      best_seq = s.rec.seq;
    }
  }
  if (best >= 0) (void) valid(log, mem + (uint32_t) best * STORE_SLOT, out);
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
  if (newest(st, &settings_log, &slot) < 0) return false;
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

static bool append(store_t const *st, log_t const *log, slot_t *slot) {
  slot_t check;
  int const last = newest(st, log, &check);
  uint32_t const seq = last < 0 ? 1u : check.rec.seq + 1u;
  slot->rec.magic = log->magic;
  slot->rec.version = STORE_VERSION;
  slot->rec.seq = seq;
  slot->word[STORE_SLOT / 4 - 1] = crc32_ze(slot, STORE_SLOT - 4);

  uint32_t const page = last < 0 ? 1u : (uint32_t) last / PER_PAGE;
  for (uint32_t i = last < 0 ? PER_PAGE : (uint32_t) last % PER_PAGE + 1u; i < PER_PAGE; i++) {
    uint32_t const at = ((log->first + page) * PER_PAGE + i) * STORE_SLOT;
    if (!blank(st->mem + at)) continue;  // an interrupted write
    if (st->program(st->ctx, at, slot, STORE_SLOT) && valid(log, st->mem + at, &check) && check.rec.seq == seq) return true;
  }
  uint32_t const other = log->first + (page ^ 1u);  // full: the other page holds only older records
  uint32_t const at = other * STORE_PAGE;
  return st->erase(st->ctx, other) && st->program(st->ctx, at, slot, STORE_SLOT) && valid(log, st->mem + at, &check) &&
         check.rec.seq == seq;
}

bool settings_save(store_t const *st, settings_t const *s) {
  slot_t slot;
  memset(&slot, 0, sizeof slot);
  strncpy(slot.rec.scene_name, scene_table[s->scene.id].name, SCENE_NAME_LEN - 1);
  strncpy(slot.rec.idle_name, scene_table[s->idle.id].name, SCENE_NAME_LEN - 1);
  slot.rec.body = *s;
  return append(st, &settings_log, &slot);
}

bool pattern_load(store_t const *st, pattern_t *p) {
  slot_t slot;
  if (newest(st, &pattern_log, &slot) >= 0 && pattern_ok(&slot.pat.body)) *p = slot.pat.body;
  else memset(p, 0, sizeof *p);
  return p->n > 0;
}

bool pattern_save(store_t const *st, pattern_t const *p) {
  slot_t slot;
  memset(&slot, 0, sizeof slot);
  slot.pat.body = *p;
  return append(st, &pattern_log, &slot);
}
