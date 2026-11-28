#pragma once

// ThreadSanitizer bookkeeping for host and fake platforms.
#if defined(__SANITIZE_THREAD__)
#define DAVEOS_TSAN 1
#elif defined(__has_feature)
#if __has_feature(thread_sanitizer)
#define DAVEOS_TSAN 1
#endif
#endif
#if defined(DAVEOS_TSAN)
#include <sanitizer/tsan_interface.h>
#endif

namespace daveos::platform::detail {


  // Tell ThreadSanitizer these mutexes are being destroyed. libstdc++'s
  // std::mutex has a trivial destructor (no pthread_mutex_destroy), so TSan
  // otherwise keeps a dead mutex's lock-order history, and a later mutex at
  // the same address (the next test's platform, on the stack) inherits it and
  // forms false lock-order cycles. Call from the owner's destructor, once the
  // mutexes can no longer be locked. Nothing without TSan.
  template <typename... Mutexes>
  void mutexes_destroyed([[maybe_unused]] Mutexes&... mutexes) {
#if defined(DAVEOS_TSAN)
    (__tsan_mutex_destroy(static_cast<void*>(&mutexes), 0), ...);
#endif
  }


}  // namespace daveos::platform::detail
