#include "drivers/mcp3425.h"

#include "hal/controller.hpp"
#include "platform/fake/bus.hpp"
#include "support.hpp"

namespace {
  namespace hal = tasuki::hal;
  namespace i2c = hal::i2c;
  namespace fake = tasuki::platform::fake;

  struct Fixture {
    fake::BusClock<> clock;
    fake::BusCritical critical;
    fake::I2cBus backend;
    hal::Controller<fake::I2cBus, fake::BusClock<>, fake::BusCritical, 1> bus{
        backend, clock, critical, {{{{0x68}, 100000}}}};
    tasuki::drivers::Mcp3425 adc{bus.device<0>()};
    std::array<std::uint8_t, 1> config{0x88};
    std::array<std::uint8_t, 3> receive{};
    std::uint64_t driver_offset = 0;

    Fixture() { REQUIRE(bus.init() == hal::Status::ok); }

    void tick() {
      adc.tick(clock.now() + driver_offset);
      std::size_t count = 0;
      while (backend.take_pending()) {
        REQUIRE(++count < 100);
        bus.interrupt();
      }
      clock.advance(1000);
      while (auto due = clock.take_due()) {
        due();
      }
    }

    void run() {
      for (std::size_t i = 0; i < 300 && !adc.result(); ++i) {
        tick();
      }
      REQUIRE(adc.result());
      REQUIRE_FALSE(adc.busy());
    }
  };
}  // namespace

TEST_CASE("MCP3425 polls readiness and decodes signed 16-bit samples") {
  Fixture f;
  const auto raw = GENERATE(0u, 1u, 0x7fffu, 0x8000u, 0xffffu);
  const std::array<std::uint8_t, 3> busy{0, 0, 0x88};
  const std::array<std::uint8_t, 3> ready{static_cast<std::uint8_t>(raw >> 8),
                                          static_cast<std::uint8_t>(raw), 8};
  const std::array script{fake::I2cBus::Step{i2c::write(f.config)},
                          fake::I2cBus::Step{i2c::read(f.receive), busy},
                          fake::I2cBus::Step{i2c::read(f.receive), ready}};
  for (std::size_t repeat = 0; repeat < 2; ++repeat) {
    f.backend.script(script);
    REQUIRE(f.adc.request() == hal::Status::ok);
    REQUIRE(f.adc.request() == hal::Status::busy);
    REQUIRE_FALSE(f.adc.result());
    f.run();
    const auto code =
        static_cast<std::int32_t>(raw) - (raw >= 32768 ? 65536 : 0);
    REQUIRE(f.adc.result()->status == hal::Status::ok);
    REQUIRE(f.adc.result()->code == code);
    REQUIRE(f.adc.result()->microvolts == code * 125 / 2);
  }
}

TEST_CASE("MCP3425 reports transfer errors and configuration mismatch") {
  Fixture f;
  const auto failure = GENERATE(0, 1, 2, 3);
  const std::array<std::uint8_t, 3> wrong{0, 0, 0x18};
  const std::array script{
      fake::I2cBus::Step{i2c::write(f.config),
                         {},
                         failure == 0 ? hal::Status::nack : hal::Status::ok,
                         failure == 3},
      fake::I2cBus::Step{i2c::read(f.receive), wrong,
                         failure == 1 ? hal::Status::nack : hal::Status::ok}};
  f.backend.script(script);
  REQUIRE(f.adc.request() == hal::Status::ok);
  f.run();
  REQUIRE(f.adc.result()->status == (failure == 3 ? hal::Status::timeout
                                     : failure == 2
                                         ? hal::Status::response_mismatch
                                         : hal::Status::nack));
  REQUIRE(f.adc.result()->code == 0);
}

TEST_CASE(
    "MCP3425 conversion timeout retains in-flight buffers until completion") {
  Fixture f;
  const std::array<std::uint8_t, 3> busy{0, 0, 0x88};
  const std::array script{
      fake::I2cBus::Step{i2c::write(f.config)},
      fake::I2cBus::Step{i2c::read(f.receive), busy, hal::Status::ok, true}};
  f.backend.script(script);
  REQUIRE(f.adc.request() == hal::Status::ok);
  for (std::size_t i = 0; i < 8; ++i) {
    f.tick();
  }
  // Advance the driver's conversion clock independently of the HAL deadline.
  f.driver_offset = 300000;
  f.adc.tick(f.clock.now() + f.driver_offset);
  REQUIRE_FALSE(f.adc.result());
  REQUIRE(f.adc.request() == hal::Status::busy);
  f.run();
  REQUIRE(f.adc.result()->status == hal::Status::timeout);
}

TEST_CASE("MCP3425 times out a converter that never becomes ready") {
  Fixture f;
  const std::array<std::uint8_t, 3> busy{0, 0, 0x88};
  std::array<fake::I2cBus::Step, 64> script{};
  script[0] = {i2c::write(f.config)};
  for (std::size_t i = 1; i < script.size(); ++i) {
    script[i] = {i2c::read(f.receive), busy};
  }
  f.backend.script(script);
  REQUIRE(f.adc.request() == hal::Status::ok);
  f.run();
  REQUIRE(f.adc.result()->status == hal::Status::timeout);
  REQUIRE(f.clock.now() >= 250000);
}
