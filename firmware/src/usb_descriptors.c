// USB descriptors: a CDC serial port with the unique ID of the chip as serial number.
#include <string.h>

#include "board.h"
#include "tusb.h"
#include "usb_ids.h"

enum { ITF_CDC = 0, ITF_CDC_DATA, ITF_TOTAL };
enum { EP_NOTIF = 0x81, EP_OUT = 0x02, EP_IN = 0x82 };
enum { STR_LANG = 0, STR_MANUFACTURER, STR_PRODUCT, STR_SERIAL, STR_CDC };

static tusb_desc_device_t const desc_device = {
    .bLength = sizeof(tusb_desc_device_t),
    .bDescriptorType = TUSB_DESC_DEVICE,
    .bcdUSB = 0x0200,
    .bDeviceClass = TUSB_CLASS_MISC,
    .bDeviceSubClass = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0 = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor = USB_VID,
    .idProduct = USB_PID,
    .bcdDevice = 0x0100,
    .iManufacturer = STR_MANUFACTURER,
    .iProduct = STR_PRODUCT,
    .iSerialNumber = STR_SERIAL,
    .bNumConfigurations = 1,
};

#define CONFIG_LEN (TUD_CONFIG_DESC_LEN + TUD_CDC_DESC_LEN)

static uint8_t const desc_config[] = {
    TUD_CONFIG_DESCRIPTOR(1, ITF_TOTAL, 0, CONFIG_LEN, 0x00, 100),
    TUD_CDC_DESCRIPTOR(ITF_CDC, STR_CDC, EP_NOTIF, 16, EP_OUT, EP_IN, 64),
};

uint8_t const *tud_descriptor_device_cb(void) { return (uint8_t const *) &desc_device; }

uint8_t const *tud_descriptor_configuration_cb(uint8_t index) {
  (void) index;
  return desc_config;
}

uint16_t const *tud_descriptor_string_cb(uint8_t index, uint16_t langid) {
  static uint16_t buf[33];
  static char const *const strings[] = {NULL, USB_MANUFACTURER, USB_PRODUCT, NULL, USB_PRODUCT " CDC"};
  size_t n = 0;
  (void) langid;
  if (index == STR_LANG) {
    buf[1] = 0x0409;
    n = 1;
  } else {
    char const *s = index == STR_SERIAL ? board_serial() : index < TU_ARRAY_SIZE(strings) ? strings[index] : NULL;
    if (!s) return NULL;
    for (; *s && n < 32; s++) buf[1 + n++] = (uint16_t) *s;
  }
  buf[0] = (uint16_t) ((TUSB_DESC_STRING << 8) | (2 * n + 2));
  return buf;
}
