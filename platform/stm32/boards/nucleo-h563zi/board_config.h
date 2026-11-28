#pragma once

#include <array>

#include "main.h"
#include "platform/stm32/families/stm32h5/crc32.h"
#include "platform/stm32/families/stm32h5/platform.h"
#include "platform/stm32/families/stm32h5/reliability.h"
#include "target.hpp"

extern "C" UART_HandleTypeDef huart3;

namespace board {


  namespace reliability = daveos::platform::stm32h5;

  using Platform = daveos::platform::stm32h5::Platform;
  inline constexpr const char* kName = "STM32H563";
  inline constexpr auto kDmaIrq = GPDMA1_Channel0_IRQn;
  // The console USART (platform/stm32/console/uart.cpp): CubeMX's handle
  // and its interrupt.
  inline constexpr UART_HandleTypeDef* kConsoleUart = &huart3;
  inline constexpr auto kConsoleUartIrq = USART3_IRQn;
  inline constexpr std::size_t kTxCapacity = 4096;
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
