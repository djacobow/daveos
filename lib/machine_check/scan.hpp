#pragma once

#include "core/state_machine/state_machine.hpp"

namespace tasuki::machine_check {
  // Backends consume one bounded slice. Zero next offset completes a sweep.
  // Busy leaves the cursor in place and lets the other checks run.
  struct Slice {
    core::Status status;
    std::size_t next = 0;
    bool tested = true;  // A moving stack boundary can end a sweep early.
  };

  enum class Phase { registers, ram, flash, failed };
  enum class Activity { starved, deferred, advancing, failed };

  struct Progress {
    std::size_t offset = 0;
    std::uint64_t chunks = 0, sweeps = 0;
  };

  struct Snapshot {
    Phase phase;
    Phase failed_check;  // Valid when failure is not ok.
    core::Status failure;
    std::uint64_t slices, register_passes;
    Progress ram, flash;

    // Compare the same checker across a supervisor-chosen observation window.
    Activity activity_since(const Snapshot& previous) const {
      if (failure != core::Status::ok) {
        return Activity::failed;
      }
      if (slices == previous.slices) {
        return Activity::starved;
      }
      if (register_passes != previous.register_passes ||
          ram.chunks != previous.ram.chunks ||
          flash.chunks != previous.flash.chunks ||
          ram.sweeps != previous.ram.sweeps ||
          flash.sweeps != previous.flash.sweeps) {
        return Activity::advancing;
      }
      return Activity::deferred;
    }
  };

  template <typename Backend>
  class Scan
      : public core::StateMachine<Scan<Backend>, Phase, Phase::registers, 4> {
   public:
    Progress ram, flash;
    std::uint64_t register_passes = 0;
    Phase failed_check = Phase::registers;
    core::Status failure = core::Status::ok;

    Snapshot snapshot() const {
      const auto slices = this->statistics(Phase::registers).ticks +
                          this->statistics(Phase::ram).ticks +
                          this->statistics(Phase::flash).ticks;
      return {this->state(),   failed_check, failure, slices,
              register_passes, ram,          flash};
    }

    void Step(Phase cs, Phase& ns, Backend& hw) {
      switch (cs) {
        case Phase::registers: {
          const auto result = hw.registers();
          if (result == core::Status::ok) {
            ++register_passes;
          }
          Record(cs, result);
          ns = failure == core::Status::ok ? Phase::ram : Phase::failed;
          break;
        }
        case Phase::ram:
          Advance(cs, ram, hw.ram(ram.offset));
          ns = failure == core::Status::ok ? Phase::flash : Phase::failed;
          break;
        case Phase::flash:
          Advance(cs, flash, hw.flash(flash.offset));
          ns = failure == core::Status::ok ? Phase::registers : Phase::failed;
          break;
        case Phase::failed:
          break;
      }
    }

   private:
    void Record(Phase phase, core::Status status) {
      if (status != core::Status::ok && status != core::Status::busy) {
        failure = status;
        failed_check = phase;
      }
    }

    void Advance(Phase phase, Progress& progress, Slice slice) {
      Record(phase, slice.status);
      if (slice.status == core::Status::ok) {
        if (slice.tested) {
          ++progress.chunks;
        }
        progress.offset = slice.next;
        if (!slice.next) {
          ++progress.sweeps;
        }
      }
    }
  };

}  // namespace tasuki::machine_check
