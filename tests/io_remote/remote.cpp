// The remote bus end to end on the host: two generated gen::Io aggregates
// (server.io.yaml, client.io.yaml) on separate simulated boards, joined by a
// loopback UDP network. The client runs the real MCP3425 driver and signals
// against the server's simulated MCP3425. Also checks the protocol codec
// against tests/io_remote/vectors.txt (shared with tools/daveos_io/remote.py).
#include <cstdio>
#include <fstream>
#include <functional>
#include <map>
#include <memory>
#include <sstream>
#include <string>

#include "client_io.hpp"
#include "io/remote/protocol.hpp"
#include "server_io.hpp"
#include "support.hpp"

namespace core = daveos::core;
namespace hal = daveos::hal;
namespace io = daveos::io;
namespace remote = daveos::io::remote;
namespace test = testing;

namespace {
  std::map<std::string, std::vector<std::uint8_t>> Vectors() {
    std::map<std::string, std::vector<std::uint8_t>> result;
    std::ifstream file(VECTORS);
    std::string line;
    while (std::getline(file, line)) {
      if (line.empty() || line[0] == '#') {
        continue;
      }
      std::istringstream fields(line);
      std::string name, hex;
      fields >> name >> hex;
      auto& bytes = result[name];
      for (std::size_t i = 0; i + 1 < hex.size(); i += 2) {
        bytes.push_back(static_cast<std::uint8_t>(
            std::stoi(hex.substr(i, 2), nullptr, 16)));
      }
    }
    return result;
  }

  // One step of a scripted run: `start` once, then wait for `done`.
  struct Step {
    std::string name;
    std::function<void()> start;
    std::function<bool()> done;
    int limit_ms = 2000;
  };

  // Runs the steps in order from a 1 ms task, then stops the scheduler.
  struct Driver : core::Module<Driver, test::Event> {
    std::vector<Step> steps;
    std::function<void()> tick;  // the server board's io runtime
    test::Fake* platform = nullptr;
    std::size_t index = 0;
    bool started = false;
    core::Time deadline = 0;
    std::string failed;

    static constexpr const char* name() { return "driver"; }

    static constexpr auto tasks() {
      return std::array{
          DAVEOS_PERIODIC(Driver, Check, std::chrono::milliseconds{1})};
    }

    void Check() {
      tick();
      if (index == steps.size()) {
        (void)this->scheduler().stop();
        return;
      }
      auto& step = steps[index];
      if (!started) {
        started = true;
        deadline = platform->now() + core::Time(step.limit_ms) * 1000;
        if (step.start) {
          step.start();
        }
      }
      if (!step.done || step.done()) {
        ++index;
        started = false;
      } else if (platform->now() >= deadline) {
        failed = step.name;
        (void)this->scheduler().stop();
      }
    }
  };

  // Both simulated boards on one platform in virtual time, under one
  // scheduler run per test (stopping a fake platform's scheduler closes its
  // simulated interrupts). The client's io runtime is a scheduler module (its
  // completion relay needs scheduler timers); the server's runtime, whose
  // nodes need no scheduler, is initialized directly and ticked by the
  // driver every 1 ms, so a step can replace the server, as a board reset
  // does. (One scheduler cannot hold two modules named "io".)
  struct Boards {
    test::Fake platform;
    std::unique_ptr<server_side::gen::Io> server;
    client_side::gen::Io client{platform};
    test::Sink sink;

    Boards() {
      testing_remote::network.filter = nullptr;
      platform.advance(5000);
      restart_server();
    }

    ~Boards() { testing_remote::network.filter = nullptr; }

    void restart_server() {
      server.reset();
      server = std::make_unique<server_side::gen::Io>(platform);
      REQUIRE(server->runtime.init(core::InitStage::stage1) ==
              core::Status::ok);
    }

    // The failed step's name, or empty when every step finished in time.
    std::string run(std::vector<Step> steps) {
      Driver driver;
      driver.steps = std::move(steps);
      driver.tick = [this] { server->runtime.Tick(); };
      driver.platform = &platform;
      auto logger =
          core::make_logger(platform, core::SubscriberList{sink.subscriber()});
      auto modules = core::ModuleList{&client.runtime, &driver};
      auto scheduler =
          core::make_scheduler<test::Event>(platform, modules, logger);
      REQUIRE(scheduler.init() == core::Status::ok);
      REQUIRE(scheduler.run() == core::Status::ok);
      while (logger.dispatch()) {
      }
      return driver.failed;
    }

    bool logged(const std::string& text) const {
      return std::any_of(sink.records.begin(), sink.records.end(),
                         [&](const auto& r) {
                           return r.message.find(text) != std::string::npos;
                         });
    }

    hal::i2c::Device adc_device() {
      return client_side::gen::Io::H563::device<client_side::gen::kAdc0Bus>(
          client.h563);
    }

    Step link_up() {
      return {"link up", nullptr, [this] { return !client.h563.faulted(); }};
    }
  };

  // A transfer through the client's device handle, with its own completion.
  struct Transfer {
    std::array<std::uint8_t, 1> config{0x88};
    std::array<std::uint8_t, 3> bytes{};
    std::array<hal::i2c::Action, 2> actions{hal::i2c::write(config),
                                            hal::i2c::read(bytes)};
    hal::i2c::Completion completion;
  };
}  // namespace

TEST_CASE("the C++ codec agrees with the Python reference vectors") {
  const auto vectors = Vectors();
  REQUIRE(vectors.size() == 7);
  for (const auto& [name, bytes] : vectors) {
    INFO(name);
    remote::DecodeError error;
    const auto frame = remote::Decode(bytes, error);
    REQUIRE(frame);
    CHECK(error == remote::DecodeError::none);
    std::array<std::uint8_t, 64> out{};
    const auto size = remote::Encode(frame->header, frame->payload, out);
    CHECK(std::vector<std::uint8_t>(out.begin(), out.begin() + size) == bytes);
  }
  const auto& xfer = vectors.at("xfer");
  remote::DecodeError error;
  const auto frame = remote::Decode(xfer, error);
  CHECK(frame->header.op == remote::Op::xfer);
  CHECK(frame->header.session == 0x1234);
  CHECK(frame->header.port == 1);
  // Corruption, truncation, version and the reserved fields.
  auto corrupt = xfer;
  corrupt[14] ^= 1;
  CHECK_FALSE(remote::Decode(corrupt, error));
  CHECK(error == remote::DecodeError::bad_crc);
  CHECK_FALSE(remote::Decode(std::span{xfer}.first(10), error));
  CHECK(error == remote::DecodeError::truncated);
  std::array<std::uint8_t, 64> out{};
  remote::Header header = frame->header;
  header.version = 2;
  auto size = remote::Encode(header, frame->payload, out);
  CHECK_FALSE(remote::Decode(std::span{out}.first(size), error));
  CHECK(error == remote::DecodeError::bad_version);
  header.version = 1;
  header.flags = 1;
  size = remote::Encode(header, frame->payload, out);
  CHECK(remote::Decode(std::span{out}.first(size), error));
  CHECK(error == remote::DecodeError::unsupported);
}

TEST_CASE("a client discovers, describes and reads the remote MCP3425") {
  Boards b;
  namespace signals = client_side::gen::signals;
  CHECK(b.client.h563.faulted());
  std::uint16_t session = 0;
  const auto failed = b.run({
      b.link_up(),
      {"session", [&] { session = b.client.h563.session(); }, nullptr},
      // The real driver through the signal layer.
      {"probe_V", nullptr,
       [&] {
         return b.client.signals.read(signals::probe_V).last.has_value();
       }},
      // A remote line through a signal: the server drives its MCU pin.
      {"remote_led",
       [&] {
         CHECK(b.client.signals.write(signals::remote_led, true) ==
               io::Status::ok);
       },
       [&] { return !b.client.signals.pending(signals::remote_led); }},
  });
  REQUIRE(failed.empty());
  CHECK(session == b.server->server.session());
  CHECK_FALSE(b.client.h563.mismatch());
  // 0x1234 = 4660 codes x 62.5 uV.
  CHECK(std::abs(b.client.signals.read(signals::probe_V).last->value.si() -
                 0.29125f) < 1e-6f);
  CHECK(b.server->bus.adc.writes >= 1);
  CHECK(testing_io::fake_lines[1].mode == io::gpio::Mode::output);
  CHECK(testing_io::fake_lines[1].latch == io::gpio::Level::high);
  CHECK(b.client.signals.read(signals::remote_led).last->value);
}

TEST_CASE("a lost reply is retransmitted and answered from the cache") {
  Boards b;
  Transfer t;
  bool dropped = false;
  std::size_t writes = 0, duplicates = 0;
  hal::Status second = hal::Status::ok;
  const auto failed = b.run({
      b.link_up(),
      {"transfer",
       [&] {
         // Drop the server's next reply: the client resends the request.
         testing_remote::network.filter = [&](const testing_remote::Packet& p) {
           if (!dropped && p.from.port == remote::kServerPort) {
             dropped = true;
             return false;
           }
           return true;
         };
         writes = b.server->bus.adc.writes;
         duplicates = b.server->server.duplicates();
         CHECK(t.completion.start(b.adc_device(), t.actions) ==
               hal::Status::ok);
         Transfer other;
         second = other.completion.start(b.adc_device(), other.actions);
       },
       [&] { return t.completion.ready(); }},
  });
  REQUIRE(failed.empty());
  CHECK(second == hal::Status::busy);  // one transaction at a time
  CHECK(dropped);
  CHECK(t.completion.result()->status == hal::Status::ok);
  CHECK(t.completion.result()->completed_actions == 2);
  CHECK(t.bytes[0] == 0x12);
  CHECK(t.bytes[1] == 0x34);
  CHECK(b.server->server.duplicates() == duplicates + 1);
  CHECK(b.server->bus.adc.writes == writes + 1);  // the write ran once
}

TEST_CASE("a lost link ends a write as uncertain, then the link recovers") {
  Boards b;
  Transfer write, refused;
  hal::Status refusal = hal::Status::ok;
  bool sent = false;
  const auto failed = b.run({
      b.link_up(),
      // Everything is lost: background samples fail and the link drops.
      {"link down",
       [] {
         testing_remote::network.filter = [](const testing_remote::Packet&) {
           return false;
         };
       },
       [&] { return b.client.h563.faulted(); }},
      {"refused",
       [&] {
         refusal = refused.completion.start(b.adc_device(), refused.actions);
         testing_remote::network.filter = nullptr;
       },
       nullptr},
      b.link_up(),
      // The request reaches the server, but no reply comes back.
      {"uncertain",
       [&] {
         testing_remote::network.filter = [&](const testing_remote::Packet& p) {
           if (p.to.port == remote::kServerPort && !sent) {
             sent = true;
             return true;
           }
           return p.to.port != 5702;
         };
         CHECK(write.completion.start(b.adc_device(),
                                      std::span{write.actions}.first(1)) ==
               hal::Status::ok);
       },
       [&] { return write.completion.ready(); }},
  });
  REQUIRE(failed.empty());
  CHECK(refusal == hal::Status::unavailable);
  CHECK(b.client.runtime.generation(2) >= 2);  // h563 member: ready again
  CHECK(write.completion.result()->status == hal::Status::uncertain);
}

TEST_CASE("a server restart makes the client rediscover and re-apply lines") {
  Boards b;
  namespace signals = client_side::gen::signals;
  std::uint16_t first = 0;
  const auto failed = b.run({
      b.link_up(),
      {"remote_led",
       [&] {
         CHECK(b.client.signals.write(signals::remote_led, true) ==
               io::Status::ok);
       },
       [&] { return !b.client.signals.pending(signals::remote_led); }},
      // A new server instance (a reset board): a new session, and its line
      // back at its reset state.
      {"restart",
       [&] {
         first = b.client.h563.session();
         testing_io::fake_lines[1] = {};
         b.restart_server();
       },
       [&] {
         return b.server->server.session() != 0 && !b.client.h563.faulted() &&
                b.client.h563.session() == b.server->server.session();
       }},
      // The commanded output is re-applied on the new server.
      {"re-applied", nullptr,
       [&] {
         return testing_io::fake_lines[1].latch == io::gpio::Level::high &&
                testing_io::fake_lines[1].mode == io::gpio::Mode::output;
       }},
  });
  REQUIRE(failed.empty());
  CHECK(b.client.h563.session() != first);
  CHECK(b.client.runtime.generation(2) >= 2);
}

TEST_CASE("io scan and reset reach the served bus") {
  Boards b;
  std::size_t before = 0;
  bool scanning = false;
  const auto failed = b.run({
      b.link_up(),
      {"reset",
       [&] {
         CHECK(b.client.runtime.Reset(std::string_view{"h563"}) ==
               core::Status::ok);
       },
       [&] { return b.server->bus.resets == 1; }},
      // The reset's lease is released when its reply is delivered; retry
      // the scan until the runtime accepts it.
      {"scan", [&] { before = b.server->bus.transfers; },
       [&] {
         if (!scanning) {
           scanning = b.client.runtime.Scan(std::string_view{"h563"}) ==
                      core::Status::ok;
           return false;
         }
         return b.server->bus.transfers >= before + 112;
       },
       5000},
      {"map", nullptr,
       [&] { return !DAVEOS_LOGGING || b.logged("I2C scan complete"); }},
  });
  CHECK(failed.empty());
#if DAVEOS_LOGGING
  CHECK(b.logged("h563 reset: ok"));
  CHECK(b.logged("h563 ACK map"));
  CHECK(b.logged("60                 *"));
#endif
}

TEST_CASE(
    "the server answers reserved flags or a trailer unsupported, for any "
    "kind") {
  Boards b;
  // A raw socket on the client's board, not the client provider.
  testing_remote::LoopbackUdp<1> raw{"10.0.0.9", {{6000}}};
  const auto socket = testing_remote::LoopbackUdp<1>::device<0>(raw);
  std::vector<std::vector<std::uint8_t>> replies;
  auto exchange = [&](remote::Kind kind, std::uint8_t flags,
                      std::span<const std::uint8_t> payload) {
    std::array<std::uint8_t, 64> frame{};
    remote::Header header{remote::kVersion,    kind, flags, 0, 1, 0,
                          remote::Op::describe};
    const auto size = remote::Encode(header, payload, frame);
    REQUIRE(size != 0);
    REQUIRE(socket.send({{10, 0, 0, 1}, remote::kServerPort},
                        std::span{frame}.first(size)));
  };
  std::array<std::uint8_t, 5> name{4, 'h', '5', '6', '3'};
  std::array<std::uint8_t, 2048> rx{};
  const auto failed = b.run({
      {"unsupported discover and request",
       [&] {
         exchange(remote::Kind::discover, 1, name);  // matching name, flag set
         exchange(remote::Kind::request, 1, {});
       },
       [&] {
         daveos::net::Endpoint from;
         while (const auto size = socket.receive(rx, from)) {
           replies.emplace_back(rx.begin(), rx.begin() + size);
         }
         return replies.size() >= 2;
       },
       500},
  });
  REQUIRE(failed.empty());
  for (const auto& bytes : replies) {
    remote::DecodeError error;
    const auto frame = remote::Decode(bytes, error);
    REQUIRE(frame);
    CHECK(frame->header.kind == remote::Kind::reply);  // never an announce
    REQUIRE_FALSE(frame->payload.empty());
    CHECK(frame->payload[0] ==
          static_cast<std::uint8_t>(remote::Reply::unsupported));
  }
}
