#pragma once

#include <array>

#include "main.h"
#include "platform/stm32/families/stm32h7/crc32.h"
#include "platform/stm32/families/stm32h7/flash.h"
#include "platform/stm32/families/stm32h7/platform.h"
#include "platform/stm32/families/stm32h7/reliability.h"
#include "target.hpp"

extern "C" UART_HandleTypeDef huart3;

namespace board {


  namespace reliability = daveos::platform::stm32h7;

  using Platform = daveos::platform::stm32h7::Platform;
  inline constexpr const char* kName = "STM32H755 M7";
  inline constexpr auto kDmaIrq = DMA1_Stream0_IRQn;
  // The console USART (platform/stm32/console/uart.cpp): CubeMX's handle
  // and its interrupt.
  inline constexpr UART_HandleTypeDef* kConsoleUart = &huart3;
  inline constexpr auto kConsoleUartIrq = USART3_IRQn;
  // Allow a 16-line maximum-length burst plus echo and log replies.
  inline constexpr std::size_t kTxCapacity = 8192;
  extern std::array<std::uint8_t, 2 * kTxCapacity> tx_storage;
  // Start an asynchronous transfer from DMA-accessible, caller-owned storage.
  bool StartTransmit(const std::uint8_t* bytes, std::size_t size);
  std::uint32_t TimerClock();
  // LEDs for `board led` (board.yaml); indices are zero-based.
  inline constexpr std::size_t kLedCount = target::kLedCount;
  // USB CDC output: two buffers of this size; matches the board.io.yaml
  // `usb` node's tx_buffer (checked by the generated code).
  inline constexpr std::size_t kUsbTxCapacity = 4096;
  // I2C1 on PB8 SCL / PB9 SDA (Arduino header).
  inline constexpr std::uint16_t kI2c1SclPin = GPIO_PIN_8;
  inline constexpr std::uint16_t kI2c1SdaPin = GPIO_PIN_9;
  void SetLed(std::size_t index, bool on);
  void ToggleLed(std::size_t index);
  // Raw button level: true means high, without polarity interpretation.
  bool ReadButton();


}  // namespace board
