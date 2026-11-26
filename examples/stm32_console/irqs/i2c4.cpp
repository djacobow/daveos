// I2C4 event/error interrupts for the H755 NCA9555 fixture (PF14/PF15).
#include "components.hpp"

extern "C" void I2C4_EV_IRQHandler() { app::components.io.i2c4.interrupt(); }

extern "C" void I2C4_ER_IRQHandler() { app::components.io.i2c4.interrupt(); }
