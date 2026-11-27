#include "board_config.h"
extern "C" UART_HandleTypeDef huart3;

namespace board {
  namespace {
    // Pins from the board description (target.hpp); CubeMX's main.c sets them
    // up with its own macros, which must agree.
    constexpr std::array<std::uint16_t, kLedCount> kLedPins{TARGET_LED_PINS};
    const std::array<GPIO_TypeDef*, kLedCount> kLedPorts{TARGET_LED_PORTS};
    static_assert(kLedPins[0] == LD1_Pin && kLedPins[1] == LD2_Pin &&
                  kLedPins[2] == LD3_Pin && TARGET_BUTTON_PIN == BTN1_Pin);
    static_assert(target::kLedsActiveHigh && target::kButtonActiveHigh,
                  "SetLed and ReadButton assume active-high LEDs and button");
  }  // namespace

  void SetLed(std::size_t index, bool on) {
    HAL_GPIO_WritePin(kLedPorts[index], kLedPins[index],
                      on ? GPIO_PIN_SET : GPIO_PIN_RESET);
  }

  void ToggleLed(std::size_t index) {
    HAL_GPIO_TogglePin(kLedPorts[index], kLedPins[index]);
  }

  bool ReadButton() {
    return HAL_GPIO_ReadPin(TARGET_BUTTON_PORT, TARGET_BUTTON_PIN) ==
           GPIO_PIN_SET;
  }

  // H7 requires AXI SRAM; H5's normal SRAM is GPDMA-accessible (no D-cache).
  alignas(32) std::array<std::uint8_t, 2 * kTxCapacity> tx_storage
      __attribute__((section(".dma_tx")));

  bool StartTransmit(const std::uint8_t* bytes, std::size_t size) {
    if (SCB->CCR & SCB_CCR_DC_Msk) {
      auto begin =
          reinterpret_cast<std::uintptr_t>(bytes) & ~std::uintptr_t{31};
      auto end = (reinterpret_cast<std::uintptr_t>(bytes) + size + 31) &
                 ~std::uintptr_t{31};
      SCB_CleanDCache_by_Addr(reinterpret_cast<std::uint32_t*>(begin),
                              static_cast<std::int32_t>(end - begin));
    }
    __DSB();
    if (HAL_UART_Transmit_DMA(&huart3, bytes,
                              static_cast<std::uint16_t>(size)) != HAL_OK) {
      return false;
    }
    // Keep HAL's half-transfer handling, as on H5. Do not rewrite the
    // active DMA control register merely to suppress that notification.
    return true;
  }

  std::uint32_t TimerClock() {
    __HAL_RCC_TIMCLKPRESCALER(RCC_TIMPRES_DESACTIVATED);
    RCC_ClkInitTypeDef clocks{};
    std::uint32_t latency;
    HAL_RCC_GetClockConfig(&clocks, &latency);
    auto hz = HAL_RCC_GetPCLK1Freq();
    if (clocks.APB1CLKDivider != RCC_APB1_DIV1) {
      hz *= 2;
    }
    return hz;
  }
}  // namespace board
