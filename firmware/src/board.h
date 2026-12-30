// ZE Beacon rev 1: everything that touches a register. See docs/HARDWARE.md.
#ifndef ZE_BOARD_H
#define ZE_BOARD_H

#include <stdbool.h>
#include <stdint.h>

#include "boot.h"
#include "light.h"
#include "settings.h"

#define BOARD_REVISION "1"
#define ROM_TOUCH_RAW 600u  // a reading below this at power-on is a finger; untouched is about 790

extern boot_keep_t boot_keep;
extern volatile uint32_t board_ms;

bool board_reset_was_power_on(void);
char const *board_reset_reason(void);  // call once, clears the flags
bool board_started_by_jump(void);
void board_stay_off_the_bus(void);
void board_enter_rom(void) __attribute__((noreturn));
void board_reset(void) __attribute__((noreturn));
void board_watchdog_start(void);  // about 2 s
void board_watchdog_kick(void);

void board_clocks_init(void);
void board_leds_init(void);
void board_leds_put(light_t const *x);  // the 1 ms interrupt dithers it onto the pins

void board_adc_init(void);
uint32_t board_touch_raw(unsigned pairs);
void board_measure(uint16_t *vdda_mv, uint16_t *vbus_mv, int16_t *temp_c);

char const *board_serial(void);
uint32_t board_birth_seed(void);
uint32_t board_image_crc(void);
void board_store(store_t *st);

#endif
