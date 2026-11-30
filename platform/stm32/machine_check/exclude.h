#pragma once

// Machine-check scratch and DMA staging, written before first use. The H5
// linker places this alongside Ethernet DMA before the first byte of checked
// application RAM.
#define TASUKI_MACHINE_CHECK_EXCLUDE \
  __attribute__((section(".machine_check_exclude")))
