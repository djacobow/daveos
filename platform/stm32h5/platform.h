#pragma once

// clang-format off
/* daveos-io-binding/1
# STM32H563ZI (LQFP144, as on NUCLEO-H563ZI). Pin and instance names only:
# alternate-function and clock selection stay in board code (decision D1).
# UNVERIFIED: the U(S)ART and USB instance names follow CMSIS for the
# family; the pin list assumes ports A-G complete plus PH0-PH1 (114 I/Os).
# Check it against the datasheet pinout before relying on it to reject a pin.
compatible: st/stm32h563zi
description: STM32H563ZI microcontroller pins and peripheral instances.
# Named lines are io::gpio::Line handles from the generated Gpio member.
driver:
  type: daveos::platform::stm32::Gpio
  header: platform/stm32/gpio.hpp
  init: "{}"
resources:
  pins: [PA0-PA15, PB0-PB15, PC0-PC15, PD0-PD15, PE0-PE15, PF0-PF15, PG0-PG15, PH0-PH1]
  instances: [I2C1, I2C2, I2C3, I2C4, SPI1, SPI2, SPI3, SPI4, SPI5, SPI6,
              USART1, USART2, USART3, UART4, UART5, USART6, UART7, UART8, UART9, USART10, USART11, UART12, LPUART1, USB_DRD_FS, ETH]
provides:
  gpio:
    interface: gpio
    names: [PA0-PA15, PB0-PB15, PC0-PC15, PD0-PD15, PE0-PE15, PF0-PF15, PG0-PG15, PH0-PH1]
    capabilities: {line: immediate, switchable: true, open_drain: true, readback: true, glitch_free: true}
*/
// clang-format on

#include "platform/detail/stm32_tim2.hpp"

namespace daveos::platform::stm32h5 {


  // Single-core TIM2 adapter; see detail::Stm32Tim2 for the peripheral
  // contract.
  class Platform final : public detail::Stm32Tim2<Platform> {};


}  // namespace daveos::platform::stm32h5
