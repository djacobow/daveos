// drivers::Nca9555 against a simulated NCA9555: registers, internal pull-ups,
// and the fixture's P1.0-P1.2 wire, with injected bus failures.
#include "drivers/adapters/nca9555.hpp"

#include <algorithm>
#include <string>
#include <vector>

#include "drivers/nca9555.h"
#include "support.hpp"

namespace hal = tasuki::hal;
namespace i2c = tasuki::hal::i2c;
namespace gpio = tasuki::io::gpio;
using Level = gpio::Level;
using Direction = gpio::Direction;

namespace {
  // Register model. Inputs read the line: a driven output, the wired
  // partner's driven output, or the internal pull-up.
  struct Chip {
    std::uint16_t output = 0xffff, configuration = 0xffff;
    std::vector<std::pair<std::uint8_t, std::uint16_t>>
        writes;  // (register, value)
    std::size_t reads = 0;
    std::size_t fail = 0;  // fail this many transfers with timeout
    bool wired = true;     // the fixture's resistor between P1.0 and P1.2
    bool busy = false;     // reject submissions
    static constexpr std::size_t kA = 8, kB = 10;  // P1.0 and P1.2

    bool driven(std::size_t line) const {
      return !(configuration & (1u << line));
    }

    std::uint16_t input() const {
      std::uint16_t value = 0;
      for (std::size_t line = 0; line < 16; ++line) {
        bool high = true;  // pull-up
        if (driven(line)) {
          high = output & (1u << line);
        } else if (wired && line == kA && driven(kB)) {
          high = output & (1u << kB);
        } else if (wired && line == kB && driven(kA)) {
          high = output & (1u << kA);
        }
        value |= high ? (1u << line) : 0;
      }
      return value;
    }

    void power_cycle() { output = configuration = 0xffff; }

    std::uint16_t& reg(std::uint8_t command) {
      return command == 0x02 ? output : configuration;
    }

    hal::Status Transfer(std::span<const i2c::Action> actions) {
      if (fail) {
        --fail;
        return hal::Status::timeout;
      }
      const auto& write = actions[0];
      const std::uint8_t command = write.tx[0];
      if (actions.size() == 1) {  // command + two data bytes
        const auto value =
            static_cast<std::uint16_t>(write.tx[1] | (write.tx[2] << 8));
        reg(command) = value;
        writes.push_back({command, value});
        return hal::Status::ok;
      }
      REQUIRE(command == 0x00);
      const auto value = input();
      actions[1].rx[0] = value & 0xff;
      actions[1].rx[1] = value >> 8;
      ++reads;
      return hal::Status::ok;
    }

    static hal::Status Start(void* self, std::size_t,
                             std::span<const i2c::Action> a,
                             i2c::Callback callback,
                             std::optional<hal::Duration>) {
      auto& chip = *static_cast<Chip*>(self);
      if (chip.busy) {
        return hal::Status::busy;
      }
      callback({chip.Transfer(a), a.size(), a});
      return hal::Status::ok;
    }

    static hal::Statistics Statistics(void*, std::size_t) { return {}; }

    static void Clear(void*, std::size_t) {}

    static constexpr i2c::Device::Operations kOps{Start, Statistics, Clear};

    i2c::Device device() { return {this, 0, &kOps}; }
  };

  struct Fixture {
    testing::Fake platform;
    Chip chip;
    tasuki::drivers::Nca9555<testing::Fake> expander{platform, chip.device()};
    gpio::Pin a = expander.pin(Chip::kA), b = expander.pin(Chip::kB);

    // Each tick is 1 ms, like the io runtime's task.
    void run(std::size_t ticks) {
      for (std::size_t i = 0; i < ticks; ++i) {
        platform.advance(1000);
        expander.tick(platform.now());
      }
    }

    std::optional<Level> level(const gpio::Pin& pin) {
      const auto sample = pin.read();
      return sample.last ? std::optional{sample.last->level} : std::nullopt;
    }
  };
}  // namespace

TEST_CASE("NCA9555 starts from the power-on state and samples") {
  Fixture f;
  // Never sampled: no level and no age (D7), not a zero or a boot-time age.
  CHECK_FALSE(f.a.read().last);
  CHECK(f.a.read().status == hal::Status::not_initialized);
  CHECK(f.a.pending());
  f.run(10);
  CHECK(f.chip.writes == std::vector<std::pair<std::uint8_t, std::uint16_t>>{
                             {0x02, 0xffff}, {0x06, 0xffff}});
  CHECK(f.expander.ready());
  CHECK(f.level(f.a) == Level::high);  // pull-ups
  CHECK(f.a.direction() == Direction::input);
  CHECK_FALSE(f.a.pending());
  CHECK(f.a.read().status == hal::Status::ok);
  const auto reads = f.chip.reads;
  f.run(25);
  CHECK(f.chip.reads >= reads + 2);  // 10 ms sampling
  CHECK(f.a.read().last->age < 10000);
}

TEST_CASE("NCA9555 loopback through the fixture wire, both directions") {
  Fixture f;
  f.run(10);
  for (auto [out, in] : {std::pair{f.a, f.b}, std::pair{f.b, f.a}}) {
    REQUIRE(in.set_direction(Direction::input) == hal::Status::ok);
    REQUIRE(out.set_direction(Direction::output, Level::low) ==
            hal::Status::ok);
    CHECK(out.pending());
    f.run(15);
    CHECK_FALSE(out.pending());
    CHECK(out.direction() == Direction::output);
    CHECK(f.level(in) == Level::low);
    REQUIRE(out.write(Level::high) == hal::Status::ok);
    f.run(15);
    CHECK(f.level(in) == Level::high);
    REQUIRE(out.write(Level::low) == hal::Status::ok);
    f.run(15);
    CHECK(f.level(in) == Level::low);
  }
}

TEST_CASE("NCA9555 never glitches a line changing direction") {
  Fixture f;
  f.run(10);
  f.chip.writes.clear();
  // Becoming an output: the level is written before the driver is enabled.
  REQUIRE(f.a.set_direction(Direction::output, Level::low) == hal::Status::ok);
  f.run(10);
  REQUIRE(f.chip.writes.size() == 2);
  CHECK(f.chip.writes[0] ==
        std::pair<std::uint8_t, std::uint16_t>{0x02, 0xfeff});
  CHECK(f.chip.writes[1] ==
        std::pair<std::uint8_t, std::uint16_t>{0x06, 0xfeff});
  // Becoming an input while its output value also changes: release first.
  f.chip.writes.clear();
  REQUIRE(f.a.write(Level::high) == hal::Status::ok);
  REQUIRE(f.a.set_direction(Direction::input) == hal::Status::ok);
  f.run(10);
  REQUIRE(f.chip.writes.size() >= 2);
  CHECK(f.chip.writes[0] ==
        std::pair<std::uint8_t, std::uint16_t>{0x06, 0xffff});
  CHECK(f.chip.writes[1] ==
        std::pair<std::uint8_t, std::uint16_t>{0x02, 0xffff});
}

TEST_CASE("NCA9555 recovery re-applies the commanded state, not a default") {
  Fixture f;
  f.run(10);
  REQUIRE(f.a.set_direction(Direction::output, Level::low) == hal::Status::ok);
  f.run(10);
  REQUIRE(f.level(f.b) == Level::low);
  // The chip loses power (back to all inputs) and the bus fails for a while.
  f.chip.power_cycle();
  f.chip.fail = 3;
  f.run(15);
  CHECK(f.expander.faulted());
  CHECK(f.a.pending());  // hardware state unknown until rewritten
  CHECK(f.b.read().status == hal::Status::timeout);
  CHECK(f.b.read().last);  // the last good sample keeps ageing
  const auto generation = f.expander.generation();
  f.run(400);  // retries 100 ms apart until the failures clear
  CHECK_FALSE(f.expander.faulted());
  CHECK(f.expander.generation() == generation + 1);
  CHECK_FALSE(f.a.pending());
  CHECK(f.chip.output == 0xfeff);
  CHECK(f.chip.configuration == 0xfeff);
  CHECK(f.level(f.b) == Level::low);
}

TEST_CASE("NCA9555 retries a busy controller without faulting") {
  Fixture f;
  f.chip.busy = true;
  f.run(5);
  CHECK_FALSE(f.expander.faulted());
  CHECK(f.chip.writes.empty());
  f.chip.busy = false;
  f.run(10);
  CHECK(f.expander.ready());
}

TEST_CASE("NCA9555 rejects malformed requests") {
  Fixture f;
  CHECK(f.a.set_direction(Direction::output) == hal::Status::invalid_argument);
  auto bad = f.expander.pin(16);
  CHECK(bad.write(Level::low) == hal::Status::invalid_argument);
  CHECK(bad.read().status == hal::Status::invalid_argument);
  CHECK(gpio::Pin{}.write(Level::low) == hal::Status::not_initialized);
}

namespace {
  // Runs `exp loopback 8 10` with the expander and module ticked together
  // every 1 ms, as the console does. Returns the logged lines.
  std::vector<std::string> RunLoopback(bool wired) {
    Fixture f;
    f.chip.wired = wired;
    testing::Sink sink;
    tasuki::drivers::ExpanderModule<testing::Event, testing::Fake,
                                    decltype(f.expander)>
        module{f.platform, f.expander};
    auto logger = testing::core::make_logger(
        f.platform, testing::core::SubscriberList{sink.subscriber()});
    auto scheduler = testing::core::make_scheduler<testing::Event>(
        f.platform, testing::core::ModuleList{&module}, logger);
    REQUIRE(scheduler.init() == testing::core::Status::ok);
    f.run(10);
    REQUIRE(module.Loopback(8, 10) == testing::core::Status::ok);
    CHECK(module.Loopback(8, 10) == testing::core::Status::busy);
    for (std::size_t i = 0; i < 400; ++i) {
      f.run(1);
      module.Tick();
      while (logger.dispatch()) {
      }
    }
    // Both lines end as inputs.
    CHECK(f.chip.configuration == 0xffff);
    std::vector<std::string> lines;
    for (const auto& record : sink.records) {
      lines.push_back(record.message);
    }
    return lines;
  }

  bool Has(const std::vector<std::string>& lines, const std::string& text) {
    return std::any_of(lines.begin(), lines.end(), [&](const auto& line) {
      return line.find(text) != std::string::npos;
    });
  }
}  // namespace

TEST_CASE("exp loopback passes through the wire and fails without it") {
  const auto passed = RunLoopback(true);
  const auto failed = RunLoopback(false);
#if TASUKI_LOGGING
  CHECK(Has(passed, "exp loopback 8<->10: pass"));
  CHECK(Has(failed, "exp loopback 8<->10: fail"));
  // Unwired, the input floats high on its pull-up at the first low step.
  CHECK(Has(failed, "loopback P1.0->P1.2 step 0: fail (high)"));
#else
  (void)passed;
  (void)failed;
#endif
}
