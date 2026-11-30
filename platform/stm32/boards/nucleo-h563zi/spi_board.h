#pragma once

// SPI1 on the NUCLEO-H563ZI (platform/stm32/boards/spi1.hpp): PA5 SCK,
// PG9 MISO, PB5 MOSI on the Arduino header (the bench's SD card).
#include "board_config.h"
#include "platform/stm32/families/stm32h5/spi_dma.h"
#include "platform/stm32/machine_check/exclude.h"

namespace board {


  using SpiBackend = tasuki::platform::stm32h5::SpiBus;
  using SpiCritical = tasuki::platform::stm32h5::BusCritical;
  using Spi1DmaEngine = tasuki::platform::stm32h5::Spi1Dma;

  // GPDMA staging for SPI1 (SRAM is DMA-accessible on the H5).
  inline Spi1DmaEngine::Buffers spi1_dma_storage TASUKI_MACHINE_CHECK_EXCLUDE;

  inline void PrepareSpi1Miso(GPIO_InitTypeDef gpio) {
    gpio.Pin = GPIO_PIN_9;
    HAL_GPIO_Init(GPIOG, &gpio);
  }


}  // namespace board
