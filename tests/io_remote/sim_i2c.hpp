#pragma once

// A host I2C provider with a simulated MCP3425 at 0x68, completing every
// transfer synchronously (as a HAL may: before start() returns).

// clang-format off
/* daveos-io-binding/1
compatible: test/sim-i2c
description: Host I2C controller with a simulated MCP3425 target at 0x68.
driver:
  type: testing_remote::SimI2c<$rate, $i2c.size>
  header: sim_i2c.hpp
  init: "{{{$i2c.table}}}"
properties:
  instance: {type: instance, required: true}
  rate: {type: frequency, default: 100 kHz}
provides:
  i2c:
    interface: i2c
    capabilities: {rate: $rate, max_write: 255 bytes, max_read: 255 bytes, repeated_start: full, probe: true}
*/
// clang-format on

#include <array>
#include <cstdint>
#include <optional>
#include <span>

#include "hal/i2c/action.hpp"
#include "hal/transaction.hpp"

namespace testing_remote {

  namespace hal = daveos::hal;
  namespace i2c = daveos::hal::i2c;

  // The MCP3425's one-shot protocol: a configuration write starts a
  // conversion, and reads return code, code, configuration (RDY clear once
  // done; here immediately).
  struct Mcp3425Target {
    std::int16_t code = 0x1234;
    std::uint8_t configuration = 0x08;
    std::size_t writes = 0, reads = 0;
  };

  template <std::uint32_t RateHz, std::size_t N>
  class SimI2c {
   public:
    static constexpr std::uint32_t kRateHz = RateHz;

    explicit SimI2c(std::array<i2c::Address, N> devices) : devices_(devices) {}

    template <std::size_t Index>
    static i2c::Device device(SimI2c& owner) {
      return {&owner, Index, &kOperations};
    }

    bool acquire() {
      if (leased) {
        return false;
      }
      leased = true;
      return true;
    }

    void release() { leased = false; }

    hal::Status transfer(i2c::Address address,
                         std::span<const i2c::Action> actions,
                         i2c::Callback callback, std::optional<hal::Duration>) {
      return Run(address, actions, callback);
    }

    hal::Status probe(i2c::Address address, i2c::Callback callback,
                      std::optional<hal::Duration>) {
      static constexpr std::array kProbe{i2c::probe()};
      return Run(address, kProbe, callback);
    }

    hal::Status reset(hal::Callback<hal::ResetResult> callback,
                      std::optional<hal::Duration>) {
      ++resets;
      callback(hal::ResetResult{hal::Status::ok});
      return hal::Status::ok;
    }

    hal::Statistics statistics() const { return {}; }

    Mcp3425Target adc;
    bool leased = false, busy = false;
    std::size_t transfers = 0, resets = 0;

   private:
    hal::Status Run(i2c::Address address, std::span<const i2c::Action> actions,
                    i2c::Callback callback) {
      if (busy) {
        return hal::Status::busy;
      }
      ++transfers;
      hal::Status status =
          address.value == 0x68 ? hal::Status::ok : hal::Status::nack;
      std::size_t completed = 0;
      for (const auto& action : actions) {
        if (status != hal::Status::ok) {
          break;
        }
        if (action.operation == i2c::Operation::write) {
          ++adc.writes;
          if (!action.tx.empty()) {
            adc.configuration = action.tx[0] & 0x7f;  // RDY clears at once
          }
        } else if (action.operation == i2c::Operation::read) {
          ++adc.reads;
          const std::array<std::uint8_t, 3> bytes{
              static_cast<std::uint8_t>(static_cast<std::uint16_t>(adc.code) >>
                                        8),
              static_cast<std::uint8_t>(adc.code), adc.configuration};
          for (std::size_t i = 0; i < action.rx.size(); ++i) {
            action.rx[i] = bytes[i % 3];
          }
        }
        ++completed;
      }
      callback(i2c::Result{status, completed, actions});
      return hal::Status::ok;
    }

    static hal::Status Start(void* owner, std::size_t index,
                             std::span<const i2c::Action> actions,
                             i2c::Callback callback,
                             std::optional<hal::Duration>) {
      auto& self = *static_cast<SimI2c*>(owner);
      return self.Run(self.devices_[index], actions, callback);
    }

    static constexpr i2c::Device::Operations kOperations{
        Start, [](void*, std::size_t) { return hal::Statistics{}; },
        [](void*, std::size_t) {}};

    std::array<i2c::Address, N> devices_;
  };

}  // namespace testing_remote
