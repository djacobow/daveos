#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "main.h"
#include "platform/stm32h5/platform.h"
#include "target.hpp"

// NUCLEO-H533RE (272 KiB RAM): USB CDC console and I2C1 so far. No UART
// console, SD, health or bootloader support yet (the chip has no Ethernet).
namespace board {


  using Platform = daveos::platform::stm32h5::Platform;
  inline constexpr const char* kName = "STM32H533";
  // One user LED (LD2) for `board led` (targets/boards).
  inline constexpr std::size_t kLedCount = target::kLedCount;
  // USB CDC output: two buffers of this size. The board.io.yaml `usb` node
  // declares the same `tx_buffer`, which the generated code checks.
  inline constexpr std::size_t kUsbTxCapacity = 4096;
  // I2C1 on PB6 SCL / PB7 SDA (AF4), the SSD1306 fixture.
  inline constexpr std::uint16_t kI2c1SclPin = GPIO_PIN_6;
  inline constexpr std::uint16_t kI2c1SdaPin = GPIO_PIN_7;
  std::uint32_t TimerClock();
  // LED indices are zero-based and must be less than kLedCount.
  void SetLed(std::size_t index, bool on);
  void ToggleLed(std::size_t index);
  // Raw button level: true means high, without polarity interpretation.
  bool ReadButton();


}  // namespace board
