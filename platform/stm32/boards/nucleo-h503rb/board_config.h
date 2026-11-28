#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "main.h"
#include "platform/stm32/families/stm32h5/crc32.h"
#include "platform/stm32/families/stm32h5/platform.h"
#include "platform/stm32/families/stm32h5/reliability.h"
#include "target.hpp"

extern "C" UART_HandleTypeDef huart3;

// NUCLEO-H503RB (32 KiB RAM): UART and USB CDC consoles, I2C1 and health
// (IWDG, retained faults, hardware CRC). No Ethernet, SD or bootloader.
namespace board {


  using Platform = daveos::platform::stm32h5::Platform;
  // Health hardware (platform/stm32/boards/health.hpp), shared with the H563.
  namespace reliability = daveos::platform::stm32h5;
  inline constexpr const char* kName = "STM32H503";
  // The console USART on the ST-LINK virtual COM port
  // (platform/stm32/console/uart.cpp): CubeMX's handle, its interrupt and its
  // GPDMA1 channel 0 transmit interrupt, as on the H563.
  inline constexpr UART_HandleTypeDef* kConsoleUart = &huart3;
  inline constexpr auto kConsoleUartIrq = USART3_IRQn;
  inline constexpr auto kDmaIrq = GPDMA1_Channel0_IRQn;
  // 1 KiB output buffers, like USB: 4 KiB ones overflow the 32 KiB of RAM
  // with both consoles.
  inline constexpr std::size_t kTxCapacity = 1024;
  extern std::array<std::uint8_t, 2 * kTxCapacity> tx_storage;
  // Start an asynchronous transfer from DMA-accessible, caller-owned storage.
  bool StartTransmit(const std::uint8_t* bytes, std::size_t size);
  // One user LED (LD2) for `board led` (board.yaml).
  inline constexpr std::size_t kLedCount = target::kLedCount;
  // USB CDC output: two buffers of this size. The board.io.yaml `usb` node
  // declares the same `tx_buffer`, which the generated code checks.
  inline constexpr std::size_t kUsbTxCapacity = 1024;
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
