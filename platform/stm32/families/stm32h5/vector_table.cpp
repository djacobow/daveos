#include <cstdint>

#include "platform/stm32/families/stm32h5/device.h"

// The image's own vector table, from the startup file. A standalone image,
// either A/B slot and the bootloader each find theirs this way.
extern "C" const std::uint32_t g_pfnVectors[];

// Called from the board's generated SystemInit in place of CubeMX's
// `SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;` (platform/stm32/boards/
// meson.build patches that one line at build time). It runs before .data and
// .bss are set up, so it touches neither, and it is built without PIC there:
// a GOT load would read RAM that is not initialized yet.
extern "C" void tasuki_set_vector_table() {
  SCB->VTOR = reinterpret_cast<std::uintptr_t>(g_pfnVectors);
}
