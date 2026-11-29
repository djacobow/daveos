// io::Signals with simulated MCU lines, deferred pins and an analog channel:
// never-read signals, ages, polarity, outputs and confirmation, modes,
// conversion, range, filtering, views and untyped access.
#include <array>
#include <cmath>
#include <cstring>

#include "io/convert.hpp"
#include "io/signal.hpp"
#include "support.hpp"

namespace core = daveos::core;
namespace hal = daveos::hal;
namespace io = daveos::io;
namespace gpio = io::gpio;
namespace units = io::units;
using Level = gpio::Level;
using io::Mode;
using io::SampleStatus;
using io::Status;

namespace {
  // An MCU line: register-level state, recording the order of set/configure.
  struct LineState {
    gpio::Mode mode = gpio::Mode::input;
    Level latch = Level::low;
    Level input = Level::low;  // what the pin reads while an input
    bool glitch = false;       // became an output before its level was set
    bool set_since = false;
    int configures = 0;
  };

  template <int N>
  struct FakeLine {
    static inline LineState state;

    static void Set(Level level) {
      state.latch = level;
      state.set_since = true;
    }

    static Level Get() {
      return state.mode == gpio::Mode::output ? state.latch : state.input;
    }

    static hal::Status Configure(gpio::Mode mode) {
      if (mode == gpio::Mode::output && state.mode != gpio::Mode::output &&
          !state.set_since) {
        state.glitch = true;
      }
      state.mode = mode;
      state.set_since = false;
      ++state.configures;
      return hal::Status::ok;
    }

    static constexpr gpio::Line::Operations kOps{Set, Get, Configure};

    static gpio::Line line() {
      state = {};
      return gpio::Line{&kOps};
    }
  };

  // Deferred pins: requests are applied only when the test calls apply().
  struct FakePins {
    struct Line {
      std::optional<gpio::Direction> direction;  // confirmed
      Level level = Level::low;                  // confirmed output
      gpio::Direction wanted = gpio::Direction::input;
      Level wanted_level = Level::low;
      bool pending = false;
      std::optional<gpio::Reading> sample;
      hal::Status status = hal::Status::ok;
    };

    std::array<Line, 2> lines{};

    gpio::Pin pin(std::size_t index) { return {this, index, &kOps}; }

    void apply() {
      for (auto& line : lines) {
        if (line.pending) {
          line.direction = line.wanted;
          line.level = line.wanted_level;
          line.pending = false;
        }
      }
    }

    static hal::Status Write(void* owner, std::size_t i, Level level) {
      auto& line = static_cast<FakePins*>(owner)->lines[i];
      line.wanted_level = level;
      line.pending = true;
      return hal::Status::ok;
    }

    static hal::Status Direction(void* owner, std::size_t i,
                                 gpio::Direction direction,
                                 std::optional<Level> level) {
      auto& line = static_cast<FakePins*>(owner)->lines[i];
      line.wanted = direction;
      if (level) {
        line.wanted_level = *level;
      }
      line.pending = true;
      return hal::Status::ok;
    }

    static gpio::Sample Read(void* owner, std::size_t i) {
      const auto& line = static_cast<FakePins*>(owner)->lines[i];
      return {line.status, line.sample};
    }

    static std::optional<gpio::Direction> Confirmed(void* owner,
                                                    std::size_t i) {
      return static_cast<FakePins*>(owner)->lines[i].direction;
    }

    static bool Pending(void* owner, std::size_t i) {
      return static_cast<FakePins*>(owner)->lines[i].pending;
    }

    static constexpr gpio::Pin::Operations kOps{Write, Direction, Read,
                                                Confirmed, Pending};
  };

  // One analog channel: request() is accepted unless busy; the test
  // finishes a conversion with finish().
  struct FakeAdc {
    bool busy = false, requested = false;
    std::optional<io::analog::Sample> done;
    int requests = 0;

    io::analog::In channel(std::size_t index) { return {this, index, &kOps}; }

    void finish(hal::Status status, std::int32_t code, core::Time at) {
      done = io::analog::Sample{status, code, at};
      requested = false;
    }

    static hal::Status Request(void* owner, std::size_t) {
      auto& adc = *static_cast<FakeAdc*>(owner);
      if (adc.busy || adc.requested) {
        return hal::Status::busy;
      }
      ++adc.requests;
      adc.requested = true;
      adc.done.reset();
      return hal::Status::ok;
    }

    static std::optional<io::analog::Sample> Result(void* owner, std::size_t) {
      return static_cast<FakeAdc*>(owner)->done;
    }

    static constexpr io::analog::In::Operations kOps{Request, Result};
  };

  constexpr io::convert::Scale<units::kVoltage, units::kVoltage> kDouble{
      .factor = 2.0f};

  float Doubled(float x) { return io::convert::Run<kDouble>(x); }

  using io::Direction;
  using io::Kind;
  constexpr unsigned kVoltsViews =
      io::views::raw | io::views::volts | io::views::floating;

  // 0 button (in, level, line), 1 led (out, bool active low, line,
  // readback), 2 probe (in, quantity V, analog, x2, range, ewma), 3 sense
  // (inout level, line), 4 relay (out bool, pin), 5 remote (inout, pin),
  // 6 code (in int, analog).
  constexpr std::array<io::SignalInfo, 7> kInfo{{
      {.path = "button",
       .id = 1,
       .direction = Direction::in,
       .kind = Kind::level,
       .period_us = 10000,
       .configure_line = true,
       .line_mode = gpio::Mode::pull_up},
      {.path = "led",
       .id = 2,
       .direction = Direction::out,
       .kind = Kind::boolean,
       .period_us = 50000,
       .views = io::views::level | io::views::readback,
       .active_low = true,
       .configure_line = true,
       .line_mode = gpio::Mode::output},
      {.path = "probe",
       .id = 3,
       .direction = Direction::in,
       .kind = Kind::quantity,
       .period_us = 100000,
       .views = kVoltsViews,
       .volts_per_code = 0.0000625f,
       .convert = Doubled,
       .filtered = true,
       .alpha = 0.5f,
       .has_range = true,
       .range_low = -1.0f,
       .range_high = 3.0f,
       .unit = "mV",
       .unit_scale = 0.001f},
      {.path = "sense",
       .id = 4,
       .direction = Direction::inout,
       .kind = Kind::level,
       .period_us = 10000},
      {.path = "relay",
       .id = 5,
       .direction = Direction::out,
       .kind = Kind::boolean},
      {.path = "remote",
       .id = 6,
       .direction = Direction::inout,
       .kind = Kind::level,
       .period_us = 10000},
      {.path = "code",
       .id = 7,
       .direction = Direction::in,
       .kind = Kind::sint,
       .period_us = 100000,
       .views = io::views::raw},
  }};

  constexpr io::InputRef<Level> button{0};
  constexpr io::OutputRef<bool, io::views::level | io::views::readback> led{1};
  constexpr io::InputRef<units::Volts, kVoltsViews> probe{2};
  constexpr io::InoutRef<Level> sense{3};
  constexpr io::OutputRef<bool> relay{4};
  constexpr io::InoutRef<Level> remote{5};
  constexpr io::InputRef<std::int32_t, io::views::raw> code{6};

  struct Fixture {
    testing::Fake platform;
    FakePins pins;
    FakeAdc adc, adc2;
    std::array<io::Channel, 7> channels{
        io::Channel{FakeLine<0>::line()}, io::Channel{FakeLine<1>::line()},
        io::Channel{adc.channel(0)},      io::Channel{FakeLine<3>::line()},
        io::Channel{pins.pin(0)},         io::Channel{pins.pin(1)},
        io::Channel{adc2.channel(0)}};
    std::array<io::SignalState, 7> state{};
    io::Signals<testing::Fake> signals{kInfo, channels, state, platform};

    void tick() { signals.tick(platform.now()); }

    void advance(core::Time us) {
      platform.advance(us);
      tick();
    }
  };

  bool Near(float a, float b) { return std::fabs(a - b) < 1e-4f; }
}  // namespace

TEST_CASE("a never-read input has no value and no age") {
  Fixture f;
  f.signals.init();
  CHECK(FakeLine<0>::state.mode == gpio::Mode::pull_up);  // line mode applied
  const auto before = f.signals.read(button);
  CHECK(before.status == SampleStatus::not_attempted);
  CHECK_FALSE(before.last);
  FakeLine<0>::state.input = Level::high;
  f.platform.advance(1000);
  f.tick();
  auto sample = f.signals.read(button);
  REQUIRE(sample.last);
  CHECK(sample.status == SampleStatus::ok);
  CHECK(sample.last->value == Level::high);
  CHECK(sample.last->age == 0);
  // Age is measured at read(), from capture; nothing is resampled early.
  f.platform.advance(4000);
  FakeLine<0>::state.input = Level::low;
  f.tick();
  sample = f.signals.read(button);
  CHECK(sample.last->value == Level::high);
  CHECK(sample.last->age == 4000);
  f.advance(6000);  // the 10 ms period elapsed
  CHECK(f.signals.read(button).last->value == Level::low);
}

TEST_CASE("an MCU output latches its level before it drives") {
  Fixture f;
  f.signals.init();
  CHECK_FALSE(f.signals.read(led).last);      // never written: no value
  CHECK(FakeLine<1>::state.configures == 0);  // left at its reset state
  REQUIRE(f.signals.write(led, true) == Status::ok);
  CHECK(FakeLine<1>::state.latch == Level::low);  // active low
  CHECK(FakeLine<1>::state.mode == gpio::Mode::output);
  CHECK_FALSE(FakeLine<1>::state.glitch);
  const auto written = f.signals.read(led);
  REQUIRE(written.last);
  CHECK(written.last->value == true);
  // Readback samples the pin on the signal's period.
  CHECK_FALSE(f.signals.read_back(led).last);
  f.tick();
  REQUIRE(f.signals.read_back(led).last);
  CHECK(f.signals.read_back(led).last->value == true);
  REQUIRE(f.signals.write(led, false) == Status::ok);
  CHECK(FakeLine<1>::state.latch == Level::high);
  CHECK(FakeLine<1>::state.configures == 1);  // configured once
}

TEST_CASE("a deferred output reports its last confirmed write") {
  Fixture f;
  f.signals.init();
  REQUIRE(f.signals.write(relay, true) == Status::ok);
  CHECK(f.signals.pending(relay));
  CHECK_FALSE(f.signals.read(relay).last);  // not yet confirmed
  CHECK(f.pins.lines[0].wanted == gpio::Direction::output);
  CHECK(f.pins.lines[0].wanted_level == Level::high);
  f.tick();
  CHECK(f.signals.pending(relay));
  f.pins.apply();
  f.platform.advance(500);
  f.tick();
  CHECK_FALSE(f.signals.pending(relay));
  REQUIRE(f.signals.read(relay).last);
  CHECK(f.signals.read(relay).last->value == true);
  // The next write is a plain level write, still deferred.
  REQUIRE(f.signals.write(relay, false) == Status::ok);
  CHECK(f.signals.read(relay).last->value == true);
  f.pins.apply();
  f.tick();
  CHECK(f.signals.read(relay).last->value == false);
}

TEST_CASE("inout modes: requests, wrong mode, and readings restart") {
  Fixture f;
  f.signals.init();
  // An immediate line confirms at once.
  CHECK(FakeLine<3>::state.mode == gpio::Mode::input);
  CHECK(f.signals.mode(sense).confirmed == Mode::in);
  CHECK(f.signals.write(sense, Level::high) == Status::wrong_mode);
  CHECK(f.signals.set_mode(sense, Mode::out) == Status::invalid_argument);
  FakeLine<3>::state.input = Level::high;
  f.tick();
  REQUIRE(f.signals.read(sense).last);
  REQUIRE(f.signals.set_mode(sense, Mode::out, Level::low) == Status::ok);
  CHECK_FALSE(FakeLine<3>::state.glitch);
  CHECK(f.signals.mode(sense).confirmed == Mode::out);
  // The sampled input is gone; the commanded output is the reading now.
  REQUIRE(f.signals.read(sense).last);
  CHECK(f.signals.read(sense).last->value == Level::low);
  CHECK(f.signals.write(sense, Level::high) == Status::ok);
  CHECK(FakeLine<3>::state.latch == Level::high);
  REQUIRE(f.signals.set_mode(sense, Mode::in) == Status::ok);
  CHECK_FALSE(f.signals.read(sense).last);
  CHECK(f.signals.read(sense).status == SampleStatus::not_attempted);

  // A deferred pin: the mode is a request until the provider applies it.
  CHECK(f.signals.mode(remote).commanded == Mode::in);
  CHECK_FALSE(f.signals.mode(remote).confirmed);
  CHECK(f.signals.set_mode(remote, Mode::out, Level::high) == Status::busy);
  f.pins.apply();
  f.tick();
  CHECK(f.signals.mode(remote).confirmed == Mode::in);
  REQUIRE(f.signals.set_mode(remote, Mode::out, Level::high) == Status::ok);
  CHECK(f.signals.mode(remote).commanded == Mode::out);
  CHECK(f.signals.mode(remote).confirmed == Mode::in);
  CHECK(f.signals.write(remote, Level::low) == Status::wrong_mode);
  f.pins.apply();
  f.tick();
  CHECK(f.signals.mode(remote).confirmed == Mode::out);
  CHECK(f.signals.read(remote).last->value == Level::high);
}

TEST_CASE("an analog quantity converts, filters and rejects out-of-range") {
  Fixture f;
  f.signals.init();
  f.tick();
  CHECK(f.adc.requests == 1);
  CHECK(f.signals.read(probe).status == SampleStatus::not_attempted);
  f.adc.finish(hal::Status::ok, 8000, 1234);  // 0.5 V at the pin, x2 = 1 V
  f.platform.advance(2000);
  f.tick();
  auto sample = f.signals.read(probe);
  REQUIRE(sample.last);
  CHECK(Near(sample.last->value.si(), 1.0f));
  CHECK(sample.last->age == f.platform.now() - 1234);  // from capture
  CHECK(f.signals.read_raw(probe).last->value == 8000);
  CHECK(Near(f.signals.read_volts(probe).last->value.si(), 0.5f));
  // The filter halves each step.
  f.advance(100000);
  f.adc.finish(hal::Status::ok, 16000, f.platform.now());
  f.tick();
  CHECK(Near(f.signals.read(probe).last->value.si(), 1.5f));
  // Out of range: status changes, last is kept, raw shows the offender.
  f.advance(100000);
  f.adc.finish(hal::Status::ok, 32000, f.platform.now());  // 4 V
  f.tick();
  CHECK(f.signals.read(probe).status == SampleStatus::out_of_range);
  CHECK(Near(f.signals.read(probe).last->value.si(), 1.5f));
  CHECK(f.signals.read_raw(probe).last->value == 32000);
  // A failed conversion keeps the last good reading, which keeps ageing.
  f.advance(100000);
  f.adc.finish(hal::Status::nack, 0, f.platform.now());
  f.tick();
  sample = f.signals.read(probe);
  CHECK(sample.status == SampleStatus::device_error);
  CHECK(Near(sample.last->value.si(), 1.5f));
  CHECK(sample.last->age >= 200000);
}

TEST_CASE("a busy converter is retried; raw codes are exact integers") {
  Fixture f;
  f.adc2.busy = true;
  f.tick();
  f.tick();
  CHECK(f.adc2.requests == 0);
  f.adc2.busy = false;
  f.tick();
  CHECK(f.adc2.requests == 1);
  f.adc2.finish(hal::Status::ok, -5, f.platform.now());
  f.tick();
  CHECK(f.signals.read(code).last->value == -5);
}

TEST_CASE("untyped access checks kind, direction and mode") {
  Fixture f;
  f.signals.init();
  CHECK(f.signals.write_any(0, io::Value{Level::high}) ==
        Status::invalid_argument);  // an input
  CHECK(f.signals.write_any(1, io::Value{Level::high}) ==
        Status::invalid_argument);  // led is bool
  CHECK(f.signals.write_any(1, io::Value{true}) == Status::ok);
  CHECK(f.signals.write_any(3, io::Value{Level::high}) == Status::wrong_mode);
  CHECK(f.signals.set_mode_any(3, Mode::out, std::nullopt) ==
        Status::invalid_argument);
  CHECK(f.signals.set_mode_any(3, Mode::out, io::Value{Level::low}) ==
        Status::ok);
  CHECK(f.signals.find("probe") == 2u);
  CHECK_FALSE(f.signals.find("nope"));
  const auto any = f.signals.read_any(1);
  REQUIRE(any.last);
  CHECK(std::get<bool>(any.last->value));
}

TEST_CASE("values format in their display unit") {
  std::array<char, 32> text{};
  io::FormatValue(text.data(), text.size(), kInfo[2],
                  io::Value{io::QuantityValue{1.2345f}});
  CHECK(std::string{text.data()} == "1234.50 mV");
  io::FormatValue(text.data(), text.size(), kInfo[2],
                  io::Value{io::QuantityValue{-0.0005f}});
  CHECK(std::string{text.data()} == "-0.500000 mV");
  constexpr io::SignalInfo celsius{.path = "t",
                                   .id = 0,
                                   .direction = Direction::in,
                                   .kind = Kind::quantity,
                                   .unit = "degC",
                                   .unit_offset = 273.15f};
  io::FormatValue(text.data(), text.size(), celsius,
                  io::Value{io::QuantityValue{298.15f}});
  CHECK(std::string{text.data()} == "25.0000 degC");
  io::FormatValue(text.data(), text.size(), kInfo[1], io::Value{true});
  CHECK(std::string{text.data()} == "true");
  io::FormatValue(text.data(), text.size(), kInfo[0], io::Value{Level::high});
  CHECK(std::string{text.data()} == "high");
}

TEST_CASE("a bool signal's level view applies its polarity") {
  Fixture f;
  REQUIRE(f.signals.write(led, true) == Status::ok);
  CHECK(f.signals.read_level(led).last->value == Level::low);  // active low
}

namespace {
  // One DAC channel: requests land when the test calls apply(); readback
  // reports what landed.
  struct FakeDac {
    std::optional<std::uint32_t> wanted, held;
    core::Time at = 0;

    io::analog::Out channel(std::size_t index) { return {this, index, &kOps}; }

    void apply(core::Time now) {
      if (wanted) {
        held = wanted;
        at = now;
      }
    }

    static hal::Status Write(void* owner, std::size_t, std::uint32_t code) {
      static_cast<FakeDac*>(owner)->wanted = code;
      return hal::Status::ok;
    }

    static bool Pending(void* owner, std::size_t) {
      const auto& dac = *static_cast<FakeDac*>(owner);
      return dac.wanted != dac.held;
    }

    static std::optional<io::analog::Sample> Readback(void* owner,
                                                      std::size_t) {
      const auto& dac = *static_cast<FakeDac*>(owner);
      if (!dac.held) {
        return std::nullopt;
      }
      return io::analog::Sample{hal::Status::ok,
                                static_cast<std::int32_t>(*dac.held), dac.at};
    }

    static constexpr io::analog::Out::Operations kOps{Write, Pending, Readback};
  };

  // percent -> volts: 0 % is 0.4 V, 100 % is 1.7288 V (as in the design).
  constexpr io::convert::Linear<units::kDimensionless, units::kVoltage> kValve{
      .gain = 1.3288f, .offset = 0.4f};

  float Valve(float x) { return io::convert::Run<kValve>(x); }

  float ValveBack(float y) { return io::convert::Inverse<kValve>(y); }

  // 0 valve (quantity, percent, readback), 1 code (raw uint).
  constexpr std::array<io::SignalInfo, 2> kDacInfo{{
      {.path = "valve",
       .id = 1,
       .direction = Direction::out,
       .kind = Kind::quantity,
       .period_us = 100000,
       .views = io::views::readback,
       .volts_per_code = 0.001f,  // 4.096 V / 4096
       .convert = Valve,
       .inverse = ValveBack,
       .max_code = 4095,
       .has_range = true,
       .range_low = 0.0f,
       .range_high = 1.0f,
       .unit = "percent",
       .unit_scale = 0.01f},
      {.path = "code",
       .id = 2,
       .direction = Direction::out,
       .kind = Kind::uint,
       .max_code = 4095},
  }};

  using Percent = units::Quantity<units::kDimensionless>;
  constexpr io::OutputRef<Percent, io::views::readback> valve{0};
  constexpr io::OutputRef<std::uint32_t> dac_code{1};
}  // namespace

TEST_CASE("an analog output writes codes through its pipeline, with readback") {
  testing::Fake platform;
  FakeDac dac_a, dac_b;
  std::array<io::Channel, 2> channels{io::Channel{dac_a.channel(0)},
                                      io::Channel{dac_b.channel(1)}};
  std::array<io::SignalState, 2> state{};
  io::Signals<testing::Fake> signals{kDacInfo, channels, state, platform};
  signals.init();
  CHECK_FALSE(signals.read(valve).last);  // never written
  // 50 % -> 0.4 + 0.6644 = 1.0644 V -> code 1064 (1 mV per code).
  REQUIRE(signals.write(valve, Percent{0.5f}) == io::Status::ok);
  CHECK(dac_a.wanted == 1064u);
  CHECK(signals.pending(valve));
  CHECK_FALSE(signals.read(valve).last);  // not yet confirmed
  platform.advance(1000);
  dac_a.apply(platform.now());
  signals.tick(platform.now());
  CHECK_FALSE(signals.pending(valve));
  REQUIRE(signals.read(valve).last);
  CHECK(signals.read(valve).last->value.si() == 0.5f);
  // Readback: the code back through the inverse pipeline (quantized).
  platform.advance(100000);
  signals.tick(platform.now());
  REQUIRE(signals.read_back(valve).last);
  CHECK(std::abs(signals.read_back(valve).last->value.si() - 0.5f) < 0.001f);
  // Out of the declared range: rejected, never clamped.
  CHECK(signals.write(valve, Percent{1.5f}) == io::Status::invalid_argument);
  CHECK(dac_a.wanted == 1064u);
  // Raw codes as given, up to the channel's maximum.
  CHECK(signals.write(dac_code, 4096u) == io::Status::invalid_argument);
  REQUIRE(signals.write(dac_code, 4095u) == io::Status::ok);
  CHECK(dac_b.wanted == 4095u);
  CHECK(signals.write_any(1, io::Value{io::QuantityValue{1.0f}}) ==
        io::Status::invalid_argument);  // a uint signal
}

TEST_CASE(
    "on-chip lines start before devices; outputs take their start level") {
  // power: an early MCU output starting asserted (active high); reset_n: an
  // early MCU output starting low (level kind); relay: an expander pin
  // starting off, applied only with the other signals, after the providers.
  static constexpr std::array<io::SignalInfo, 3> kStart{{
      {.path = "power",
       .id = 1,
       .direction = Direction::out,
       .kind = Kind::boolean,
       .configure_line = true,
       .line_mode = gpio::Mode::output,
       .early = true,
       .has_initial = true,
       .initial = true,
       .settle_us = 10000},
      {.path = "reset_n",
       .id = 2,
       .direction = Direction::out,
       .kind = Kind::level,
       .configure_line = true,
       .line_mode = gpio::Mode::output,
       .early = true,
       .has_initial = true,
       .initial = false},
      {.path = "relay",
       .id = 3,
       .direction = Direction::out,
       .kind = Kind::boolean,
       .active_low = true,
       .has_initial = true,
       .initial = false},
  }};
  testing::Fake platform;
  FakePins pins;
  std::array<io::Channel, 3> channels{io::Channel{FakeLine<10>::line()},
                                      io::Channel{FakeLine<11>::line()},
                                      io::Channel{pins.pin(0)}};
  std::array<io::SignalState, 3> state{};
  io::Signals<testing::Fake> signals{kStart, channels, state, platform};
  CHECK(signals.init_early() == 10000);  // the longest settle, for the runtime
  CHECK(FakeLine<10>::state.mode == gpio::Mode::output);
  CHECK(FakeLine<10>::state.latch == Level::high);
  CHECK_FALSE(FakeLine<10>::state.glitch);  // level set before it drove
  CHECK(FakeLine<11>::state.mode == gpio::Mode::output);
  CHECK(FakeLine<11>::state.latch == Level::low);
  CHECK_FALSE(state[2].driven);  // the expander pin waits for its provider
  signals.init();
  CHECK(state[2].driven);
  CHECK(FakeLine<10>::state.configures == 1);  // not set up twice
  REQUIRE(signals.read(io::OutputRef<bool>{0}).last);
  CHECK(signals.read(io::OutputRef<bool>{0}).last->value == true);
}
