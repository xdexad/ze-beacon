// ZE Beacon firmware: start, the way back to the ROM loader, and the loop around core/beacon.c.
#include <string.h>

#include "beacon.h"
#include "board.h"
#include "stm32c0xx.h"
#include "tusb.h"

static beacon_t beacon;
static bool suspended;

void USB_DRD_FS_IRQHandler(void) { tud_int_handler(0); }
uint32_t tusb_time_millis_api(void) { return board_ms; }
void tud_suspend_cb(bool remote_wakeup_en) {
  (void) remote_wakeup_en;
  suspended = true;
}
void tud_resume_cb(void) { suspended = false; }
void tud_mount_cb(void) { suspended = false; }
void tud_umount_cb(void) { suspended = false; }
void tud_cdc_line_state_cb(uint8_t itf, bool dtr, bool rts) {
  (void) itf, (void) rts;
  if (dtr) beacon_port_opened(&beacon);
}

// ---------------------------------------------------------------- the way back by touch
// A finger that is there at power-on and stays for 5 s asks for the ROM loader. No USB, no settings, no scenes here.
static void touch_way_back(void) {
  uint32_t const start = board_ms;
  uint32_t misses = 0;
  light_t x;
  if (board_touch_raw(16) >= ROM_TOUCH_RAW) return;
  while (board_ms - start < 5000u) {
    uint32_t const age = board_ms - start;
    board_watchdog_kick();
    misses = board_touch_raw(16) >= ROM_TOUCH_RAW ? misses + 1u : 0;
    if (misses > 20u) {  // some 10 ms without a finger: a normal start
      memset(&x, 0, sizeof x);
      board_leds_put(&x);
      return;
    }
    // violet that grows for five seconds
    uint32_t const v = age < 300u ? 0 : LIGHT_MAX / 5000u * age / 4u;
    x = (light_t){{v / 2u, 0, v, v / 2u, 0, v}};
    board_leds_put(&x);
  }
  for (uint32_t t0 = board_ms, t; (t = board_ms - t0) < 1800u;) {  // two white blinks: let go
    uint32_t const v = t % 900u < 450u ? 0 : LIGHT_MAX / 4u;
    x = (light_t){{v, v, v, v, v, v}};
    board_leds_put(&x);
    board_watchdog_kick();
  }
  boot_keep.request = BOOT_REQUEST;
  board_reset();
}

// ---------------------------------------------------------------- USB port
static void usb_send(void *ctx, char const *s, uint32_t len) {
  (void) ctx;
  uint32_t const start = board_ms;
  while (len && tud_cdc_connected() && board_ms - start < 50u) {
    uint32_t const n = tud_cdc_write(s, len);
    s += n;
    len -= n;
    tud_cdc_write_flush();
    if (len) tud_task();
  }
}

static void leave(ask_t ask) {
  uint32_t const start = board_ms;
  light_t const dark = {{0}};
  board_leds_put(&dark);
  while (board_ms - start < 100u) tud_task();  // let the answer out
  tud_disconnect();
  while (board_ms - start < 250u) board_watchdog_kick();
  if (ask == ASK_DFU) boot_keep.request = BOOT_REQUEST;
  else boot_survived(&boot_keep);  // asked for, not a crash
  board_reset();
}

int main(void) {
  if (boot_wants_reset(&boot_keep, board_started_by_jump())) board_reset();
  bool const power_on = board_reset_was_power_on();
  bool const to_rom = boot_wants_rom(&boot_keep, power_on);
  char const *const reason = board_reset_reason();
  if (!power_on) board_stay_off_the_bus();
  if (to_rom) board_enter_rom();
  board_watchdog_start();
  board_clocks_init();
  board_leds_init();
  board_adc_init();
  touch_way_back();

  static beacon_hw_t hw;
  static beacon_in_t in;
  strcpy(hw.serial, board_serial());
  hw.birth_seed = board_birth_seed();
  hw.build = board_image_crc();
  hw.reset = reason;
  hw.hardware = BOARD_REVISION;
  hw.send = usb_send;
  board_store(&hw.store);
  beacon_init(&beacon, &hw);
  board_measure(&in.vdda_mv, &in.vbus_mv, &in.temp_c);

  tusb_rhport_init_t const usb = {.role = TUSB_ROLE_DEVICE, .speed = TUSB_SPEED_AUTO};
  tusb_init(0, &usb);

  uint32_t last = board_ms, measured = last;
  bool survived = false;
  for (;;) {
    board_watchdog_kick();
    tud_task();
    while (tud_cdc_available() && beacon.ask == ASK_NOTHING) beacon_input(&beacon, (char) tud_cdc_read_char());
    if (beacon.ask != ASK_NOTHING) leave(beacon.ask);

    uint32_t const now = board_ms;
    if (now - last >= TICK_MS) {
      in.touch_raw = (uint16_t) board_touch_raw(16);
      if (now - measured >= 1000u) {
        measured = now;
        board_measure(&in.vdda_mv, &in.vbus_mv, &in.temp_c);
      }
      in.mounted = tud_mounted();
      in.suspended = suspended;
      in.port_open = tud_cdc_connected();
      beacon_tick(&beacon, now - last, &in);
      board_leds_put(&beacon.out);
      last = now;
    }
    if (!survived && now >= BOOT_SURVIVED_MS) {
      survived = true;
      boot_survived(&boot_keep);
    }
#ifdef TEST_HANG_MS  // test image for the watchdog way back: works for a while, then hangs
    while (now >= TEST_HANG_MS) {}
#endif
  }
}
