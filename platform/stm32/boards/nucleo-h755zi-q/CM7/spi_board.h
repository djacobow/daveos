#pragma once

// SPI1 on the NUCLEO-H755ZI-Q (platform/stm32/boards/spi1.hpp): PA5 SCK,
// PA6 MISO, PB5 MOSI on the Arduino header (the bench's SD card).
#include "board_config.h"
#include "platform/stm32/families/stm32h7/spi_dma.h"

namespace board {


  using SpiBackend = tasuki::platform::stm32h7::SpiBus;
  using SpiCritical = tasuki::platform::stm32h7::BusCritical;
  using Spi1DmaEngine = tasuki::platform::stm32h7::Spi1Dma;

  // DMA staging in AXI SRAM (DMA1 cannot reach DTCM); written before use, so
  // NOLOAD is intentional.
  alignas(32) inline Spi1DmaEngine::Buffers spi1_dma_storage
      __attribute__((section(".dma_tx")));

  inline void PrepareSpi1Miso(GPIO_InitTypeDef gpio) {
    gpio.Pin = GPIO_PIN_6;
    HAL_GPIO_Init(GPIOA, &gpio);
  }


}  // namespace board
