#pragma once

// Microchip MCP4728 quad 12-bit I2C DAC as four io::analog::Out channels.
// Ported from g2 (src/common/form/drivers/mcp4728.h and its analog wrapper):
// readback validation, the multi-write format, and re-applying the last
// commanded codes after a failure come from there.

// clang-format off
/* daveos-io-binding/1
compatible: microchip/mcp4728
description: Microchip MCP4728 quad 12-bit DAC with internal 2.048 V reference, 400 kHz.
driver:
  type: daveos::drivers::Mcp4728<Platform>
  init: "{platform, $bus.device, daveos::drivers::Mcp4728Reference::$vref, $gain}"
properties:
  vref: {type: enum, values: [vdd, internal], default: internal, description: Reference for every channel.}
  gain: {type: int, enum: [1, 2], default: 1, description: Output gain; applies to the internal reference.}
  full_scale: {type: voltage, required: true, description: "Output at code 4096: 2.048 V x gain with the internal reference, else VDD."}
consumes:
  bus:
    interface: i2c
    # Address bits A2..A0 are programmed in EEPROM (default 0x60); this driver
    # does not reprogram them, and needs LDAC held low (or tied low).
    attachment: {address: {min: 0x60, max: 0x67}}
    # A multi-write of all four channels is 12 bytes; readback is 24.
    requires: {max_rate: 400 kHz, max_write: 12 bytes, max_read: 24 bytes}
provides:
  ch:
    interface: analog-out
    count: 4            # channels A-D are 0-3
    capabilities: {bits: 12, full_scale: $full_scale, readback: true}
*/
// clang-format on

#include <array>
#include <chrono>
#include <cstdint>
#include <optional>

#include "core/state_machine/state_machine.hpp"
#include "hal/i2c/action.hpp"
#include "io/analog.hpp"

namespace daveos::drivers {


  enum class Mcp4728Reference : std::uint8_t { vdd = 0, internal = 1 };

  // Execution: tick(now) from one task runs at most one I2C transaction:
  //   first a 24-byte readback that must decode as an MCP4728 at this
  //   address (channel and register bits in every header), then one
  //   multi-write of every channel whose commanded code differs from what
  //   hardware holds (with the reference and gain bits, power-down off,
  //   updated at once), then a readback every 100 ms for the readback view.
  // Each operation is a single transaction, so no bus lease is held; a busy
  //   controller is retried on the next tick.
  // Failure: a failed or undecodable transfer marks the DAC faulted, forgets
  //   what hardware holds, and retries after 100 ms; the first success
  //   re-applies every commanded code (never a default) and bumps the
  //   generation. invalidate() (after its bus recovers) does the same.
  // Not covered: EEPROM writes, address programming (needs LDAC timing) and
  //   power-down modes.
  // Lifetime: the bus device and this object outlive every transfer; the
  //   object does not move after the first tick.
  template <typename Platform>
  class Mcp4728 {
    using Status = hal::Status;
    static constexpr core::Time kReadbackPeriodUs = 100000;
    static constexpr core::Time kRetryUs = 100000;
    static constexpr auto kTimeout = std::chrono::milliseconds{10};
    static constexpr std::uint8_t kMultiWrite = 0x40;
    static constexpr std::size_t kFrame = 6;  // input register, then EEPROM

   public:
    static constexpr std::size_t kChannels = 4;
    static constexpr std::uint32_t kMaxCode = 0x0fff;

    Mcp4728(Platform& platform, const hal::i2c::Device& device,
            Mcp4728Reference reference, std::uint8_t gain)
        : platform_(platform),
          device_(device),
          configuration_(static_cast<std::uint8_t>(
              (static_cast<std::uint8_t>(reference) << 7) |
              ((gain == 2 ? 1 : 0) << 4))) {}

    Mcp4728(const Mcp4728&) = delete;
    Mcp4728& operator=(const Mcp4728&) = delete;

    io::analog::Out channel(std::size_t index) {
      return {this, index, &kOperations};
    }

    void tick(core::Time now) { machine_.tick(*this, now); }

    // Called by the io runtime after its bus recovers.
    void invalidate() {
      identified_ = false;
      confirmed_ = 0;
    }

    bool faulted() const { return faulted_; }

    bool ready() const { return identified_ && !faulted_; }

    std::uint32_t generation() const { return generation_; }

    hal::Statistics statistics() const { return device_.statistics(); }

   private:
    enum class State : std::uint8_t { idle, identifying, writing, reading };

    class Machine : public core::StateMachine<Machine, State, State::idle, 4> {
     public:
      void Step(State cs, State& ns, Mcp4728& self, core::Time now) {
        switch (cs) {
          case State::idle:
            if (now < self.retry_at_) {
              break;
            }
            if (!self.identified_) {
              self.StartRead();
              ns = State::identifying;
            } else if (self.StartWrite()) {
              ns = State::writing;
            } else if (!self.sampled_ ||
                       now - self.sampled_at_ >= kReadbackPeriodUs) {
              self.StartRead();
              ns = State::reading;
            }
            break;
          case State::identifying:
          case State::reading:
            if (const auto result = self.completion_.result()) {
              if (self.Finished(result->status, now) &&
                  self.Decode(now) == Status::ok) {
                self.identified_ = true;
              }
              ns = State::idle;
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
        }
      }
    };

    // One multi-write of every channel whose hardware code is unknown or
    // stale; false when hardware matches what was commanded.
    bool StartWrite() {
      std::size_t size = 0;
      writing_ = 0;
      for (std::size_t ch = 0; ch < kChannels; ++ch) {
        const std::uint8_t bit = static_cast<std::uint8_t>(1u << ch);
        if (!(written_ & bit) ||
            ((confirmed_ & bit) && hardware_[ch] == commanded_[ch])) {
          continue;
        }
        const auto code = commanded_[ch];
        tx_[size++] = static_cast<std::uint8_t>(kMultiWrite | (ch << 1));
        tx_[size++] = static_cast<std::uint8_t>(configuration_ | (code >> 8));
        tx_[size++] = static_cast<std::uint8_t>(code & 0xff);
        writing_ |= bit;
        writing_codes_[ch] = code;
      }
      if (size == 0) {
        return false;
      }
      actions_[0] = hal::i2c::write({tx_.data(), size});
      (void)completion_.start(device_, std::span{actions_.data(), 1}, kTimeout);
      return true;
    }

    void StartRead() {
      actions_[0] = hal::i2c::read(rx_);
      (void)completion_.start(device_, std::span{actions_.data(), 1}, kTimeout);
    }

    void Confirm() {
      for (std::size_t ch = 0; ch < kChannels; ++ch) {
        if (writing_ & (1u << ch)) {
          hardware_[ch] = writing_codes_[ch];
          confirmed_ |= static_cast<std::uint8_t>(1u << ch);
        }
      }
    }

    // Checks every channel frame's header (channel, register select and
    // address bits) and keeps the input registers for readback.
    Status Decode(core::Time now) {
      for (std::size_t ch = 0; ch < kChannels; ++ch) {
        const std::uint8_t input = rx_[ch * kFrame];
        const std::uint8_t eeprom = rx_[ch * kFrame + 3];
        if (((input >> 4) & 0x03) != ch || ((eeprom >> 4) & 0x03) != ch ||
            (input & 0x08) != 0 || (eeprom & 0x08) == 0 ||
            (input & 0x07) != (eeprom & 0x07)) {
          Fault(now);
          sample_status_ = Status::response_mismatch;
          return Status::response_mismatch;
        }
      }
      for (std::size_t ch = 0; ch < kChannels; ++ch) {
        readback_[ch] = static_cast<std::uint16_t>(
            ((rx_[ch * kFrame + 1] & 0x0f) << 8) | rx_[ch * kFrame + 2]);
      }
      sampled_at_ = now;
      sampled_ = true;
      sample_status_ = Status::ok;
      return Status::ok;
    }

    // Records a transfer's outcome; true on success.
    bool Finished(Status status, core::Time now) {
      if (status == Status::busy) {
        return false;  // controller occupied: retry
      }
      if (status != Status::ok) {
        sample_status_ = status;
        Fault(now);
        return false;
      }
      if (faulted_) {
        faulted_ = false;
        ++generation_;
      }
      return true;
    }

    void Fault(core::Time now) {
      faulted_ = true;
      identified_ = false;
      confirmed_ = 0;
      retry_at_ = now + kRetryUs;
    }

    // ----- io::analog::Out operations -------------------------------------
    static Mcp4728& Self(void* owner) { return *static_cast<Mcp4728*>(owner); }

    static Status Write(void* owner, std::size_t ch, std::uint32_t code) {
      if (ch >= kChannels || code > kMaxCode) {
        return Status::invalid_argument;
      }
      auto& self = Self(owner);
      self.commanded_[ch] = static_cast<std::uint16_t>(code);
      self.written_ |= static_cast<std::uint8_t>(1u << ch);
      return Status::ok;
    }

    static bool Pending(void* owner, std::size_t ch) {
      const auto& self = Self(owner);
      const std::uint8_t bit = static_cast<std::uint8_t>(1u << ch);
      return ch < kChannels && (self.written_ & bit) &&
             (!(self.confirmed_ & bit) ||
              self.hardware_[ch] != self.commanded_[ch]);
    }

    static std::optional<io::analog::Sample> Readback(void* owner,
                                                      std::size_t ch) {
      const auto& self = Self(owner);
      if (ch >= kChannels || !self.sampled_) {
        return std::nullopt;
      }
      return io::analog::Sample{self.sample_status_, self.readback_[ch],
                                self.sampled_at_};
    }

    static constexpr io::analog::Out::Operations kOperations{Write, Pending,
                                                             Readback};

    [[maybe_unused]] Platform& platform_;
    hal::i2c::Device device_;
    hal::i2c::Completion completion_;
    Machine machine_;
    std::uint8_t configuration_;  // byte 1 high nibble: VREF PD1 PD0 Gx
    std::array<hal::i2c::Action, 1> actions_{};
    std::array<std::uint8_t, 3 * kChannels> tx_{};
    std::array<std::uint8_t, kFrame * kChannels> rx_{};
    std::array<std::uint16_t, kChannels> commanded_{}, hardware_{},
        writing_codes_{}, readback_{};
    std::uint8_t written_ = 0, confirmed_ = 0, writing_ = 0;
    bool identified_ = false, faulted_ = false, sampled_ = false;
    core::Time retry_at_ = 0, sampled_at_ = 0;
    Status sample_status_ = Status::not_initialized;
    std::uint32_t generation_ = 0;
  };


}  // namespace daveos::drivers
