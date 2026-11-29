#pragma once

// Compile-time STM32 GPIO pins in open-drain mode (H5 and H7 CMSIS/HAL; the
// device header must be included first). Hot-path helpers for bit-banged
// buses: single register accesses, no waiting, ISR-safe after prepare().
#include <cstdint>

#include "hal/status.h"
#include "io/gpio.hpp"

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
#if defined(GPIOE)
      } else if constexpr (Port == 'E') {
        return GPIOE;
#endif
#if defined(GPIOF)
      } else if constexpr (Port == 'F') {
        return GPIOF;
#endif
#if defined(GPIOG)
      } else if constexpr (Port == 'G') {
        return GPIOG;
#endif
#if defined(GPIOH)
      } else if constexpr (Port == 'H') {
        return GPIOH;
#endif
      } else {
        // Ports beyond A-H, and E-H on devices without them (the H503 has
        // no E-G, the G0B1 no E or G-H).
        static_assert(Port == 'A', "unsupported GPIO port on this device");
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
#if defined(GPIOE)
      } else if constexpr (Port == 'E') {
        __HAL_RCC_GPIOE_CLK_ENABLE();
#endif
#if defined(GPIOF)
      } else if constexpr (Port == 'F') {
        __HAL_RCC_GPIOF_CLK_ENABLE();
#endif
#if defined(GPIOG)
      } else if constexpr (Port == 'G') {
        __HAL_RCC_GPIOG_CLK_ENABLE();
#endif
#if defined(GPIOH)
      } else if constexpr (Port == 'H') {
        __HAL_RCC_GPIOH_CLK_ENABLE();
#endif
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

  // Enable a GPIO port's clock from its register block, for pins chosen at
  // run time (an SPI device's chip select). Task context.
  inline void EnablePortClock(GPIO_TypeDef* port) {
    if (port == GPIOA) {
      __HAL_RCC_GPIOA_CLK_ENABLE();
    } else if (port == GPIOB) {
      __HAL_RCC_GPIOB_CLK_ENABLE();
    } else if (port == GPIOC) {
      __HAL_RCC_GPIOC_CLK_ENABLE();
    } else if (port == GPIOD) {
      __HAL_RCC_GPIOD_CLK_ENABLE();
#if defined(GPIOE)
    } else if (port == GPIOE) {
      __HAL_RCC_GPIOE_CLK_ENABLE();
#endif
#if defined(GPIOF)
    } else if (port == GPIOF) {
      __HAL_RCC_GPIOF_CLK_ENABLE();
#endif
#if defined(GPIOG)
    } else if (port == GPIOG) {
      __HAL_RCC_GPIOG_CLK_ENABLE();
#endif
#if defined(GPIOH)
    } else if (port == GPIOH) {
      __HAL_RCC_GPIOH_CLK_ENABLE();
#endif
    }
  }

  // A push-pull output at full speed, set to `level` before it is driven (so
  // a chip select starts deasserted). Task context.
  inline void ConfigureOutput(GPIO_TypeDef* port, std::uint16_t mask,
                              bool level) {
    EnablePortClock(port);
    port->BSRR = level ? mask : std::uint32_t{mask} << 16;
    GPIO_InitTypeDef gpio{};
    gpio.Pin = mask;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
    HAL_GPIO_Init(port, &gpio);
  }

  // io::gpio::Line for one pin: BSRR/IDR accesses (ISR-safe), and a
  // task-context configure() through the HAL.
  template <char Port, unsigned Index>
  struct PinLine {
    using Pin = OpenDrainPin<Port, Index>;

    // Enables the port clock first: a level set before configure() (as a
    // signal's start level is, so the pin never glitches) must reach the
    // output register even on a port nothing has clocked yet; writes to an
    // unclocked port are silently dropped.
    static void Set(io::gpio::Level level) {
      Pin::EnableClock();
      Pin::Registers()->BSRR =
          level == io::gpio::Level::high ? Pin::kMask : Pin::kMask << 16;
    }

    static io::gpio::Level Get() {
      return Pin::High() ? io::gpio::Level::high : io::gpio::Level::low;
    }

    static hal::Status Configure(io::gpio::Mode mode) {
      Pin::EnableClock();
      GPIO_InitTypeDef gpio{};
      gpio.Pin = Pin::kMask;
      gpio.Speed = GPIO_SPEED_FREQ_LOW;
      switch (mode) {
        case io::gpio::Mode::input:
          gpio.Mode = GPIO_MODE_INPUT;
          gpio.Pull = GPIO_NOPULL;
          break;
        case io::gpio::Mode::pull_up:
          gpio.Mode = GPIO_MODE_INPUT;
          gpio.Pull = GPIO_PULLUP;
          break;
        case io::gpio::Mode::pull_down:
          gpio.Mode = GPIO_MODE_INPUT;
          gpio.Pull = GPIO_PULLDOWN;
          break;
        case io::gpio::Mode::output:
          gpio.Mode = GPIO_MODE_OUTPUT_PP;
          gpio.Pull = GPIO_NOPULL;
          break;
        case io::gpio::Mode::open_drain:
          gpio.Mode = GPIO_MODE_OUTPUT_OD;
          gpio.Pull = GPIO_NOPULL;
          break;
      }
      HAL_GPIO_Init(Pin::Registers(), &gpio);
      return hal::Status::ok;
    }

    static constexpr io::gpio::Line::Operations kOperations{Set, Get,
                                                            Configure};
  };

  // The MCU's named lines as a generated provider (bindings st/stm32h563zi
  // and st/stm32h755zi): io::gpio::Line handles by pin, created at compile
  // time. No state, no lifecycle hooks.
  struct Gpio {
    template <char Port, unsigned Index>
    static io::gpio::Line line() {
      return io::gpio::Line{&PinLine<Port, Index>::kOperations};
    }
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
