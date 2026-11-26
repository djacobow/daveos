// hal::i2c::BitBang under hal::Controller, against a wire-level simulated
// I2C target (START/STOP detection, ACKs, clock stretching, a stuck read).
#include "hal/i2c/bitbang.hpp"

#include <vector>

#include "drivers/mcp3425.h"
#include "hal/controller.hpp"
#include "platform/fake/bus.hpp"
#include "support.hpp"

namespace hal = daveos::hal;
namespace i2c = daveos::hal::i2c;
namespace fake = daveos::platform::fake;

namespace {
  // An I2C target that reacts to the levels on the wire.
  struct Target {
    std::uint8_t address = 0x68;
    std::vector<std::uint8_t> written, to_read;
    std::size_t stretch = 0;  // hold SCL low for this many SCL queries
    std::size_t starts = 0, stops = 0;
    bool sda_low = false, scl_low = false;

    enum class State {
      idle,
      address,
      ack_address,
      writing,
      ack_write,
      reading,
      ack_read
    };
    State state = State::idle;
    bool scl = true, sda = true, reading_mode = false, master_ack = false;
    std::uint8_t byte = 0, bit = 0;
    std::size_t next_read = 0;

    void Update(bool new_scl, bool new_sda) {
      if (scl && new_scl && sda != new_sda) {
        if (!new_sda) {  // START or repeated START
          ++starts;
          state = State::address;
          byte = bit = 0;
          sda_low = false;
        } else {  // STOP
          ++stops;
          state = State::idle;
          sda_low = false;
        }
      } else if (!scl && new_scl) {  // rising edge: sample
        if (state == State::address || state == State::writing) {
          byte = static_cast<std::uint8_t>((byte << 1) | (new_sda ? 1 : 0));
          ++bit;
        } else if (state == State::ack_read) {
          master_ack = !new_sda;
        }
      } else if (scl && !new_scl) {  // falling edge: drive the next bit
        Fall();
      }
      scl = new_scl;
      sda = new_sda;
    }

    void Fall() {
      switch (state) {
        case State::address:
          if (bit == 8) {
            if ((byte >> 1) == address) {
              reading_mode = byte & 1;
              sda_low = true;  // ACK
              state = State::ack_address;
            } else {
              state = State::idle;
            }
          }
          break;
        case State::ack_address:
          if (reading_mode) {
            LoadRead();
          } else {
            sda_low = false;
            byte = bit = 0;
            state = State::writing;
          }
          break;
        case State::writing:
          if (bit == 8) {
            written.push_back(byte);
            sda_low = true;
            state = State::ack_write;
            scl_low = stretch > 0;  // stretch before releasing the ACK slot
          }
          break;
        case State::ack_write:
          sda_low = false;
          byte = bit = 0;
          state = State::writing;
          break;
        case State::reading:
          if (++bit < 8) {
            sda_low = !((byte >> (7 - bit)) & 1);
          } else {
            sda_low = false;
            state = State::ack_read;
          }
          break;
        case State::ack_read:
          if (master_ack) {
            LoadRead();
          } else {
            sda_low = false;
            state = State::idle;
          }
          break;
        case State::idle:
          break;
      }
    }

    void LoadRead() {
      byte = next_read < to_read.size() ? to_read[next_read++] : 0xff;
      bit = 0;
      sda_low = !(byte & 0x80);
      state = State::reading;
    }

    // A read interrupted by a controller reset: the target is mid-byte
    // sending a zero, holding SDA low until it is clocked out.
    void Stick() {
      state = State::reading;
      byte = 0;
      bit = 0;
      sda_low = true;
    }
  };

  struct Lines {
    Target target;
    bool scl_released = true, sda_released = true;
    std::size_t scl_edges = 0, hold_violations = 0;
    const fake::BusClock<>* clock = nullptr;  // for data hold time checks
    std::uint64_t scl_fell_at = 0;

    hal::Status prepare() { return hal::Status::ok; }

    void disable() {}

    const void* identity() const { return this; }

    bool Scl() const { return scl_released && !target.scl_low; }

    bool Sda() const { return sda_released && !target.sda_low; }

    void scl(bool release) {
      if (scl_released != release) {
        ++scl_edges;
        if (!release && clock) {
          scl_fell_at = clock->now();
        }
      }
      scl_released = release;
      target.Update(Scl(), Sda());
    }

    void sda(bool release) {
      // Data hold: SDA must not move within 1 us of SCL falling.
      if (clock && !scl_released && sda_released != release &&
          clock->now() - scl_fell_at < 1) {
        ++hold_violations;
      }
      sda_released = release;
      target.Update(Scl(), Sda());
    }

    bool scl_high() {
      if (scl_released && target.scl_low && target.stretch &&
          --target.stretch == 0) {
        target.scl_low = false;
        target.Update(Scl(), Sda());
      }
      return Scl();
    }

    bool sda_high() const { return Sda(); }
  };

  // Real time moves between reading the clock and arming a timer. This clock
  // advances one microsecond on every read, as hardware effectively does.
  struct TickingClock : fake::BusClock<> {
    std::uint64_t now() {
      advance(1);
      return fake::BusClock<>::now();
    }

    hal::Status arm(std::uint64_t due,
                    const daveos::core::TimerCallback& callback) {
      advance(1);  // the timer reads the clock again, a moment later
      return fake::BusClock<>::arm(due, callback);
    }
  };

  template <typename Clock = fake::BusClock<>>
  struct Fixture {
    using Backend = i2c::BitBang<Lines, Clock>;
    using Bus = hal::Controller<Backend, Clock, fake::BusCritical, 2>;
    Clock clock;
    fake::BusCritical critical;
    Lines lines;
    Backend backend{lines, clock, 20000};
    Bus bus{backend, clock, critical, {{{{0x68}}, {{0x3c}}}}};

    Fixture() {
      lines.clock = &clock;
      backend.wake(
          daveos::core::TimerCallback::bind<&Fixture<Clock>::Wake>(*this));
      REQUIRE(bus.init() == hal::Status::ok);
    }

    void Wake() { bus.interrupt(); }

    ~Fixture() { CHECK(lines.hold_violations == 0); }

    // Advances simulated time in 1 us steps, firing due timers.
    void run(std::uint64_t microseconds) {
      for (std::uint64_t i = 0; i < microseconds; ++i) {
        clock.advance(1);
        while (const auto callback = clock.take_due()) {
          callback();
        }
      }
    }

    hal::Status transfer(std::size_t device,
                         std::span<const i2c::Action> actions,
                         std::uint64_t budget = 20000) {
      i2c::Completion done;
      const auto status = device == 0
                              ? done.start(bus.template device<0>(), actions)
                              : done.start(bus.template device<1>(), actions);
      REQUIRE(status == hal::Status::ok);
      for (std::uint64_t t = 0; t < budget && !done.ready(); t += 50) {
        run(50);
      }
      REQUIRE(done.ready());
      return done.result()->status;
    }
  };
}  // namespace

TEST_CASE("bit-banged write, read and repeated START reach the target") {
  Fixture<> f;
  const std::array<std::uint8_t, 2> command{0x06, 0x5a};
  std::array<std::uint8_t, 3> reply{};
  f.lines.target.to_read = {0x12, 0x34, 0x08};
  const std::array write{i2c::write(command)};
  CHECK(f.transfer(0, write) == hal::Status::ok);
  CHECK(f.lines.target.written == std::vector<std::uint8_t>{0x06, 0x5a});
  const std::array read{i2c::read(reply)};
  CHECK(f.transfer(0, read) == hal::Status::ok);
  CHECK(reply == std::array<std::uint8_t, 3>{0x12, 0x34, 0x08});
  // Write then read in one transaction: repeated START, one STOP.
  f.lines.target.to_read = {0xa5, 0x0f};
  f.lines.target.next_read = 0;
  std::array<std::uint8_t, 2> registers{};
  const std::array<std::uint8_t, 1> index{0x00};
  const std::array combined{i2c::write(index), i2c::read(registers)};
  const auto starts = f.lines.target.starts, stops = f.lines.target.stops;
  CHECK(f.transfer(0, combined) == hal::Status::ok);
  CHECK(registers == std::array<std::uint8_t, 2>{0xa5, 0x0f});
  CHECK(f.lines.target.starts == starts + 2);
  CHECK(f.lines.target.stops == stops + 1);
  CHECK(f.lines.Scl());
  CHECK(f.lines.Sda());
}

TEST_CASE("bit-banged NACK, probe and bus idle after each") {
  Fixture<> f;
  const std::array<std::uint8_t, 1> byte{0x01};
  const std::array write{i2c::write(byte)};
  CHECK(f.transfer(1, write) == hal::Status::nack);  // nobody at 0x3c
  CHECK(f.lines.Scl());
  CHECK(f.lines.Sda());

  struct Probe {
    std::optional<hal::Status> status;

    void Done(const i2c::Result& result) { status = result.status; }
  };

  for (auto [address, expected] :
       {std::pair{0x68, hal::Status::ok}, std::pair{0x50, hal::Status::nack}}) {
    Probe probe;
    REQUIRE(f.bus.probe(i2c::Address{static_cast<std::uint8_t>(address)},
                        i2c::Callback::bind<&Probe::Done>(probe)) ==
            hal::Status::ok);
    for (int i = 0; i < 100 && !probe.status; ++i) {
      f.run(50);
    }
    REQUIRE(probe.status);
    CHECK(*probe.status == expected);
    CHECK(f.lines.Scl());
    CHECK(f.lines.Sda());
  }
}

TEST_CASE("bit-banged transfers tolerate clock stretching") {
  Fixture<> f;
  f.lines.target.stretch = 40;  // held low for forty SCL checks
  const std::array<std::uint8_t, 2> command{0x10, 0x20};
  const std::array write{i2c::write(command)};
  CHECK(f.transfer(0, write) == hal::Status::ok);
  CHECK(f.lines.target.written == std::vector<std::uint8_t>{0x10, 0x20});
}

TEST_CASE("bit-banged bus clear recovers a target stuck mid-read") {
  Fixture<> f;
  f.lines.target.Stick();
  CHECK_FALSE(f.lines.Sda());
  CHECK(f.backend.needs_reset());
  const std::array<std::uint8_t, 1> byte{0x01};
  const std::array write{i2c::write(byte)};
  i2c::Completion refused;
  REQUIRE(refused.start(f.bus.device<0>(), write) == hal::Status::ok);
  f.run(1000);
  REQUIRE(refused.ready());
  CHECK(refused.result()->status ==
        hal::Status::hardware_error);  // bus not idle

  struct Reset {
    std::optional<hal::Status> status;

    void Done(const hal::ResetResult& result) { status = result.status; }
  } reset;

  REQUIRE(f.bus.reset(hal::Callback<hal::ResetResult>::bind<&Reset::Done>(
              reset)) == hal::Status::ok);
  for (int i = 0; i < 200 && !reset.status; ++i) {
    f.run(100);
  }
  REQUIRE(reset.status);
  CHECK(*reset.status == hal::Status::ok);
  CHECK(f.lines.Sda());
  CHECK(f.transfer(0, write) == hal::Status::ok);
}

TEST_CASE("the MCP3425 driver behaves the same over the bit-banged bus") {
  Fixture<> f;
  f.lines.target.to_read = {0x12, 0x34, 0x08};  // ready, 16-bit, gain 1
  daveos::drivers::Mcp3425 adc{f.bus.device<0>()};
  REQUIRE(adc.request() == hal::Status::ok);
  for (int i = 0; i < 400 && !adc.result(); ++i) {
    f.run(100);
    adc.tick(f.clock.now());
  }
  REQUIRE(adc.result());
  CHECK(adc.result()->status == hal::Status::ok);
  CHECK(adc.result()->code == 0x1234);
  CHECK(f.lines.target.written == std::vector<std::uint8_t>{0x88});
}

TEST_CASE("bit-banged transfers survive a clock that moves while arming") {
  Fixture<TickingClock> f;
  f.lines.target.to_read = {0x12, 0x34, 0x08};
  const std::array<std::uint8_t, 1> config{0x88};
  std::array<std::uint8_t, 3> reply{};
  const std::array write{i2c::write(config)};
  const std::array read{i2c::read(reply)};
  for (int i = 0; i < 3; ++i) {
    f.lines.target.next_read = 0;
    CHECK(f.transfer(0, write) == hal::Status::ok);
    CHECK(f.transfer(0, read) == hal::Status::ok);
  }
  CHECK(reply == std::array<std::uint8_t, 3>{0x12, 0x34, 0x08});
}
