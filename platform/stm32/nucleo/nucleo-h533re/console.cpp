#include "board_config.h"

namespace board {
  namespace {
    // Pins from the board description (target.hpp); CubeMX's main.c sets them
    // up with its own macros, which must agree. One LED: the board command
    // checks the range, so index 0 is the only one.
    constexpr std::array<std::uint16_t, kLedCount> kLedPins{TARGET_LED_PINS};
    const std::array<GPIO_TypeDef*, kLedCount> kLedPorts{TARGET_LED_PORTS};
    static_assert(kLedCount == 1 && kLedPins[0] == LD2_Pin &&
                  TARGET_BUTTON_PIN == BTN1_Pin);
    static_assert(target::kLedsActiveHigh && target::kButtonActiveHigh,
                  "SetLed and ReadButton assume active-high LEDs and button");
  }  // namespace

  void SetLed(std::size_t index, bool on) {
    (void)index;
    HAL_GPIO_WritePin(kLedPorts[0], kLedPins[0],
                      on ? GPIO_PIN_SET : GPIO_PIN_RESET);
  }

  void ToggleLed(std::size_t index) {
    (void)index;
    HAL_GPIO_TogglePin(kLedPorts[0], kLedPins[0]);
  }

  bool ReadButton() {
    return HAL_GPIO_ReadPin(TARGET_BUTTON_PORT, TARGET_BUTTON_PIN) ==
           GPIO_PIN_SET;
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
