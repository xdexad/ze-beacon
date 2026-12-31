/* STM32C071xB: 128 KB flash, 24 KB RAM. The last four flash pages hold a pattern and the settings, the last 16 bytes of RAM the boot
   block (core/boot.h), which a reset keeps. */
ENTRY(Reset_Handler)
MEMORY
{
  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 120K
  STORE (r)   : ORIGIN = 0x0801E000, LENGTH = 8K
  RAM   (xrw) : ORIGIN = 0x20000000, LENGTH = 24K - 16
  KEEP  (rw)  : ORIGIN = 0x20005FF0, LENGTH = 16
}
_estack = ORIGIN(RAM) + LENGTH(RAM);
_store = ORIGIN(STORE);
_Min_Stack_Size = 0x1000;
SECTIONS
{
  .isr_vector : { KEEP(*(.isr_vector)) . = ALIGN(8); } >FLASH
  .text : { *(.text*) *(.rodata*) KEEP(*(.init)) KEEP(*(.fini)) . = ALIGN(8); _etext = .; } >FLASH
  .ARM.exidx : { *(.ARM.exidx* .ARM.extab*) . = ALIGN(8); } >FLASH
  .init_array : {
    __preinit_array_start = .; KEEP(*(.preinit_array*)) __preinit_array_end = .;
    __init_array_start = .; KEEP(*(SORT(.init_array.*))) KEEP(*(.init_array*)) __init_array_end = .;
    __fini_array_start = .; KEEP(*(.fini_array*)) __fini_array_end = .;
  } >FLASH
  _sidata = LOADADDR(.data);
  .data : { . = ALIGN(8); _sdata = .; *(.data*) . = ALIGN(8); _edata = .; } >RAM AT>FLASH
  _image_end = LOADADDR(.data) + SIZEOF(.data);
  .bss (NOLOAD) : { . = ALIGN(4); _sbss = .; __bss_start__ = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; __bss_end__ = .; } >RAM
  ._stack (NOLOAD) : { . = ALIGN(8); end = .; _end = .; . = . + _Min_Stack_Size; . = ALIGN(8); } >RAM
  .keep (NOLOAD) : { *(.keep*) } >KEEP
  /DISCARD/ : { *(.comment) }
}
