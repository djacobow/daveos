#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <span>

#include "core/platform/timer_callback.hpp"
#include "core/state_machine/state_machine.hpp"
#include "hal/i2c/action.hpp"
#include "hal/i2c/bus_clear.h"
#include "hal/status.h"

namespace tasuki::hal::i2c {


  // A software I2C controller backend for hal::Controller: two open-drain
  // lines toggled from Tasuki timer callbacks (three per bit), so
  // the controller, device handles, deadlines, probe, statistics and bus-clear
  // recovery are the same code as for a hardware I2C peripheral.
  //
  // Lines supplies prepare() (open-drain, both released), disable(),
  // scl(bool release), sda(bool release), scl_high(), sda_high() and
  // identity(). Lines never drive high: true releases to the pull-up.
  // Timing is the controller's timing (now/arm/cancel).
  //
  // Execution: start() arms the wake timer; each wake calls the owner's
  //   controller interrupt(), whose poll() runs at most one step when due and
  //   re-arms for the next. A low SCL after release is clock stretching: the
  //   step waits, bounded by the controller's transaction deadline.
  // Protocol: each action is an addressed phase opened by START (repeated
  //   START when not first); only the last ends with STOP. Read actions ACK
  //   every byte but the last. A NACK on the address or a written byte ends
  //   the transaction with STOP and `nack`; a released data bit read back low
  //   ends it with `arbitration_lost`.
  // Failure: finish() and reset() release both lines and report `faulted`
  //   while a line stays low; recovery is the nine-clock bus clear.
  template <typename Lines, typename Timing>
  class BitBang {
   public:
    using Action = i2c::Action;

    struct Config {
      Address address;
    };

    static constexpr std::uint32_t kMaxRateHz = 40000;
    static constexpr std::uint64_t kLeadUs = 2;
    // SDA changes this long after SCL falls: targets may need >= 300 ns of
    // data hold time (I2C tHD;DAT for SMBus-like parts, the SSD1306).
    static constexpr std::uint64_t kHoldUs = 2;

    BitBang(Lines& lines, Timing& timing, std::uint32_t rate_hz)
        : lines_(lines),
          timing_(timing),
          rate_hz_(rate_hz),
          half_us_(rate_hz ? 500000u / rate_hz : 0),
          clear_(Pins()) {}

    // The owner's interrupt entry point, called when a step is due.
    void wake(const core::TimerCallback& callback) { wake_ = callback; }

    const void* identity() const { return lines_.identity(); }

    Status validate(std::span<const Config> devices) const {
      invalid_device_.reset();
      if (!rate_hz_ || rate_hz_ > kMaxRateHz || !wake_ || devices.empty()) {
        return Status::invalid_argument;
      }
      for (std::size_t i = 0; i < devices.size(); ++i) {
        invalid_device_ = i;
        if (!devices[i].address.valid()) {
          return Status::invalid_argument;
        }
        for (std::size_t j = 0; j < i; ++j) {
          if (devices[i].address.value == devices[j].address.value) {
            return Status::invalid_argument;
          }
        }
      }
      invalid_device_.reset();
      return Status::ok;
    }

    std::optional<std::size_t> invalid_device() const {
      return invalid_device_;
    }

    Status init(std::span<const Config> devices) {
      devices_ = devices;
      const auto status = lines_.prepare();
      Release();
      return status;
    }

    void disable() {
      timing_.cancel(wake_);
      Release();
      lines_.disable();
      active_ = false;
    }

    std::uint32_t rate(std::size_t) const { return rate_hz_; }

    Status validate_action(const Action&) const { return Status::ok; }

    Status begin(std::size_t device, std::span<const Action>) {
      address_ = devices_[device].address.value;
      return Idle() ? Status::ok : Status::hardware_error;
    }

    Status begin_probe(Address address) {
      address_ = address.value;
      return Idle() ? Status::ok : Status::hardware_error;
    }

    bool needs_reset() const { return !Idle(); }

    Status start(const Action& action, bool, bool last) {
      action_ = action;
      last_ = last;
      reading_ = detail_reads(action);
      index_ = 0;
      result_.reset();
      active_ = true;
      engine_.request(*this);
      due_ = timing_.now();
      return Arm(due_);
    }

    // Diagnostics: polls while active, steps run, and the largest lateness of
    // a step against its due time (microseconds).
    struct Counters {
      std::uint32_t polls = 0, early = 0, steps = 0;
      std::uint64_t late_max = 0;
    };

    const Counters& counters() const { return counters_; }

    std::optional<Status> poll() {
      if (!active_) {
        return std::nullopt;
      }
      ++counters_.polls;
      const auto now = timing_.now();
      if (now < due_) {
        ++counters_.early;
        (void)Arm(due_);
        return std::nullopt;
      }
      ++counters_.steps;
      if (now - due_ > counters_.late_max) {
        counters_.late_max = now - due_;
      }
      engine_.tick(*this);
      if (result_) {
        active_ = false;
        timing_.cancel(wake_);
        return result_;
      }
      due_ = now + (next_delay_ ? next_delay_ : half_us_);
      next_delay_ = 0;
      if (Arm(due_) != Status::ok) {
        active_ = false;
        Release();
        return Status::timer_error;
      }
      return std::nullopt;
    }

    Status finish() {
      timing_.cancel(wake_);
      active_ = false;
      Release();
      return Idle() ? Status::ok : Status::faulted;
    }

    Status reset() {
      timing_.cancel(wake_);
      active_ = false;
      Release();
      return Idle() ? Status::ok : Status::faulted;
    }

    void start_reset() {
      (void)reset();
      clear_.start();
    }

    std::optional<Status> poll_reset(std::uint64_t now) {
      const auto result = clear_.poll(now);
      if (!result) {
        return std::nullopt;
      }
      const auto lines = reset();
      return *result == Status::ok ? lines : *result;
    }

    void abort_reset() {
      clear_.abort();
      (void)reset();
    }

    std::uint64_t reset_poll_delay() const { return clear_.poll_delay(); }

    void pend() { (void)Arm(timing_.now()); }

   private:
    // A slot is one clocked bit (eight data bits, then the acknowledge
    // bit) in three timed steps: `rise` releases SCL; half a bit later
    // `fall` waits for SCL high (clock stretching), samples SDA and pulls
    // SCL low; kHoldUs later `hold` changes SDA for what comes next; half a
    // bit after that the next `rise`. START and STOP keep half-bit setup and
    // hold times.
    enum class State : std::uint8_t {
      idle,
      start_release,
      start_wait,
      start_sda_low,
      start_scl_low,
      rise,
      fall,
      hold,
      stop_rise,
      stop_release,
      stop_check,
      count
    };

    // What `hold` does once SCL has been low for kHoldUs.
    enum class Plan : std::uint8_t { bit, stop, repeated_start };

    class Engine
        : public core::StateMachine<Engine, State, State::idle,
                                    static_cast<std::size_t>(State::count)> {
     public:
      void request(BitBang&) { requested_ = true; }

      void Step(State cs, State& ns, BitBang& b) {
        switch (cs) {
          case State::idle:
            if (requested_) {
              requested_ = false;
              ns = State::start_release;
            }
            break;
          case State::start_release:
            // SDA first: a repeated START begins with SCL low.
            b.lines_.sda(true);
            b.lines_.scl(true);
            ns = State::start_wait;
            break;
          case State::start_wait:
            if (b.lines_.scl_high() && b.lines_.sda_high()) {
              ns = State::start_sda_low;
            }
            break;
          case State::start_sda_low:
            b.lines_.sda(false);  // START: SDA falls while SCL is high
            ns = State::start_scl_low;
            break;
          case State::start_scl_low:
            b.lines_.scl(false);
            b.byte_ = static_cast<std::uint8_t>((b.address_ << 1) |
                                                (b.reading_ ? 1 : 0));
            b.bit_ = 0;
            b.unit_ = Unit::address;
            b.plan_ = Plan::bit;
            b.next_delay_ = kHoldUs;
            ns = State::hold;
            break;
          case State::rise:
            b.lines_.scl(true);
            ns = State::fall;
            break;
          case State::fall:
            if (!b.lines_.scl_high()) {
              break;  // clock stretching
            }
            if (b.Sample(b.lines_.sda_high())) {
              b.lines_.scl(false);
              b.lines_.sda(true);
              ns = State::idle;  // arbitration lost: stand off
              break;
            }
            b.lines_.scl(false);
            if (b.bit_ <= 8) {  // more data bits, or the acknowledge slot
              b.plan_ = Plan::bit;
            } else if (b.Next()) {
              b.bit_ = 0;
              b.plan_ = Plan::bit;
            } else if (b.last_ || b.pending_) {
              b.plan_ = Plan::stop;
            } else {
              b.plan_ = Plan::repeated_start;
            }
            b.next_delay_ = kHoldUs;
            ns = State::hold;
            break;
          case State::hold:
            switch (b.plan_) {
              case Plan::bit:
                b.lines_.sda(b.Released());
                ns = State::rise;
                break;
              case Plan::stop:
                b.lines_.sda(false);
                ns = State::stop_rise;
                break;
              case Plan::repeated_start:
                b.lines_.sda(true);  // SCL stays low until the next START
                b.result_ = Status::ok;
                ns = State::idle;
                break;
            }
            break;
          case State::stop_rise:
            b.lines_.scl(true);
            ns = State::stop_release;
            break;
          case State::stop_release:
            if (b.lines_.scl_high()) {
              b.lines_.sda(true);  // STOP: SDA rises while SCL is high
              ns = State::stop_check;
            }
            break;
          case State::stop_check:
            b.result_ = !b.lines_.sda_high() ? Status::hardware_error
                        : b.pending_         ? *b.pending_
                                             : Status::ok;
            b.pending_.reset();
            ns = State::idle;
            break;
          case State::count:
            break;
        }
      }

     private:
      bool requested_ = false;
    };

    enum class Unit : std::uint8_t { address, data };

    static bool detail_reads(const Action& action) {
      return action.operation == Operation::read;
    }

    // The level this controller puts on SDA for the current bit slot.
    bool Released() const {
      if (bit_ < 8) {
        if (unit_ == Unit::data && reading_) {
          return true;  // the target drives data
        }
        return (byte_ >> (7 - bit_)) & 1;
      }
      if (unit_ == Unit::data && reading_) {
        return index_ + 1 == action_.rx.size();  // ACK all but the last byte
      }
      return true;  // the target acknowledges
    }

    // Consumes the sampled SDA level; true when arbitration was lost.
    bool Sample(bool high) {
      if (bit_ < 8) {
        const bool driven = unit_ == Unit::address || !reading_;
        if (driven && Released() && !high) {
          result_ = Status::arbitration_lost;
          return true;
        }
        if (unit_ == Unit::data && reading_) {
          byte_ = static_cast<std::uint8_t>((byte_ << 1) | (high ? 1 : 0));
        }
      } else if (!(unit_ == Unit::data && reading_)) {
        acknowledged_ = !high;
      }
      ++bit_;
      return false;
    }

    // After an acknowledge slot: prepares the next byte; false when the
    // action is complete or failed (pending_ then holds the failure).
    bool Next() {
      if (unit_ == Unit::data && reading_) {
        action_.rx[index_++] = byte_;
        return index_ < action_.rx.size() && (byte_ = 0, true);
      }
      if (!acknowledged_) {
        pending_ = Status::nack;
        return false;
      }
      if (unit_ == Unit::address) {
        unit_ = Unit::data;
        if (reading_) {
          byte_ = 0;
          return !action_.rx.empty();
        }
        if (action_.tx.empty()) {
          return false;  // probe: address only
        }
        byte_ = action_.tx[0];
        return true;
      }
      if (++index_ < action_.tx.size()) {
        byte_ = action_.tx[index_];
        return true;
      }
      return false;
    }

    bool Idle() const { return lines_.scl_high() && lines_.sda_high(); }

    void Release() {
      lines_.sda(true);
      lines_.scl(true);
    }

    // Time keeps moving between reading the clock and arming: a deadline
    // computed as "now + 1" can already be past when the timer checks it.
    // Keep a small lead and retry with a fresh clock reading.
    Status Arm(std::uint64_t due) {
      if (!wake_) {
        return Status::not_initialized;
      }
      Status status = Status::timer_error;
      for (int attempt = 0; attempt < 3 && status != Status::ok; ++attempt) {
        const auto earliest = timing_.now() + kLeadUs;
        status = timing_.arm(due < earliest ? earliest : due, wake_);
      }
      return status;
    }

    BusClearPins Pins() {
      return {
          this,
          [](void*) {},
          [](void* p) { static_cast<BitBang*>(p)->Release(); },
          [](void* p, bool release) {
            static_cast<BitBang*>(p)->lines_.scl(release);
          },
          [](void* p, bool release) {
            static_cast<BitBang*>(p)->lines_.sda(release);
          },
          [](void* p) { return static_cast<BitBang*>(p)->lines_.scl_high(); },
          [](void* p) { return static_cast<BitBang*>(p)->lines_.sda_high(); }};
    }

    Lines& lines_;
    Timing& timing_;
    std::uint32_t rate_hz_, half_us_;
    BusClear clear_;
    core::TimerCallback wake_{};
    mutable std::optional<std::size_t> invalid_device_;
    std::span<const Config> devices_;
    Engine engine_;
    Counters counters_;
    Action action_{};
    std::optional<Status> result_, pending_;
    std::uint64_t due_ = 0, next_delay_ = 0;
    Plan plan_ = Plan::bit;
    std::size_t index_ = 0;
    std::uint8_t address_ = 0, byte_ = 0, bit_ = 0;
    Unit unit_ = Unit::address;
    bool last_ = false, reading_ = false, acknowledged_ = false,
         active_ = false;
  };


}  // namespace tasuki::hal::i2c
