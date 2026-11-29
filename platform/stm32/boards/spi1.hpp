#pragma once

// Nucleo SPI1 on the Arduino header: PA5 SCK and PB5 MOSI (AF5, pulled up),
// MISO from the board's spi_board.h (PG9 on NUCLEO-H563ZI, PA6 on
// NUCLEO-H755ZI-Q). Board-owned traits for
// tasuki::platform::stm32::SpiController (pin mux and clocks stay in board
// code, decision D1). The kernel clock is CKPER from HSI (64 MHz), so the
// slowest rate, /256, is 250 kHz: low enough for SD card startup.
#include <cstdint>

#include "spi_board.h"

namespace board::io {


  // Not named SPI1: CMSIS defines SPI1 as a macro.
  struct SPI1Traits {
    using Backend = board::SpiBackend;
    using Critical = board::SpiCritical;
    using Dma = board::Spi1DmaEngine;

    static constexpr const char* kName = "SPI1";
    static constexpr IRQn_Type kIrq = SPI1_IRQn;
    static constexpr std::uint32_t kKernelHz = HSI_VALUE;

    static SPI_TypeDef* Peripheral() { return SPI1; }

    static Dma::Buffers& DmaBuffers() { return board::spi1_dma_storage; }

    static tasuki::hal::Status Prepare() {
      __HAL_RCC_GPIOA_CLK_ENABLE();
      __HAL_RCC_GPIOB_CLK_ENABLE();
#if defined(GPIOG)
      __HAL_RCC_GPIOG_CLK_ENABLE();
#endif
      __HAL_RCC_CLKP_CONFIG(RCC_CLKPSOURCE_HSI);
      __HAL_RCC_SPI1_CONFIG(RCC_SPI1CLKSOURCE_CLKP);
      __HAL_RCC_SPI1_CLK_ENABLE();
      GPIO_InitTypeDef gpio{};
      gpio.Mode = GPIO_MODE_AF_PP;
      gpio.Pull = GPIO_PULLUP;
      gpio.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
      gpio.Alternate = GPIO_AF5_SPI1;
      gpio.Pin = GPIO_PIN_5;
      HAL_GPIO_Init(GPIOA, &gpio);
      HAL_GPIO_Init(GPIOB, &gpio);
      board::PrepareSpi1Miso(gpio);
      return tasuki::hal::Status::ok;
    }

    static void Reset() {
      __HAL_RCC_SPI1_FORCE_RESET();
      __DSB();
      __HAL_RCC_SPI1_RELEASE_RESET();
      __DSB();
    }
  };


}  // namespace board::io
