#pragma once

// clang-format off
/* daveos-io-binding/1
# STM32H503RB (LQFP64, as on NUCLEO-H503RB). Pin and instance names only:
# alternate-function and clock selection stay in board code (decision D1).
# Instances follow the CMSIS device header (stm32h503xx.h).
# UNVERIFIED: the pin list assumes PA0-PA15, PB0-PB15, PC0-PC15, PD2 and
# PH0-PH1. Check it against the datasheet pinout before relying on it to
# reject a pin.
compatible: st/stm32h503rb
description: STM32H503RB microcontroller pins and peripheral instances.
# Named lines are io::gpio::Line handles from the generated Gpio member.
driver:
  type: daveos::platform::stm32::Gpio
  header: platform/stm32/gpio.hpp
  init: "{}"
resources:
  pins: [PA0-PA15, PB0-PB15, PC0-PC15, PD2, PH0-PH1]
  instances: [I2C1, I2C2, I3C1, I3C2, SPI1, SPI2, SPI3, USART1, USART2, USART3, LPUART1, USB_DRD_FS, FDCAN1]
provides:
  gpio:
    interface: gpio
    names: [PA0-PA15, PB0-PB15, PC0-PC15, PD2, PH0-PH1]
    capabilities: {line: immediate, switchable: true, open_drain: true, readback: true, glitch_free: true}
*/
// clang-format on

// The H503 shares the H5 platform (platform/stm32h5/platform.h); this header
// only carries its IO binding.
#include "platform/stm32h5/platform.h"
