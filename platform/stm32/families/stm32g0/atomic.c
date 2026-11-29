// Read-modify-write atomics for ARMv6-M (Cortex-M0+).
//
// The M0+ has no LDREX/STREX, so GCC turns std::atomic read-modify-write
// operations into calls to these library functions (plain loads and stores
// stay inline). arm-none-eabi ships no libatomic, so Tasuki provides them.
// The G0 is single-core: masking interrupts with PRIMASK for the few
// instructions of each operation makes it atomic against interrupt handlers,
// which are the only other contexts. PRIMASK is saved and restored, so these
// nest inside critical sections and work from handlers.
//
// Only the 1-, 2- and 4-byte sizes the tree uses are provided; a wider
// atomic fails to link rather than silently tearing.

#include <stdbool.h>
#include <stdint.h>

#include "platform/stm32/families/stm32g0/device.h"

// These definitions implement GCC's built-in library interface, whose
// declarations use `unsigned` integer types rather than these fixed-width ones.
#pragma GCC diagnostic ignored "-Wbuiltin-declaration-mismatch"

static inline uint32_t atomic_enter(void) {
  uint32_t mask = __get_PRIMASK();
  __disable_irq();
  return mask;
}

static inline void atomic_leave(uint32_t mask) { __set_PRIMASK(mask); }

#define TASUKI_ATOMIC_EXCHANGE(N, T)                                         \
  T __atomic_exchange_##N(volatile void* address, T value, int order) {      \
    (void)order;                                                             \
    volatile T* target = (volatile T*)address;                               \
    uint32_t mask = atomic_enter();                                          \
    T old = *target;                                                         \
    *target = value;                                                         \
    atomic_leave(mask);                                                      \
    return old;                                                              \
  }                                                                          \
  bool __atomic_compare_exchange_##N(volatile void* address, void* expected, \
                                     T desired, bool weak, int success,      \
                                     int failure) {                          \
    (void)weak;                                                              \
    (void)success;                                                           \
    (void)failure;                                                           \
    volatile T* target = (volatile T*)address;                               \
    T* wanted = (T*)expected;                                                \
    uint32_t mask = atomic_enter();                                          \
    T current = *target;                                                     \
    bool equal = current == *wanted;                                         \
    if (equal) {                                                             \
      *target = desired;                                                     \
    }                                                                        \
    atomic_leave(mask);                                                      \
    if (!equal) {                                                            \
      *wanted = current;                                                     \
    }                                                                        \
    return equal;                                                            \
  }

// fetch_<op> returns the old value, <op>_fetch the new one.
#define TASUKI_ATOMIC_OPERATION(N, T, NAME, EXPRESSION)                       \
  T __atomic_fetch_##NAME##_##N(volatile void* address, T value, int order) { \
    (void)order;                                                              \
    volatile T* target = (volatile T*)address;                                \
    uint32_t mask = atomic_enter();                                           \
    T old = *target;                                                          \
    *target = (T)(EXPRESSION);                                                \
    atomic_leave(mask);                                                       \
    return old;                                                               \
  }                                                                           \
  T __atomic_##NAME##_fetch_##N(volatile void* address, T value, int order) { \
    (void)order;                                                              \
    volatile T* target = (volatile T*)address;                                \
    uint32_t mask = atomic_enter();                                           \
    T old = *target;                                                          \
    T result = (T)(EXPRESSION);                                               \
    *target = result;                                                         \
    atomic_leave(mask);                                                       \
    return result;                                                            \
  }

#define TASUKI_ATOMIC_SIZE(N, T)                  \
  TASUKI_ATOMIC_EXCHANGE(N, T)                    \
  TASUKI_ATOMIC_OPERATION(N, T, add, old + value) \
  TASUKI_ATOMIC_OPERATION(N, T, sub, old - value) \
  TASUKI_ATOMIC_OPERATION(N, T, and, old& value)  \
  TASUKI_ATOMIC_OPERATION(N, T, or, old | value)  \
  TASUKI_ATOMIC_OPERATION(N, T, xor, old ^ value) \
  TASUKI_ATOMIC_OPERATION(N, T, nand, ~(old & value))

TASUKI_ATOMIC_SIZE(1, uint8_t)
TASUKI_ATOMIC_SIZE(2, uint16_t)
TASUKI_ATOMIC_SIZE(4, uint32_t)

// std::atomic_flag::test_and_set.
bool __atomic_test_and_set(volatile void* address, int order) {
  (void)order;
  volatile uint8_t* target = (volatile uint8_t*)address;
  uint32_t mask = atomic_enter();
  bool old = *target != 0;
  *target = 1;
  atomic_leave(mask);
  return old;
}
