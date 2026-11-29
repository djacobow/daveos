#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "main.h"
#include "platform/stm32/families/stm32g0/platform.h"
#include "target.hpp"

extern "C" UART_HandleTypeDef huart2;

// NUCLEO-G0B1RE (Cortex-M0+, 144 KiB RAM): UART console only. No USB
// connector, Ethernet, SD, health or bootloader support. Build-validated
// only.
namespace board {


  using Platform = tasuki::platform::stm32g0::Platform;
  inline constexpr const char* kName = "STM32G0B1";
  // The console USART (platform/stm32/console/uart.cpp): CubeMX's handle,
  // its interrupt (shared with LPUART2 on the G0B1) and its TX DMA channel.
  inline constexpr UART_HandleTypeDef* kConsoleUart = &huart2;
  inline constexpr auto kConsoleUartIrq = USART2_LPUART2_IRQn;
  inline constexpr auto kDmaIrq = DMA1_Channel1_IRQn;
  inline constexpr std::size_t kTxCapacity = 4096;
  extern std::array<std::uint8_t, 2 * kTxCapacity> tx_storage;
  // Start an asynchronous transfer from DMA-accessible, caller-owned storage.
  bool StartTransmit(const std::uint8_t* bytes, std::size_t size);
  std::uint32_t TimerClock();
  // One user LED (LD4) for `board led` (board.yaml).
  inline constexpr std::size_t kLedCount = target::kLedCount;
  // LED indices are zero-based and must be less than kLedCount.
  void SetLed(std::size_t index, bool on);
  void ToggleLed(std::size_t index);
  // Raw button level: true means high, without polarity interpretation.
  bool ReadButton();


}  // namespace board
