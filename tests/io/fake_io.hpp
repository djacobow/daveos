#pragma once

// Simulated MCU lines and an analog converter for host tests of generated
// signals (tests/io/app.io.yaml).

// clang-format off
/* daveos-io-binding/1
compatible: test/fake-mcu
description: Host MCU with eight simulated lines.
driver:
  type: testing_io::FakeMcu
  init: "{}"
resources: {pins: [PA0-PA7], instances: [I2C1, ETH]}
provides:
  gpio:
    interface: gpio
    names: [PA0-PA7]
    capabilities: {line: immediate, switchable: true, open_drain: true, readback: true, glitch_free: true}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/fake-adc
description: Host two-channel 12-bit converter; the test finishes conversions.
driver:
  type: testing_io::FakeAdc
  init: "{}"
consumes:
  bus: {interface: i2c, attachment: {address: {min: 0x48, max: 0x4b}}}
provides:
  ch:
    interface: analog-in
    count: 2
    capabilities: {bits: 12, signed: false, full_scale: 4.096 V, conversion_time: 1 ms, sample_transactions: 2, sample_bytes: 4 bytes}
*/
// clang-format on

#include <array>
#include <optional>

#include "io/analog.hpp"
#include "io/gpio.hpp"

namespace testing_io {

  struct FakeLineState {
    daveos::io::gpio::Mode mode = daveos::io::gpio::Mode::input;
    daveos::io::gpio::Level latch = daveos::io::gpio::Level::low;
    daveos::io::gpio::Level input = daveos::io::gpio::Level::low;
  };

  inline std::array<FakeLineState, 8> fake_lines{};

  struct FakeMcu {
    template <char Port, unsigned Index>
    static daveos::io::gpio::Line line() {
      static_assert(Port == 'A' && Index < 8);
      return daveos::io::gpio::Line{&kOperations<Index>};
    }

   private:
    template <unsigned Index>
    static void Set(daveos::io::gpio::Level level) {
      fake_lines[Index].latch = level;
    }

    template <unsigned Index>
    static daveos::io::gpio::Level Get() {
      const auto& line = fake_lines[Index];
      return line.mode == daveos::io::gpio::Mode::output ? line.latch
                                                         : line.input;
    }

    template <unsigned Index>
    static daveos::hal::Status Configure(daveos::io::gpio::Mode mode) {
      fake_lines[Index].mode = mode;
      return daveos::hal::Status::ok;
    }

    template <unsigned Index>
    static constexpr daveos::io::gpio::Line::Operations kOperations{
        Set<Index>, Get<Index>, Configure<Index>};
  };

  class FakeAdc {
   public:
    daveos::io::analog::In channel(std::size_t index) {
      return {this, index, &kOperations};
    }

    // Completes channel `index`'s requested conversion.
    void finish(std::size_t index, std::int32_t code, std::uint64_t at) {
      done[index] =
          daveos::io::analog::Sample{daveos::hal::Status::ok, code, at};
    }

    std::array<bool, 2> requested{};
    std::array<std::optional<daveos::io::analog::Sample>, 2> done{};

   private:
    static daveos::hal::Status Request(void* owner, std::size_t index) {
      auto& adc = *static_cast<FakeAdc*>(owner);
      adc.requested[index] = true;
      adc.done[index].reset();
      return daveos::hal::Status::ok;
    }

    static std::optional<daveos::io::analog::Sample> Result(void* owner,
                                                            std::size_t index) {
      return static_cast<FakeAdc*>(owner)->done[index];
    }

    static constexpr daveos::io::analog::In::Operations kOperations{Request,
                                                                    Result};
  };

}  // namespace testing_io
