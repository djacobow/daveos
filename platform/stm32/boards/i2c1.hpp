#pragma once

// Nucleo I2C1 on port B, AF4 open-drain, no internal pull-ups. The board's
// board_config.h names the pins: PB8 SCL / PB9 SDA (Arduino header) on
// NUCLEO-H563ZI and NUCLEO-H755ZI-Q, PB6 SCL / PB7 SDA on NUCLEO-H503RB.
// Board-owned traits for tasuki::platform::stm32::I2cController (pin-mux and
// clocks stay in board code, decision D1); named by IO descriptions through
// `headers:`.
#include <cstdint>

#include "i2c_board.h"

namespace board::io {


  // Not named I2C1: CMSIS defines I2C1 as a macro.
  struct I2C1Traits {
    using Backend = board::I2cBackend;
    using Critical = board::I2cCritical;
    using RecoveryPins = board::I2cRecoveryPins;

    static constexpr const char* kName = "I2C1";
    static constexpr IRQn_Type kEventIrq = I2C1_EV_IRQn;
    static constexpr IRQn_Type kErrorIrq = I2C1_ER_IRQn;
    // HSI 64 MHz, PRESC=15: 250 ns timing ticks. SCL low=6 us, high=5 us,
    // setup=1.25 us, hold=0.5 us; analog filter enabled. Synchronization,
    // filter and rise time further reduce SCL below 91 kHz.
    static constexpr std::uint32_t kTiming = 0xf0421317;
    static constexpr std::uint32_t kRateHz = 80000;
    static constexpr std::uint32_t kPins =
        board::kI2c1SclPin | board::kI2c1SdaPin;

    static I2C_TypeDef* Peripheral() { return I2C1; }

    static RecoveryPins MakeRecoveryPins() {
      return board::I2cRecoveryPins{{GPIOB, board::kI2c1SclPin},
                                    {GPIOB, board::kI2c1SdaPin}};
    }

    static tasuki::hal::Status Prepare() {
      __HAL_RCC_GPIOB_CLK_ENABLE();
      __HAL_RCC_I2C1_CONFIG(RCC_I2C1CLKSOURCE_HSI);
      __HAL_RCC_I2C1_CLK_ENABLE();
      GPIO_InitTypeDef gpio{};
      gpio.Pin = kPins;
      gpio.Mode = GPIO_MODE_AF_OD;
      gpio.Pull = GPIO_NOPULL;
      gpio.Speed = GPIO_SPEED_FREQ_LOW;
      gpio.Alternate = GPIO_AF4_I2C1;
      HAL_GPIO_Init(GPIOB, &gpio);
      return tasuki::hal::Status::ok;
    }

    static void Reset() {
      __HAL_RCC_I2C1_FORCE_RESET();
      __DSB();
      __HAL_RCC_I2C1_RELEASE_RESET();
      __DSB();
    }

    static bool Idle() { return (GPIOB->IDR & kPins) == kPins; }
  };


}  // namespace board::io
