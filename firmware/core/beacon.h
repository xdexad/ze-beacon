// One Beacon without its hardware: what it shows, what it answers, how it reacts to a finger. The firmware runs one of
// these, the PC simulator any number. Call beacon_tick() every 10 ms and beacon_input() for each byte received.
#ifndef ZE_BEACON_H
#define ZE_BEACON_H

#include "settings.h"
#include "touch.h"

#define FW_VERSION "0.3.0"
#define PROTOCOL_VERSION 1
#define TICK_MS 10u
#define LINE_MAX_LEN 160
#define REPLY_MAX 480
#define STATE_TTL_S 30u
#define NO_HOST_MS 2000u

typedef struct {
  char serial[25];
  uint32_t birth_seed;   // from the unique ID
  uint32_t build;        // CRC-32 of the firmware image
  char const *reset;     // reset reason
  char const *hardware;  // revision
  store_t store;
  void (*send)(void *ctx, char const *text, uint32_t len);
  void *ctx;
} beacon_hw_t;

typedef struct {  // measured by the board, read by the core
  uint16_t vdda_mv, vbus_mv, touch_raw;
  int16_t temp_c;
  bool mounted, suspended, port_open;
} beacon_in_t;

typedef enum { SRC_BASE, SRC_SCENE, SRC_STATE, SRC_RGB, SRC_FRAME, SRC_SELFTEST } source_t;
typedef enum { ASK_NOTHING, ASK_DFU, ASK_REBOOT } ask_t;

typedef struct {
  beacon_hw_t hw;
  beacon_in_t in;
  settings_t set;
  pattern_t pattern, draft;  // the one that "custom" plays, and the one that is being sent
  bool pattern_new;          // differs from the one in the flash
  touch_t touch;
  limiter_t lim_scene, lim_out;
  light_t out;  // what the LEDs get, 0..LIGHT_MAX

  uint64_t now;  // ms since start
  int64_t clock_offset;

  source_t source;
  look_t look;         // SRC_SCENE and SRC_STATE
  uint64_t look_since;
  uint64_t expires;    // 0: never
  frame_t frame;       // SRC_FRAME, and the target of SRC_RGB
  frame_t drawn, snap; // last picture, and the picture a cross-fade starts from
  uint64_t fade_since;
  uint32_t fade_ms;

  uint64_t host_seen, dirty_since, next_heat;
  uint32_t power_q16, bright_q8;
  uint8_t bright, heat;  // heat: percent left by the thermal protection
  bool host, host_known, on, events, dirty, ramp_up, held, limited, hot;
  ask_t ask;

  char line[LINE_MAX_LEN + 1];
  uint16_t line_len;
  bool line_bad;
  char reply[REPLY_MAX];
  uint16_t reply_len;
} beacon_t;

void beacon_init(beacon_t *b, beacon_hw_t const *hw);
void beacon_tick(beacon_t *b, uint32_t elapsed_ms, beacon_in_t const *in);
void beacon_port_opened(beacon_t *b);
void beacon_input(beacon_t *b, char c);

#endif
