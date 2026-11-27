#include "board_config.h"

namespace board {

  void SetLed(std::size_t index, bool on) {
    (void)index;  // LD2 only; the board command checks the range.
    HAL_GPIO_WritePin(LD2_GPIO_Port, LD2_Pin,
                      on ? GPIO_PIN_SET : GPIO_PIN_RESET);
  }

  void ToggleLed(std::size_t index) {
    (void)index;
    HAL_GPIO_TogglePin(LD2_GPIO_Port, LD2_Pin);
  }

  bool ReadButton() {
    return HAL_GPIO_ReadPin(BTN1_GPIO_Port, BTN1_Pin) == GPIO_PIN_SET;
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
