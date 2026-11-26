// io::gpio::Line and drivers::LineLoopback with simulated pins and a wire.
#include "drivers/line_loopback.hpp"
#include "support.hpp"

namespace hal = daveos::hal;
namespace gpio = daveos::io::gpio;
using Level = gpio::Level;
using Mode = gpio::Mode;

namespace {
  // Two pins, optionally joined by a resistor: an input reads the other pin
  // when that one drives, otherwise its own pull (floating reads high).
  struct Board {
    struct Pin {
      Mode mode = Mode::input;
      Level latch = Level::low;
      std::size_t configures = 0;
      bool glitched = false;  // became an output before its level was set
      bool set_since_input = false;
    };

    std::array<Pin, 2> pins{};
    bool wired = true;

    bool driving(std::size_t i) const {
      return pins[i].mode == Mode::output || pins[i].mode == Mode::open_drain;
    }

    Level read(std::size_t i) const {
      if (driving(i)) {
        return pins[i].latch;
      }
      if (wired && driving(1 - i)) {
        return pins[1 - i].latch;
      }
      return pins[i].mode == Mode::pull_down ? Level::low : Level::high;
    }
  };

  Board* board = nullptr;

  template <std::size_t I>
  struct FakePin {
    static void Set(Level level) {
      board->pins[I].latch = level;
      board->pins[I].set_since_input = true;
    }

    static Level Get() { return board->read(I); }

    static hal::Status Configure(Mode mode) {
      auto& pin = board->pins[I];
      if ((mode == Mode::output) && !pin.set_since_input) {
        pin.glitched = true;
      }
      if (mode != Mode::output && mode != Mode::open_drain) {
        pin.set_since_input = false;
      }
      pin.mode = mode;
      ++pin.configures;
      return hal::Status::ok;
    }

    static constexpr gpio::Line::Operations kOps{Set, Get, Configure};
  };

  std::optional<daveos::drivers::LineLoopback::Result> Run(Board& b) {
    board = &b;
    daveos::drivers::LineLoopback loopback{gpio::Line{&FakePin<0>::kOps},
                                           gpio::Line{&FakePin<1>::kOps}};
    REQUIRE(loopback.validate() == hal::Status::ok);
    REQUIRE(loopback.init() == hal::Status::ok);
    REQUIRE(loopback.request() == hal::Status::ok);
    CHECK(loopback.request() == hal::Status::busy);
    for (int i = 0; i < 20 && loopback.busy(); ++i) {
      loopback.tick(0);
    }
    CHECK_FALSE(loopback.busy());
    // Both lines end as pulled-up inputs.
    CHECK(b.pins[0].mode == Mode::pull_up);
    CHECK(b.pins[1].mode == Mode::pull_up);
    CHECK_FALSE(b.pins[0].glitched);
    CHECK_FALSE(b.pins[1].glitched);
    return loopback.result();
  }
}  // namespace

TEST_CASE("line loopback passes with the wire, both directions") {
  Board b;
  const auto result = Run(b);
  REQUIRE(result);
  CHECK(result->passed);
  CHECK(result->step == 6);
}

TEST_CASE("line loopback fails at the first low step without the wire") {
  Board b;
  b.wired = false;
  const auto result = Run(b);
  REQUIRE(result);
  CHECK_FALSE(result->passed);
  CHECK(result->step == 0);
  CHECK(result->expected == Level::low);
  CHECK(result->observed == Level::high);
}

TEST_CASE("an empty line handle is inert") {
  gpio::Line line;
  CHECK_FALSE(line);
  CHECK(line.configure(Mode::output) == hal::Status::not_initialized);
  CHECK(line.get() == Level::low);
  daveos::drivers::LineLoopback loopback{line, line};
  CHECK(loopback.validate() == hal::Status::invalid_argument);
}
