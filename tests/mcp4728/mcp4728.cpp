// drivers::Mcp4728 against a simulated MCP4728: identification, multi-write
// format, readback, failure and re-applying the commanded codes.
#include "drivers/mcp4728.h"

#include <optional>
#include <vector>

#include "support.hpp"

namespace {
  namespace hal = tasuki::hal;
  namespace i2c = hal::i2c;
  using tasuki::drivers::Mcp4728;
  using tasuki::drivers::Mcp4728Reference;

  // The device's volatile registers and its readback stream; transfers
  // complete synchronously, as a HAL may.
  struct SimDac {
    struct Channel {
      std::uint8_t config = 0;  // VREF PD1 PD0 Gx
      std::uint16_t code = 0;
    };

    std::array<Channel, 4> channels{};
    std::uint8_t address = 0x60;
    std::vector<std::vector<std::uint8_t>> writes;
    std::size_t reads = 0;
    std::optional<hal::Status> fail_next;
    bool busy_next = false, corrupt = false;

    i2c::Device device() { return {this, 0, &kOperations}; }

    static hal::Status Start(void* owner, std::size_t,
                             std::span<const i2c::Action> actions,
                             i2c::Callback callback,
                             std::optional<hal::Duration>) {
      auto& self = *static_cast<SimDac*>(owner);
      if (self.busy_next) {
        self.busy_next = false;
        callback(i2c::Result{hal::Status::busy, 0, actions});
        return hal::Status::ok;
      }
      if (self.fail_next) {
        const auto status = *self.fail_next;
        self.fail_next.reset();
        callback(i2c::Result{status, 0, actions});
        return hal::Status::ok;
      }
      for (const auto& action : actions) {
        if (action.operation == i2c::Operation::write) {
          self.writes.emplace_back(action.tx.begin(), action.tx.end());
          for (std::size_t i = 0; i + 2 < action.tx.size(); i += 3) {
            const auto command = action.tx[i];
            REQUIRE((command & 0xf8) == 0x40);  // multi-write
            auto& ch = self.channels[(command >> 1) & 0x03];
            ch.config = action.tx[i + 1] & 0xf0;
            ch.code = static_cast<std::uint16_t>(
                ((action.tx[i + 1] & 0x0f) << 8) | action.tx[i + 2]);
          }
        } else {
          ++self.reads;
          REQUIRE(action.rx.size() == 24);
          for (std::size_t ch = 0; ch < 4; ++ch) {
            const auto bits = static_cast<std::uint8_t>(self.address & 0x07);
            const auto header = static_cast<std::uint8_t>((ch << 4) | bits);
            auto* frame = &action.rx[ch * 6];
            frame[0] = self.corrupt ? header | 0x08 : header;  // input register
            frame[1] = static_cast<std::uint8_t>(self.channels[ch].config |
                                                 (self.channels[ch].code >> 8));
            frame[2] = static_cast<std::uint8_t>(self.channels[ch].code);
            frame[3] = static_cast<std::uint8_t>(header | 0x08);  // EEPROM
            frame[4] = frame[5] = 0;
          }
        }
      }
      callback(i2c::Result{hal::Status::ok, actions.size(), actions});
      return hal::Status::ok;
    }

    static constexpr i2c::Device::Operations kOperations{
        Start, [](void*, std::size_t) { return hal::Statistics{}; },
        [](void*, std::size_t) {}};
  };

  struct Fixture {
    testing::Fake platform;
    SimDac sim;
    Mcp4728<testing::Fake> dac{platform, sim.device(),
                               Mcp4728Reference::internal, 2};

    void run(int ms = 5) {
      for (int i = 0; i < ms; ++i) {
        platform.advance(1000);
        dac.tick(platform.now());
      }
    }
  };
}  // namespace

TEST_CASE("MCP4728 identifies, then writes only commanded channels") {
  Fixture f;
  f.run(2);
  CHECK(f.dac.ready());
  CHECK(f.sim.writes.empty());  // never written: power-on values stay
  auto a = f.dac.channel(0), c = f.dac.channel(2);
  CHECK(a.write(0x1000) == hal::Status::invalid_argument);  // 12 bits
  REQUIRE(a.write(0x0abc) == hal::Status::ok);
  REQUIRE(c.write(0x0123) == hal::Status::ok);
  CHECK(a.pending());
  f.run(2);
  REQUIRE(f.sim.writes.size() == 1);  // one multi-write for both
  // Internal reference (VREF=1), gain 2 (Gx=1), power-down off.
  CHECK(f.sim.writes[0] ==
        std::vector<std::uint8_t>{0x40, 0x9a, 0xbc, 0x44, 0x91, 0x23});
  CHECK_FALSE(a.pending());
  CHECK(f.sim.channels[0].code == 0x0abc);
  CHECK(f.sim.channels[1].code == 0);
  f.run(110);  // a readback every 100 ms
  REQUIRE(a.readback());
  CHECK(a.readback()->code == 0x0abc);
  CHECK(c.readback()->code == 0x0123);
  CHECK(a.readback()->status == hal::Status::ok);
  const auto writes = f.sim.writes.size();
  f.run(5);
  CHECK(f.sim.writes.size() == writes);  // nothing to change
}

TEST_CASE("MCP4728 rejects a stream that does not decode as itself") {
  Fixture f;
  f.sim.corrupt = true;
  f.run(2);
  CHECK(f.dac.faulted());
  CHECK_FALSE(f.dac.ready());
  f.sim.corrupt = false;
  f.run(110);  // retried after 100 ms
  CHECK(f.dac.ready());
  CHECK(f.dac.generation() == 1);
}

TEST_CASE("MCP4728 re-applies commanded codes after a failure") {
  Fixture f;
  f.run(2);
  auto b = f.dac.channel(1);
  REQUIRE(b.write(0x0800) == hal::Status::ok);
  f.run(2);
  CHECK(f.sim.channels[1].code == 0x0800);
  // A busy controller is just retried; a failure faults and forgets what
  // hardware holds.
  // (Each transfer starts on one tick; its result is handled on the next.)
  f.sim.busy_next = true;
  REQUIRE(b.write(0x0801) == hal::Status::ok);
  f.run(2);
  CHECK_FALSE(f.dac.faulted());
  CHECK(f.sim.channels[1].code == 0x0800);
  f.run(2);
  CHECK(f.sim.channels[1].code == 0x0801);
  f.sim.fail_next = hal::Status::nack;
  REQUIRE(b.write(0x0802) == hal::Status::ok);
  f.run(2);
  CHECK(f.dac.faulted());
  CHECK(b.pending());
  // The device lost power meanwhile: back at its power-on values.
  f.sim.channels = {};
  f.run(110);
  CHECK_FALSE(f.dac.faulted());
  CHECK(f.sim.channels[1].code == 0x0802);  // the last commanded, not a default
  CHECK_FALSE(b.pending());
  // After the io runtime recovers the bus, invalidate() rewrites it too.
  f.sim.channels = {};
  f.dac.invalidate();
  f.run(3);
  CHECK(f.sim.channels[1].code == 0x0802);
}
