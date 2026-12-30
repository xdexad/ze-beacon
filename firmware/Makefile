# ZE Beacon firmware. "sh fetch_deps.sh" once, then "make".
#   GCC_BIN=...   directory with arm-none-eabi-gcc; found in STM32CubeIDE or on the PATH
#   TEST_HANG=1   the image for the watchdog test (docs/HARDWARE.md), in build/hang/
GCC_BIN ?= $(firstword $(wildcard /opt/st/stm32cubeide_*/plugins/*gnu-tools-for-stm32*linux64*/tools/bin))
P    := $(if $(GCC_BIN),$(GCC_BIN)/)arm-none-eabi-
T    := deps/tinyusb/src
C0   := deps/cmsis_c0
B    := build
NAME := ze_beacon
ifdef TEST_HANG
B    := build/hang
NAME := ze_beacon_hang
DEFS := -DTEST_HANG_MS=6000u
endif
OUT  := $(B)/$(NAME)

OWN := src/main.c src/board.c src/usb_descriptors.c \
       core/beacon.c core/boot.c core/light.c core/scenes.c core/settings.c core/touch.c
LIB := $(T)/tusb.c $(T)/common/tusb_fifo.c $(T)/device/usbd.c $(T)/class/cdc/cdc_device.c \
       $(T)/portable/st/stm32_fsdev/dcd_stm32_fsdev.c $(T)/portable/st/stm32_fsdev/fsdev_common.c \
       $(C0)/Source/Templates/system_stm32c0xx.c
ASM := $(C0)/Source/Templates/gcc/startup_stm32c071xx.s
OWN_OBJ := $(addprefix $(B)/,$(notdir $(OWN:.c=.o)))
LIB_OBJ := $(addprefix $(B)/,$(notdir $(LIB:.c=.o) $(ASM:.s=.o)))
VPATH := $(sort $(dir $(OWN) $(LIB) $(ASM)))

CPU     := -mcpu=cortex-m0plus -mthumb
COMMON  := $(CPU) -Os -g3 -std=gnu11 -ffunction-sections -fdata-sections -ffreestanding -ffile-prefix-map=$(CURDIR)=. \
           -DSTM32C071xx -DCFG_TUSB_MCU=OPT_MCU_STM32C0 $(DEFS) -Isrc -Icore -isystem $(T) -isystem $(C0)/Include \
           -isystem deps/cmsis_core/Include
STRICT  := -Wall -Wextra -Wshadow -Wundef -Wstrict-prototypes -Wvla -Werror
LDFLAGS := $(CPU) -Tstm32c071xb.ld -nostartfiles --specs=nano.specs --specs=nosys.specs -Wl,--gc-sections -Wl,--build-id=none \
           -Wl,--fatal-warnings -Wl,-Map=$(OUT).map

all: $(OUT).bin
$(OUT).bin: $(OUT).elf
	$(P)objcopy -O binary $< $@
	@$(P)size $< | awk 'NR==2 {printf "flash %d of 126976 bytes (%.0f %%), RAM %d of 24576 bytes (%.0f %%, 4096 of it kept for the stack)\n", $$1+$$2, ($$1+$$2)/1269.76, $$2+$$3, ($$2+$$3)/245.76}'
	@if $(P)nm $< | grep -qE ' [Tt] (_malloc_r|malloc|_sbrk)$$'; then echo "error: the heap is linked in"; exit 1; fi
	@sha256sum $@
$(OUT).elf: $(OWN_OBJ) $(LIB_OBJ) stm32c071xb.ld
	$(P)gcc $(LDFLAGS) $(OWN_OBJ) $(LIB_OBJ) -o $@
$(OWN_OBJ): $(B)/%.o: %.c $(wildcard src/*.h core/*.h) | $(B)
	$(P)gcc $(COMMON) $(STRICT) -c $< -o $@
$(B)/%.o: %.c src/tusb_config.h | $(B)
	$(P)gcc $(COMMON) -w -c $< -o $@
$(B)/%.o: %.s | $(B)
	$(P)gcc $(CPU) -c $< -o $@
$(B):
	mkdir -p $@
clean:
	rm -rf build
.PHONY: all clean
