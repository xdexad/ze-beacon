# Hardware

ZE Beacon rev 1: a white board of 11 x 42 mm plus the USB-A plug, two RGB LEDs ("tip" and "side"), one touch electrode. No
button, no radio, no sound.

- MCU: STM32C071FBP6, TSSOP-20, Cortex-M0+ at 48 MHz, 128 KB flash in 2 KB pages, 24 KB RAM.
- No crystal: USB runs from HSIUSB48, trimmed by the CRS to the USB start of frame.

| Pin | Port | Function | Notes |
|---|---|---|---|
| 9 / 8 / 7 | PA2 / PA1 / PA0 | tip red / green / blue | TIM1_CH3 / CH2 / CH1, AF5 |
| 1 / 2 / 3 | PB7 / PC14 / PC15 | side red / green / blue | TIM3_CH4 (AF3) / CH2 (AF11) / CH3 (AF3) |
| 10 | PA3 | touch electrode through 10 kohm | ADC1_IN3, charge sharing |
| 13 | PA6 | USB voltage / 2 | ADC1_IN6 |
| 11, 12 | PA4, PA5 | not fitted | stay analog |
| 16 / 17 | PA11 / PA12 | USB D- / D+ | full speed |
| 18 / 19 / 6 | PA13 / PA14 / PF2 | SWDIO / SWCLK / NRST | |

## Rules for the LED pins

The LEDs hang on the 5 V of USB and the pins sink their current: open drain, active low. While an LED is off its pin sees up
to 5 V. So these six pins must **never** be push-pull high, never have a pull resistor, and PA0 to PA2 must never be analog.
Breaking this can damage the chip. PB8, PA15, PA9 and PA10 share package pins with used ones and stay untouched.

## Light

About 6 mA red, 4.3 mA green and 2 mA blue per LED. The PWM has 14 bits at 2.9 kHz; a 1 kHz interrupt spreads four more bits over
time, so slow fades have no steps at the dark end. Scenes compute in perceived brightness, gamma 2.2.

The factory colour correction is 100,45,100. The green value was chosen by eye on one board with a warm tone; the calculated 87
looked green. Compare your own boards with `beacon scene solid --color white` and change it with
`beacon config gain 100,45,100`.

## Touch

Charge sharing: the ADC capacitor is charged to the supply and connected to the empty electrode. A finger adds capacitance and
lowers the reading. Measured on one bare board: untouched about 796 with noise of some 10 counts, finger about 325 (down to 0).
A plastic cap makes the step much smaller; by simulation 60 to 310 counts. The firmware follows a slow baseline and calls 40
counts below it a touch (`touch_step`).

## The way back to the boot loader

An empty chip starts its ROM boot loader by itself (USB 0483:df11). After that there are three ways, and each firmware must keep
all of them:

1. the command `dfu`;
2. the touch key held from power-on for 5 s: violet grows, two white blinks, dark. This code uses no USB, no settings, no scenes.
   The limit is fixed (a reading below 600), so a cap may weaken it;
3. the watchdog: after three starts in a row that did not live for 10 s. The count is in RAM, a power cycle clears it.

`make -C firmware TEST_HANG=1` builds an image that hangs on purpose after 6 s, to test the third way. Before you flash it, make
sure that the first two work.

The solder bridge JP1 does not help: the factory option nBOOT_SEL = 1 makes the chip ignore BOOT0. The last resort is a
programmer on the test pads. Never write option bytes.

After any reset the firmware stays off the bus for a moment. Some hubs lose a device that goes and comes back within a few
milliseconds and need to be unplugged themselves; this was seen on a real hub.

## USB identity

`firmware/src/usb_ids.h` holds it, nothing else does. `0483:5740` is the demo pair of STMicroelectronics: for the bench only.
Boards that go to other people need a pair of their own. Do not invent one and do not take one from another product.
