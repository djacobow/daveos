#include "board_config.h"
#include "platform/stm32/machine_check/exclude.h"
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
      TASUKI_MACHINE_CHECK_EXCLUDE{};

  bool StartTransmit(const std::uint8_t* bytes, std::size_t size) {
    __DSB();
    if (HAL_UART_Transmit_DMA(&huart3, bytes,
                              static_cast<std::uint16_t>(size)) != HAL_OK) {
      return false;
    }
    // Leave HAL's half-transfer interrupt enabled. Rewriting the live DMA
    // control register can race hardware clearing EN at completion and
    // accidentally restart an exhausted transfer (GPDMA user-setting error).
    return true;
  }

  std::uint32_t TimerClock() {
    __HAL_RCC_TIMCLKPRESCALER(RCC_TIMPRES_DEACTIVATED);
    RCC_ClkInitTypeDef clocks{};
    std::uint32_t latency;
    HAL_RCC_GetClockConfig(&clocks, &latency);
    auto hz = HAL_RCC_GetPCLK1Freq();
    if (clocks.APB1CLKDivider != RCC_HCLK_DIV1) {
      hz *= 2;
    }
    return hz;
  }
}  // namespace board
