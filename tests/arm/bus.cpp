#if defined(TASUKI_FAMILY_STM32H5)
#include "platform/stm32/families/stm32h5/bus.h"
namespace target = tasuki::platform::stm32h5;
#else
#include "platform/stm32/families/stm32h7/bus.h"
namespace target = tasuki::platform::stm32h7;
#endif
#include "core/schedule/scheduler.hpp"
#include "hal/adapters/tasuki.hpp"
#include "hal/controller.hpp"

// Explicit instantiation compiles all paths, including error cleanup and the
// 32-bit, interrupt-masked counter implementation. No hardware is accessed.
struct CompileClock {
  std::uint64_t now() const;
  tasuki::hal::Status arm(std::uint64_t, tasuki::core::TimerCallback);
  void cancel(tasuki::core::TimerCallback);
};
template class tasuki::hal::Controller<target::SpiBus, CompileClock,
                                       target::BusCritical, 2>;
template class tasuki::hal::Controller<target::I2cBus, CompileClock,
                                       target::BusCritical, 2>;
