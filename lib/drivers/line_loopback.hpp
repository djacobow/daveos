#pragma once

// clang-format off
/* tasuki-io-binding/1
compatible: tasuki/line-loopback
description: Two immediate lines joined by a resistor, for loopback tests.
driver:
  type: tasuki::drivers::LineLoopback
  init: "{$a.device, $b.device}"
consumes:
  # Immediate lines only: a deferred expander pin here is a build error.
  a: {interface: gpio, requires: {line: immediate, switchable: true}}
  b: {interface: gpio, requires: {line: immediate, switchable: true}}
*/
// clang-format on

#include <array>
#include <cstdint>
#include <optional>

#include "core/state_machine/state_machine.hpp"
#include "hal/status.h"
#include "io/gpio.hpp"

namespace tasuki::drivers {


  // Checks a resistor between two lines: for each direction it makes one an
  // input with pull-up and drives the other low, high and low, reading each
  // level one tick (1 ms) later, then returns both to pulled-up inputs. The
  // pull-up makes a broken wire read high at the first low step. Only one
  // line drives at a time, so the resistor limits any current.
  //
  // Admission: request() from task context; busy while a run is active.
  // Execution: tick(now) from one task (the io runtime) runs one step per
  //   tick; set() precedes configure(output), so a line becomes an output at
  //   its commanded level.
  // Lifetime: the lines' provider outlives this object.
  class LineLoopback {
    using Level = io::gpio::Level;
    using Mode = io::gpio::Mode;

   public:
    struct Result {
      bool passed = false;
      std::uint8_t step = 0;  // failing step: 0-2 drive a, 3-5 drive b
      Level expected = Level::low, observed = Level::low;
    };

    LineLoopback(io::gpio::Line a, io::gpio::Line b) : a_(a), b_(b) {}

    hal::Status validate() const {
      return a_ && b_ ? hal::Status::ok : hal::Status::invalid_argument;
    }

    // Task context, before any request: both lines pulled-up inputs.
    hal::Status init() {
      const auto status = a_.configure(Mode::pull_up);
      return status == hal::Status::ok ? b_.configure(Mode::pull_up) : status;
    }

    hal::Status request() {
      if (busy()) {
        return hal::Status::busy;
      }
      result_.reset();
      requested_ = true;
      return hal::Status::ok;
    }

    bool busy() const { return requested_ || machine_.state() != State::idle; }

    std::optional<Result> result() const { return result_; }

    Level a() const { return a_.get(); }

    Level b() const { return b_.get(); }

    void tick(core::Time) { machine_.tick(*this); }

   private:
    static constexpr std::array<Level, 3> kPattern{Level::low, Level::high,
                                                   Level::low};
    static constexpr std::uint8_t kSteps = 2 * kPattern.size();

    enum class State : std::uint8_t { idle, settling };

    class Machine : public core::StateMachine<Machine, State, State::idle, 2> {
     public:
      void Step(State cs, State& ns, LineLoopback& self) {
        switch (cs) {
          case State::idle:
            if (self.requested_) {
              self.requested_ = false;
              self.step_ = 0;
              self.Drive();
              ns = State::settling;
            }
            break;
          case State::settling: {
            const Level expected = kPattern[self.step_ % kPattern.size()];
            const Level observed = self.Sensor().get();
            if (observed != expected) {
              self.Finish({false, self.step_, expected, observed});
              ns = State::idle;
            } else if (++self.step_ == kSteps) {
              self.Finish({true, kSteps, expected, observed});
              ns = State::idle;
            } else {
              self.Drive();
            }
            break;
          }
        }
      }
    };

    const io::gpio::Line& Driver() const {
      return step_ < kPattern.size() ? a_ : b_;
    }

    const io::gpio::Line& Sensor() const {
      return step_ < kPattern.size() ? b_ : a_;
    }

    void Drive() {
      (void)Sensor().configure(Mode::pull_up);
      Driver().set(kPattern[step_ % kPattern.size()]);
      (void)Driver().configure(Mode::output);
    }

    void Finish(const Result& result) {
      (void)a_.configure(Mode::pull_up);
      (void)b_.configure(Mode::pull_up);
      result_ = result;
    }

    io::gpio::Line a_, b_;
    Machine machine_;
    std::optional<Result> result_;
    std::uint8_t step_ = 0;
    bool requested_ = false;
  };


}  // namespace tasuki::drivers
