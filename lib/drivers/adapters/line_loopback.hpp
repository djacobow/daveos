#pragma once

#include <array>
#include <chrono>

#include "core/schedule/module.hpp"
#include "drivers/line_loopback.hpp"

namespace daveos::drivers {


  // `wire` commands over a generated LineLoopback (ticked by the io runtime):
  // `wire loopback` runs it and logs the outcome; `wire read` shows both
  // levels. Constructors are passive; the loopback outlives the module.
  template <typename Event>
  class WireModule : public core::Module<WireModule<Event>, Event> {
    using Base = core::Module<WireModule<Event>, Event>;

   public:
    explicit WireModule(LineLoopback& loopback, const char* name = nullptr)
        : Base(name), loopback_(loopback) {}

    static constexpr const char* name() { return "wire"; }

    static constexpr auto tasks() {
      return std::array{
          DAVEOS_PERIODIC(WireModule, Tick, std::chrono::milliseconds{1})};
    }

    static constexpr auto commands() {
      return std::array{
          DAVEOS_COMMAND(WireModule, Loopback, "loopback",
                         "Drive each line of the pair and read the other"),
          DAVEOS_COMMAND(WireModule, Read, "read", "Show both lines' levels")};
    }

    core::Status Loopback() {
      if (loopback_.request() != hal::Status::ok) {
        return core::Status::busy;
      }
      pending_ = true;
      return core::Status::ok;
    }

    core::Status Read() {
      I_("wire a=%s b=%s", enum_name(loopback_.a()), enum_name(loopback_.b()));
      return core::Status::ok;
    }

    void Tick() {
      if (!pending_ || loopback_.busy()) {
        return;
      }
      pending_ = false;
      if (const auto result = loopback_.result(); result && result->passed) {
        I_("wire loopback: pass");
      } else if (result) {
        I_("wire loopback: fail at step %u (drive %s, expected %s, read %s)",
           static_cast<unsigned>(result->step), result->step < 3 ? "a" : "b",
           enum_name(result->expected), enum_name(result->observed));
      }
    }

   private:
    LineLoopback& loopback_;
    bool pending_ = false;
  };


}  // namespace daveos::drivers
