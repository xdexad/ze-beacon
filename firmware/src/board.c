#include "board.h"

#include "stm32c0xx.h"
#include "tusb.h"

#define PWM_TOP        16384u       // 48 MHz / 16384 = 2.93 kHz, 14 bit
#define ROM_BASE       0x1FFF0000u  // system memory (AN2606, STM32C071xx)
#define VREFINT_CAL    (*(uint16_t const *) 0x1FFF756Au)  // DS14693, at 3.0 V
#define TS_CAL1        (*(uint16_t const *) 0x1FFF7568u)  // DS14693, 30 C at 3.0 V
#define SPIN_LIMIT     200000u      // every wait for the hardware ends: some 10 ms

enum { CH_TOUCH = 3, CH_VBUS = 6, CH_TEMP = 9, CH_VREFINT = 10, CH_VDDA = 15 };
enum { LED_N = 6 };

extern uint8_t const _image_end[], _store[];

boot_keep_t boot_keep __attribute__((section(".keep")));
volatile uint32_t board_ms;
static uint32_t volatile target[LED_N];

void _init(void) {}
void _fini(void) {}

#define WAIT_WHILE(cond) for (uint32_t spin_ = SPIN_LIMIT; (cond) && spin_; spin_--) {}

// ---------------------------------------------------------------- start, reset, watchdog
bool board_reset_was_power_on(void) { return (RCC->CSR2 & RCC_CSR2_PWRRSTF) != 0; }

char const *board_reset_reason(void) {
  uint32_t const f = RCC->CSR2;
  RCC->CSR2 |= RCC_CSR2_RMVF;
  if (f & RCC_CSR2_PWRRSTF) return "power";
  if (f & (RCC_CSR2_IWDGRSTF | RCC_CSR2_WWDGRSTF)) return "watchdog";
  if (f & RCC_CSR2_SFTRSTF) return "software";
  if (f & RCC_CSR2_PINRSTF) return "pin";
  return "other";
}

// The ROM loader starts us with a jump ("leave") and leaves its clocks behind. Only a reset gives a clean chip.
bool board_started_by_jump(void) {
  uint32_t const flags = RCC_CSR2_PWRRSTF | RCC_CSR2_IWDGRSTF | RCC_CSR2_WWDGRSTF | RCC_CSR2_SFTRSTF | RCC_CSR2_PINRSTF |
                         RCC_CSR2_OBLRSTF | RCC_CSR2_LPWRRSTF;
  return !(RCC->CSR2 & flags) || (RCC->CR & RCC_CR_HSIUSB48ON) || (RCC->APBENR1 & RCC_APBENR1_USBEN);
}

// Some hubs lose a device that goes and comes back within a few milliseconds. Off the bus for a quarter of a second.
void board_stay_off_the_bus(void) {
  for (volatile uint32_t n = 12000000u / 4u / 10u; n; n--) {}  // at 12 MHz, about 10 cycles a turn
}

void board_enter_rom(void) {
  uint32_t const *rom = (uint32_t const *) ROM_BASE;
  __disable_irq();
  SCB->VTOR = ROM_BASE;
  __set_MSP(rom[0]);
  __enable_irq();
  ((void (*)(void)) rom[1])();
  for (;;) {}
}

void board_reset(void) {
  __DSB();
  NVIC_SystemReset();
  for (;;) {}
}

void HardFault_Handler(void) { board_reset(); }  // counts as a start that did not survive

void board_watchdog_start(void) {
  IWDG->KR = 0xCCCC;  // on; only a reset turns it off, so the ROM loader is always entered after a reset
  IWDG->KR = 0x5555;
  IWDG->PR = 3;       // 32 kHz / 32
  IWDG->RLR = 2000;
  WAIT_WHILE(IWDG->SR);
  IWDG->KR = 0xAAAA;
}

void board_watchdog_kick(void) { IWDG->KR = 0xAAAA; }

void board_clocks_init(void) {
  FLASH->ACR = (FLASH->ACR & ~FLASH_ACR_LATENCY) | FLASH_ACR_LATENCY_0;  // 1 wait state above 24 MHz
  WAIT_WHILE((FLASH->ACR & FLASH_ACR_LATENCY) != FLASH_ACR_LATENCY_0);
  RCC->CR &= ~RCC_CR_HSIDIV;  // HSI48 / 1 = 48 MHz (reset value: / 4)
  RCC->CR |= RCC_CR_HSIUSB48ON;
  WAIT_WHILE(!(RCC->CR & RCC_CR_HSIUSB48RDY));
  RCC->CCIPR2 &= ~RCC_CCIPR2_USBSEL;  // USB from HSIUSB48
  RCC->IOPENR |= RCC_IOPENR_GPIOAEN | RCC_IOPENR_GPIOBEN | RCC_IOPENR_GPIOCEN;
  RCC->APBENR1 |= RCC_APBENR1_TIM3EN | RCC_APBENR1_USBEN | RCC_APBENR1_CRSEN;
  RCC->APBENR2 |= RCC_APBENR2_SYSCFGEN | RCC_APBENR2_TIM1EN | RCC_APBENR2_ADCEN;
  (void) RCC->APBENR2;
  // the CRS trims HSIUSB48 to the USB start of frame (reset value of CRS_CFGR: SYNC = USB SOF, 1 kHz)
  CRS->CR |= CRS_CR_AUTOTRIMEN | CRS_CR_CEN;
  // Run from HSIUSB48 as well: trimmed by the computer's frames, all boards on it keep the same time. HSI alone was
  // measured 0.4 % off, a quarter of a second in a minute. If the switch fails, HSI stays.
  RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_1;
  WAIT_WHILE((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_1);
  if ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_1) RCC->CFGR &= ~RCC_CFGR_SW;
  SystemCoreClock = 48000000u;
  SysTick_Config(48000u);
}

// ---------------------------------------------------------------- LEDs
// Common anode on the 5 V of USB, each cathode sunk by one open-drain pin: the timer output is active low.
//   tip:  PA2 red, PA1 green, PA0 blue  = TIM1_CH3 / CH2 / CH1, AF5
//   side: PB7 red, PC14 green, PC15 blue = TIM3_CH4 (AF3) / CH2 (AF11) / CH3 (AF3)
// These pins see up to 5 V while their LED is off: never push-pull, never analog, never a pull.
static void pin_af_od(GPIO_TypeDef *port, unsigned pin, unsigned af) {
  port->OTYPER |= 1u << pin;
  port->PUPDR &= ~(3u << (2 * pin));
  port->AFR[pin >> 3] = (port->AFR[pin >> 3] & ~(15u << (4 * (pin & 7)))) | (af << (4 * (pin & 7)));
  port->MODER = (port->MODER & ~(3u << (2 * pin))) | (2u << (2 * pin));
}

void board_leds_init(void) {
  // PWM mode 1 with preload, output active low, all duties 0 before the pins are connected
  TIM1->ARR = TIM3->ARR = PWM_TOP - 1;
  TIM1->CCMR1 = TIM_CCMR1_OC1M_2 | TIM_CCMR1_OC1M_1 | TIM_CCMR1_OC1PE | TIM_CCMR1_OC2M_2 | TIM_CCMR1_OC2M_1 | TIM_CCMR1_OC2PE;
  TIM1->CCMR2 = TIM_CCMR2_OC3M_2 | TIM_CCMR2_OC3M_1 | TIM_CCMR2_OC3PE;
  TIM1->CCER = TIM_CCER_CC1E | TIM_CCER_CC1P | TIM_CCER_CC2E | TIM_CCER_CC2P | TIM_CCER_CC3E | TIM_CCER_CC3P;
  TIM3->CCMR1 = TIM_CCMR1_OC2M_2 | TIM_CCMR1_OC2M_1 | TIM_CCMR1_OC2PE;
  TIM3->CCMR2 = TIM_CCMR2_OC3M_2 | TIM_CCMR2_OC3M_1 | TIM_CCMR2_OC3PE | TIM_CCMR2_OC4M_2 | TIM_CCMR2_OC4M_1 | TIM_CCMR2_OC4PE;
  TIM3->CCER = TIM_CCER_CC2E | TIM_CCER_CC2P | TIM_CCER_CC3E | TIM_CCER_CC3P | TIM_CCER_CC4E | TIM_CCER_CC4P;
  TIM1->BDTR = TIM_BDTR_MOE;
  TIM1->EGR = TIM3->EGR = TIM_EGR_UG;
  TIM1->CR1 = TIM3->CR1 = TIM_CR1_ARPE | TIM_CR1_CEN;
  pin_af_od(GPIOA, 0, 5);
  pin_af_od(GPIOA, 1, 5);
  pin_af_od(GPIOA, 2, 5);
  pin_af_od(GPIOB, 7, 3);
  pin_af_od(GPIOC, 14, 11);
  pin_af_od(GPIOC, 15, 3);
}

void board_leds_put(light_t const *x) {
  for (unsigned i = 0; i < LED_N; i++) target[i] = x->ch[i];
}

void SysTick_Handler(void) {
  static uint32_t volatile *const ccr[LED_N] = {&TIM1->CCR3, &TIM1->CCR2, &TIM1->CCR1, &TIM3->CCR4, &TIM3->CCR2, &TIM3->CCR3};
  static uint32_t rest[LED_N];
  board_ms++;
  for (unsigned i = 0; i < LED_N; i++) {  // 18 bit of light on a 14 bit timer: the rest goes into the next millisecond
    uint32_t const v = target[i] + rest[i];
    *ccr[i] = v >> 4;
    rest[i] = v & 15u;
  }
}

// ---------------------------------------------------------------- ADC
static void wait_us(uint32_t us) {
  for (volatile uint32_t n = us * 6u; n; n--) {}  // at least us at 48 MHz
}

void board_adc_init(void) {
  ADC1->CR = ADC_CR_ADVREGEN;
  wait_us(50);
  ADC1->CFGR2 = ADC_CFGR2_CKMODE_1;  // PCLK / 4 = 12 MHz
  ADC1->CR |= ADC_CR_ADCAL;
  WAIT_WHILE(ADC1->CR & ADC_CR_ADCAL);
  wait_us(5);
  ADC1_COMMON->CCR |= ADC_CCR_VREFEN | ADC_CCR_TSEN;
  ADC1->SMPR = ADC_SMPR_SMP1;  // 160.5 cycles = 13 us
  ADC1->ISR = ADC_ISR_ADRDY;
  ADC1->CR |= ADC_CR_ADEN;
  WAIT_WHILE(!(ADC1->ISR & ADC_ISR_ADRDY));
  wait_us(150);  // start-up of the reference buffer and the temperature sensor
}

static void adc_select(unsigned ch) {
  ADC1->ISR = ADC_ISR_CCRDY;
  ADC1->CHSELR = 1u << ch;
  for (uint32_t n = 0; n < 200 && !(ADC1->ISR & ADC_ISR_CCRDY); n++) {}
}

static uint32_t adc_convert(void) {
  ADC1->ISR = ADC_ISR_EOC;
  ADC1->CR |= ADC_CR_ADSTART;
  WAIT_WHILE(!(ADC1->ISR & ADC_ISR_EOC));
  return ADC1->DR;
}

static uint32_t adc_mean(unsigned ch) {
  uint32_t sum = 0;
  adc_select(ch);
  (void) adc_convert();
  for (int i = 0; i < 16; i++) sum += adc_convert();
  return sum / 16u;
}

// Charge sharing: the ADC capacitor holds VDDA, the electrode is empty; a finger adds capacitance and lowers the value.
uint32_t board_touch_raw(unsigned pairs) {
  uint32_t sum = 0;
  for (unsigned i = 0; i < pairs; i++) {
    GPIOA->BRR = 1u << 3;
    GPIOA->MODER = (GPIOA->MODER & ~(3u << 6)) | (1u << 6);  // PA3 low: empty the electrode through 10 kohm
    adc_select(CH_VDDA);
    (void) adc_convert();
    adc_select(CH_TOUCH);
    GPIOA->MODER |= 3u << 6;  // analog
    sum += adc_convert();
  }
  return sum / pairs;
}

void board_measure(uint16_t *vdda_mv, uint16_t *vbus_mv, int16_t *temp_c) {
  uint32_t const ref = adc_mean(CH_VREFINT);
  uint32_t const vdda = ref ? 3000u * VREFINT_CAL / ref : 0;
  *vdda_mv = (uint16_t) vdda;
  *vbus_mv = (uint16_t) (2u * adc_mean(CH_VBUS) * vdda / 4095u);
  // DS14693: about 2.53 mV per degree, one-point calibration at 30 C (+-5 C)
  int32_t const ts = (int32_t) (adc_mean(CH_TEMP) * vdda / 3000u) - (int32_t) TS_CAL1;
  *temp_c = (int16_t) (30 + ts * 3000 * 100 / (4095 * 253));
}

// ---------------------------------------------------------------- identity
char const *board_serial(void) {
  static char text[25];
  if (!text[0]) {
    uint8_t const *uid = (uint8_t const *) UID_BASE;
    for (unsigned i = 0; i < 12; i++) {
      text[2 * i] = "0123456789ABCDEF"[uid[i] >> 4];
      text[2 * i + 1] = "0123456789ABCDEF"[uid[i] & 15];
    }
  }
  return text;
}

uint32_t board_birth_seed(void) { return crc32_ze((void const *) UID_BASE, 12) | 1u; }

uint32_t board_image_crc(void) { return crc32_ze((void const *) FLASH_BASE, (uint32_t) _image_end - FLASH_BASE); }

// ---------------------------------------------------------------- settings pages
static bool flash_ready(void) {
  for (uint32_t start = board_ms; FLASH->SR & (FLASH_SR_BSY1 | FLASH_SR_CFGBSY);) {
    if (board_ms - start > 200u) return false;
  }
  return true;
}
static void flash_unlock(void) {
  if (FLASH->CR & FLASH_CR_LOCK) {
    FLASH->KEYR = 0x45670123u;
    FLASH->KEYR = 0xCDEF89ABu;
  }
  FLASH->SR = 0xFFFFu;  // old error flags would block the next operation
}
static bool flash_done(void) {
  bool const ok = flash_ready() && !(FLASH->SR & (FLASH_SR_PROGERR | FLASH_SR_WRPERR | FLASH_SR_PGAERR | FLASH_SR_SIZERR | FLASH_SR_PGSERR));
  FLASH->CR &= ~(FLASH_CR_PG | FLASH_CR_PER | FLASH_CR_PNB);
  FLASH->CR |= FLASH_CR_LOCK;
  return ok;
}

static bool store_erase(void *ctx, uint32_t page) {
  (void) ctx;
  if (page >= STORE_PAGES || !flash_ready()) return false;
  uint32_t const n = ((uint32_t) _store - FLASH_BASE) / STORE_PAGE + page;
  flash_unlock();
  FLASH->CR = (FLASH->CR & ~FLASH_CR_PNB) | FLASH_CR_PER | (n << FLASH_CR_PNB_Pos);
  FLASH->CR |= FLASH_CR_STRT;
  return flash_done();
}

static bool store_program(void *ctx, uint32_t offset, void const *data, uint32_t len) {
  (void) ctx;
  uint32_t const *src = data;
  if (offset + len > STORE_SIZE || ((offset | len) & 7u) || !flash_ready()) return false;
  uint32_t volatile *dst = (uint32_t volatile *) ((uint32_t) _store + offset);
  flash_unlock();
  FLASH->CR |= FLASH_CR_PG;
  for (; len; len -= 8) {
    __disable_irq();
    *dst++ = *src++;
    __ISB();
    *dst++ = *src++;
    __enable_irq();
    if (!flash_ready()) break;
  }
  return flash_done() && len == 0;
}

void board_store(store_t *st) {
  st->mem = _store;
  st->erase = store_erase;
  st->program = store_program;
  st->ctx = NULL;
}
