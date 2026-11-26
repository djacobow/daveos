#pragma once

// Compile-time STM32 GPIO pins in open-drain mode (H5 and H7 CMSIS/HAL; the
// device header must be included first). Hot-path helpers for bit-banged
// buses: single register accesses, no waiting, ISR-safe after prepare().
#include <cstdint>

#include "hal/status.h"

namespace daveos::platform::stm32 {


  // Port letter and pin index, as an IO description names them (PB8 ->
  // OpenDrainPin<'B', 8>). prepare() is task-context only.
  template <char Port, unsigned Index>
  struct OpenDrainPin {
    static_assert(Index < 16);
    static constexpr std::uint32_t kMask = 1u << Index;

    static GPIO_TypeDef* Registers() {
      if constexpr (Port == 'A') {
        return GPIOA;
      } else if constexpr (Port == 'B') {
        return GPIOB;
      } else if constexpr (Port == 'C') {
        return GPIOC;
      } else if constexpr (Port == 'D') {
        return GPIOD;
      } else if constexpr (Port == 'E') {
        return GPIOE;
      } else if constexpr (Port == 'F') {
        return GPIOF;
      } else if constexpr (Port == 'G') {
        return GPIOG;
      } else if constexpr (Port == 'H') {
        return GPIOH;
      } else {
        static_assert(Port >= 'A' && Port <= 'H', "unsupported GPIO port");
        return nullptr;
      }
    }

    static void EnableClock() {
      if constexpr (Port == 'A') {
        __HAL_RCC_GPIOA_CLK_ENABLE();
      } else if constexpr (Port == 'B') {
        __HAL_RCC_GPIOB_CLK_ENABLE();
      } else if constexpr (Port == 'C') {
        __HAL_RCC_GPIOC_CLK_ENABLE();
      } else if constexpr (Port == 'D') {
        __HAL_RCC_GPIOD_CLK_ENABLE();
      } else if constexpr (Port == 'E') {
        __HAL_RCC_GPIOE_CLK_ENABLE();
      } else if constexpr (Port == 'F') {
        __HAL_RCC_GPIOF_CLK_ENABLE();
      } else if constexpr (Port == 'G') {
        __HAL_RCC_GPIOG_CLK_ENABLE();
      } else if constexpr (Port == 'H') {
        __HAL_RCC_GPIOH_CLK_ENABLE();
      }
    }

    // Released (high through the pull-up), then open-drain output.
    static void Prepare() {
      EnableClock();
      Drive(true);
      GPIO_InitTypeDef gpio{};
      gpio.Pin = kMask;
      gpio.Mode = GPIO_MODE_OUTPUT_OD;
      gpio.Pull = GPIO_NOPULL;
      gpio.Speed = GPIO_SPEED_FREQ_LOW;
      HAL_GPIO_Init(Registers(), &gpio);
    }

    // true releases the line; false drives it low. Never drives high.
    static void Drive(bool release) {
      Registers()->BSRR = release ? kMask : kMask << 16;
    }

    static bool High() { return (Registers()->IDR & kMask) != 0; }
  };

  // The Lines contract of hal::i2c::BitBang over two open-drain pins.
  template <typename Scl, typename Sda>
  struct OpenDrainLines {
    hal::Status prepare() {
      Scl::Prepare();
      Sda::Prepare();
      return hal::Status::ok;
    }

    void disable() {
      Scl::Drive(true);
      Sda::Drive(true);
    }

    const void* identity() const { return this; }

    void scl(bool release) { Scl::Drive(release); }

    void sda(bool release) { Sda::Drive(release); }

    bool scl_high() const { return Scl::High(); }

    bool sda_high() const { return Sda::High(); }
  };


}  // namespace daveos::platform::stm32
