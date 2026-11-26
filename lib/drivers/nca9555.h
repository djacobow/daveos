#pragma once

// NXP NCA9555 16-bit I2C I/O expander as 16 deferred io::gpio::Pin lines.

// clang-format off
/* daveos-io-binding/1
compatible: nxp/nca9555
description: NXP NCA9555 16-bit I2C I/O expander (two 8-bit ports), 400 kHz.
driver:
  type: daveos::drivers::Nca9555<Platform>
  init: "{platform, $bus.device}"
consumes:
  bus:
    interface: i2c
    # A2..A0 straps select 0x20..0x27.
    attachment: {address: {min: 0x20, max: 0x27}}
    # Register writes are a command byte plus up to two data bytes; reads use
    # a command write, repeated START, then up to two bytes.
    requires: {max_rate: 400 kHz, max_write: 3 bytes, max_read: 2 bytes, repeated_start: write_then_read_only}
  irq:
    interface: gpio-in
    optional: true
    without: [interrupt]
provides:
  gpio:
    interface: gpio
    count: 16           # P0.0-P0.7 are 0-7, P1.0-P1.7 are 8-15
    capabilities: {line: deferred, switchable: true, readback: true}
*/
// clang-format on

#include <array>
#include <chrono>
#include <cstdint>
#include <optional>

#include "core/state_machine/state_machine.hpp"
#include "hal/i2c/action.hpp"
#include "io/gpio.hpp"

namespace daveos::drivers {


  // Registers (command bytes); each pair auto-increments within the pair.
  // Configuration bit 1 = input (the power-on state of every line).
  //
  // Admission: pins submit requests from task context (io::gpio::Pin).
  // Execution: tick(now) from one task runs at most one I2C transaction at a
  //   time: release lines becoming inputs, then write outputs, then enable
  //   lines becoming outputs (so a new output drives its commanded level
  //   from its first instant), then sample both input ports every 10 ms.
  // Each operation is a single I2C transaction, so no bus lease is held;
  //   a busy controller is simply retried on the next tick.
  // Failure: a failed transfer marks the expander faulted, forgets what the
  //   hardware holds, and retries after 100 ms. The first success after that
  //   re-applies the last commanded state (never a default) and bumps the
  //   generation.
  // Lifetime: the bus device and this object outlive every transfer; the
  //   object does not move after the first tick.
  template <typename Platform>
  class Nca9555 {
    using Status = hal::Status;
    using Level = io::gpio::Level;
    using Direction = io::gpio::Direction;
    static constexpr std::uint8_t kInput = 0x00, kOutput = 0x02,
                                  kConfiguration = 0x06;
    static constexpr core::Time kSamplePeriodUs = 10000;
    static constexpr core::Time kRetryUs = 100000;
    static constexpr auto kTimeout = std::chrono::milliseconds{10};

   public:
    static constexpr std::size_t kLines = 16;

    Nca9555(Platform& platform, const hal::i2c::Device& device)
        : platform_(platform), device_(device) {}

    Nca9555(const Nca9555&) = delete;
    Nca9555& operator=(const Nca9555&) = delete;

    // Line 0-7 is P0.0-P0.7, 8-15 is P1.0-P1.7.
    io::gpio::Pin pin(std::size_t line) { return {this, line, &kOperations}; }

    void tick(core::Time now) { machine_.tick(*this, now); }

    // Called by the io runtime after its bus recovers: forget what the
    // hardware holds, so the next ticks rewrite the commanded state.
    void invalidate() { confirmed_ = configuration_known_ = false; }

    bool faulted() const { return faulted_; }

    // True once the hardware state is known and both ports have a sample.
    bool ready() const {
      return confirmed_ && configuration_known_ && sampled_ && !faulted_;
    }

    std::uint32_t generation() const { return generation_; }

    hal::Statistics statistics() const { return device_.statistics(); }

    std::uint16_t commanded_outputs() const { return output_; }

    std::uint16_t commanded_inputs() const { return configuration_; }

   private:
    enum class State : std::uint8_t { idle, writing, reading };

    class Machine : public core::StateMachine<Machine, State, State::idle, 3> {
     public:
      void Step(State cs, State& ns, Nca9555& self, core::Time now) {
        switch (cs) {
          case State::idle:
            if (now < self.retry_at_) {
              break;
            }
            if (self.StartWrite()) {
              ns = State::writing;
            } else if (!self.sampled_ ||
                       now - self.sampled_at_ >= kSamplePeriodUs) {
              self.StartRead();
              ns = State::reading;
            }
            break;
          case State::writing:
            if (const auto result = self.completion_.result()) {
              if (self.Finished(result->status, now)) {
                self.Confirm();
              }
              ns = State::idle;
            }
            break;
          case State::reading:
            if (const auto result = self.completion_.result()) {
              if (result->status != Status::busy) {
                self.sample_status_ = result->status;
              }
              if (self.Finished(result->status, now)) {
                self.input_ = static_cast<std::uint16_t>(
                    self.rx_[0] | (std::uint16_t{self.rx_[1]} << 8));
                self.sampled_at_ = now;
                self.sampled_ = true;
              }
              ns = State::idle;
            }
            break;
        }
      }
    };

    // Chooses the next write, if any; false when hardware matches commands.
    bool StartWrite() {
      std::uint8_t command;
      std::uint16_t value;
      const std::uint16_t released =
          configuration_known_ ? configuration_ & ~hardware_configuration_ : 0;
      if (released) {
        // Release lines becoming inputs before their output value changes.
        command = kConfiguration;
        value = hardware_configuration_ | released;
      } else if (!confirmed_ || output_ != hardware_output_) {
        command = kOutput;
        value = output_;
      } else if (configuration_ != hardware_configuration_ ||
                 !configuration_known_) {
        command = kConfiguration;
        value = configuration_;
      } else {
        return false;
      }
      writing_command_ = command;
      writing_value_ = value;
      tx_ = {command, static_cast<std::uint8_t>(value & 0xff),
             static_cast<std::uint8_t>(value >> 8)};
      actions_[0] = hal::i2c::write(tx_);
      (void)completion_.start(device_, std::span{actions_.data(), 1}, kTimeout);
      return true;
    }

    void StartRead() {
      command_[0] = kInput;
      actions_[0] = hal::i2c::write(command_);
      actions_[1] = hal::i2c::read(rx_);
      (void)completion_.start(device_, std::span{actions_.data(), 2}, kTimeout);
    }

    void Confirm() {
      if (writing_command_ == kOutput) {
        hardware_output_ = writing_value_;
        confirmed_ = true;
      } else {
        hardware_configuration_ = writing_value_;
        configuration_known_ = true;
      }
    }

    // Records the outcome of a transfer; true on success.
    bool Finished(Status status, core::Time now) {
      if (status == Status::busy) {
        return false;  // controller occupied (a scan, another client): retry
      }
      if (status != Status::ok) {
        faulted_ = true;
        confirmed_ = configuration_known_ = false;
        retry_at_ = now + kRetryUs;
        return false;
      }
      if (faulted_) {
        faulted_ = false;
        ++generation_;
      }
      return true;
    }

    // ----- io::gpio::Pin operations ---------------------------------------
    static Nca9555& Self(void* owner) { return *static_cast<Nca9555*>(owner); }

    static std::uint16_t Bit(std::size_t line) {
      return static_cast<std::uint16_t>(1u << line);
    }

    static Status Write(void* owner, std::size_t line, Level level) {
      if (line >= kLines) {
        return Status::invalid_argument;
      }
      auto& self = Self(owner);
      self.output_ = level == Level::high ? self.output_ | Bit(line)
                                          : self.output_ & ~Bit(line);
      return Status::ok;
    }

    static Status SetDirection(void* owner, std::size_t line,
                               Direction direction,
                               std::optional<Level> level) {
      if (line >= kLines || (direction == Direction::output && !level)) {
        return Status::invalid_argument;
      }
      auto& self = Self(owner);
      if (direction == Direction::output) {
        (void)Write(owner, line, *level);
        self.configuration_ &= ~Bit(line);
      } else {
        self.configuration_ |= Bit(line);
      }
      return Status::ok;
    }

    static io::gpio::Sample Read(void* owner, std::size_t line) {
      auto& self = Self(owner);
      io::gpio::Sample sample{self.sample_status_, std::nullopt};
      if (line >= kLines) {
        sample.status = Status::invalid_argument;
      } else if (self.sampled_) {
        sample.last = io::gpio::Reading{
            (self.input_ & Bit(line)) ? Level::high : Level::low,
            self.platform_.now() - self.sampled_at_};
      }
      return sample;
    }

    static std::optional<Direction> CurrentDirection(void* owner,
                                                     std::size_t line) {
      auto& self = Self(owner);
      if (line >= kLines || !self.configuration_known_) {
        return std::nullopt;
      }
      return (self.hardware_configuration_ & Bit(line)) ? Direction::input
                                                        : Direction::output;
    }

    static bool Pending(void* owner, std::size_t line) {
      auto& self = Self(owner);
      if (line >= kLines) {
        return false;
      }
      if (!self.confirmed_ || !self.configuration_known_) {
        return true;
      }
      const auto bit = Bit(line);
      const bool output = !(self.configuration_ & bit);
      return (self.configuration_ & bit) !=
                 (self.hardware_configuration_ & bit) ||
             (output && (self.output_ & bit) != (self.hardware_output_ & bit));
    }

    static constexpr io::gpio::Pin::Operations kOperations{
        Write, SetDirection, Read, CurrentDirection, Pending};

    Platform& platform_;
    hal::i2c::Device device_;
    hal::i2c::Completion completion_;
    Machine machine_;
    std::array<hal::i2c::Action, 2> actions_{};
    std::array<std::uint8_t, 3> tx_{};
    std::array<std::uint8_t, 1> command_{};
    std::array<std::uint8_t, 2> rx_{};
    // Commanded state starts at the power-on state: all inputs, outputs high.
    std::uint16_t output_ = 0xffff, configuration_ = 0xffff;
    std::uint16_t hardware_output_ = 0, hardware_configuration_ = 0;
    std::uint16_t input_ = 0, writing_value_ = 0;
    std::uint8_t writing_command_ = 0;
    Status sample_status_ = Status::not_initialized;
    core::Time sampled_at_ = 0, retry_at_ = 0;
    std::uint32_t generation_ = 0;
    bool confirmed_ = false, configuration_known_ = false, sampled_ = false;
    bool faulted_ = false;
  };


}  // namespace daveos::drivers
