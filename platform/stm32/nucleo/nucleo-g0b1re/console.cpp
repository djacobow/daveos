#include "board_config.h"

namespace board {
  namespace {
    // Pins from the board description (target.hpp); CubeMX's main.c sets them
    // up with its own macros, which must agree. One LED: the board command
    // checks the range, so index 0 is the only one.
    constexpr std::array<std::uint16_t, kLedCount> kLedPins{TARGET_LED_PINS};
    const std::array<GPIO_TypeDef*, kLedCount> kLedPorts{TARGET_LED_PORTS};
    static_assert(kLedCount == 1 && kLedPins[0] == LD4_Pin &&
                  TARGET_BUTTON_PIN == BTN1_Pin);
    static_assert(target::kLedsActiveHigh, "SetLed assumes an active-high LED");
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

  // DMA1 reaches all SRAM; no cache on the M0+.
  alignas(4) std::array<std::uint8_t, 2 * kTxCapacity> tx_storage{};

  bool StartTransmit(const std::uint8_t* bytes, std::size_t size) {
    return HAL_UART_Transmit_DMA(kConsoleUart, bytes,
                                 static_cast<std::uint16_t>(size)) == HAL_OK;
  }

  // One APB: timers run at PCLK, or twice PCLK when APB is divided.
  std::uint32_t TimerClock() {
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
