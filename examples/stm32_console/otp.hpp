#pragma once

#include "application.h"
#include "layout.h"
#include "otp/flash.h"
#include "otp/module.hpp"
#include "platform/stm32/families/stm32h5/reliability.h"

namespace app {


  // Explicit flash-emulator composition. No hardware OTP/fuse accesses.
  class Otp {
   private:
    tasuki::platform::stm32h5::Flash flash_;
    tasuki::otp::FlashOtp backend_;
    tasuki::otp::Store store_;

   public:
    tasuki::otp::Module<Event> module;

    explicit Otp(Platform& platform)
        : flash_(&platform,
                 [](void* p) { return static_cast<Platform*>(p)->now(); }),
          backend_(flash_.driver(), tasuki::boot::kOtpEmulatorBase),
          store_(backend_.driver()),
          module(store_) {
      static_assert(tasuki::otp::FlashOtp::kSize ==
                    tasuki::boot::kOtpEmulatorSize);
    }
  };


}  // namespace app
