#pragma once

// NUCLEO-H755ZI-Q I2C4 on PF14 SCL / PF15 SDA (AF4), the NCA9555 fixture in
// docs/design/io.md. I2C4 sits in the D3 domain with its own kernel-clock
// selection; it uses the same 64 MHz HSI and TIMINGR as I2C1, so 80 kHz.
// Board-owned traits for tasuki::platform::stm32::I2cController (decision
// D1); named by the H755 board description through `headers:`.
#include <cstdint>

#include "i2c_board.h"

namespace board::io {


  // Not named I2C4: CMSIS defines I2C4 as a macro.
  struct I2C4Traits {
    using Backend = board::I2cBackend;
    using Critical = board::I2cCritical;
    using RecoveryPins = board::I2cRecoveryPins;

    static constexpr const char* kName = "I2C4";
    static constexpr IRQn_Type kEventIrq = I2C4_EV_IRQn;
    static constexpr IRQn_Type kErrorIrq = I2C4_ER_IRQn;
    // HSI 64 MHz, PRESC=15: identical timing to I2C1 (below 91 kHz SCL).
    static constexpr std::uint32_t kTiming = 0xf0421317;
    static constexpr std::uint32_t kRateHz = 80000;
    static constexpr std::uint32_t kPins = GPIO_PIN_14 | GPIO_PIN_15;

    static I2C_TypeDef* Peripheral() { return I2C4; }

    static RecoveryPins MakeRecoveryPins() {
      return board::I2cRecoveryPins{{GPIOF, GPIO_PIN_14}, {GPIOF, GPIO_PIN_15}};
    }

    static tasuki::hal::Status Prepare() {
      __HAL_RCC_GPIOF_CLK_ENABLE();
      __HAL_RCC_I2C4_CONFIG(RCC_I2C4CLKSOURCE_HSI);
      __HAL_RCC_I2C4_CLK_ENABLE();
      GPIO_InitTypeDef gpio{};
      gpio.Pin = kPins;
      gpio.Mode = GPIO_MODE_AF_OD;
      gpio.Pull = GPIO_NOPULL;
      gpio.Speed = GPIO_SPEED_FREQ_LOW;
      gpio.Alternate = GPIO_AF4_I2C4;
      HAL_GPIO_Init(GPIOF, &gpio);
      return tasuki::hal::Status::ok;
    }

    static void Reset() {
      __HAL_RCC_I2C4_FORCE_RESET();
      __DSB();
      __HAL_RCC_I2C4_RELEASE_RESET();
      __DSB();
    }

    static bool Idle() { return (GPIOF->IDR & kPins) == kPins; }
  };


}  // namespace board::io
