// The only place with the USB identity.
//
// 0483:5740 is the demo pair of STMicroelectronics for a virtual COM port. It is for the bench. Boards or images that go
// to other people need a pair of their own; replace the two numbers here. Programs on the computer must not rely on the
// numbers: they check the product string and the answer to "id".
#ifndef ZE_USB_IDS_H
#define ZE_USB_IDS_H

#define USB_VID 0x0483
#define USB_PID 0x5740
#define USB_MANUFACTURER "ZeroErrata"
#define USB_PRODUCT "ZE Beacon"

#endif
