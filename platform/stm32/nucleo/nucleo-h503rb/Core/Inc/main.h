/* NUCLEO-H503RB board pins used by DaveOS (UM3121 / CubeH5 board examples). */
#ifndef __MAIN_H
#define __MAIN_H

#ifdef __cplusplus
extern "C" {
#endif

#include "stm32h5xx_hal.h"

void Error_Handler(void);

/* B1 USER: high while pressed. */
#define BTN1_Pin GPIO_PIN_13
#define BTN1_GPIO_Port GPIOC
/* LD2, the only user LED: lit when high. */
#define LD2_Pin GPIO_PIN_5
#define LD2_GPIO_Port GPIOA

#ifdef __cplusplus
}
#endif

#endif /* __MAIN_H */
