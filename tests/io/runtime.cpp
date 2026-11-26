// io::Runtime lifecycle and commands, and a generated gen::Io aggregate
// (tests/io/app.io.yaml -> io.hpp) compiled and run on the host.
#include "io/runtime.hpp"

#include <algorithm>
#include <string>
#include <vector>

#include "core/command/command.hpp"
#include "drivers/mcp3425.h"
#include "hal/controller.hpp"
#include "io.hpp"
#include "platform/fake/bus.hpp"
#include "support.hpp"

namespace core = daveos::core;
namespace hal = daveos::hal;
namespace io = daveos::io;
namespace test = testing;

namespace {
  std::vector<std::string> calls;  // lifecycle calls, in order

  struct Node {
    std::string label;
    hal::Status validate_status = hal::Status::ok;
    hal::Status init_status = hal::Status::ok;
    bool stuck = false;

    hal::Status validate() const {
      calls.push_back("validate " + label);
      return validate_status;
    }

    hal::Status init(core::SchedulerInterface<test::Event>&) {
      calls.push_back("init " + label);
      return init_status;
    }

    void deinit() { calls.push_back("deinit " + label); }

    bool faulted() const { return stuck; }
  };

  // A node with no lifecycle hooks at all.
  struct Bare {};

  constexpr std::array<io::NodeInfo, 4> kTable{{
      {"a", "test/a", 1, 0},
      {"mcu", "test/mcu", 2, io::NodeInfo::kNoMember},
      {"bare", "test/bare", 3, 1},
      {"b", "test/b", 4, 2},
  }};

  template <typename Runtime>
  core::Status Init(Runtime& runtime) {
    test::Fake platform;
    auto scheduler =
        core::make_scheduler<test::Event>(platform, core::ModuleList{&runtime});
    return scheduler.init();
  }
}  // namespace

TEST_CASE("io runtime validates every node before initializing in order") {
  calls.clear();
  Node a{"a"}, b{"b"};
  Bare bare;
  io::Runtime<test::Event, Node, Bare, Node> runtime{"io", kTable, a, bare, b};
  REQUIRE(Init(runtime) == core::Status::ok);
  CHECK(calls == std::vector<std::string>{"validate a", "validate b", "init a",
                                          "init b"});
  CHECK_FALSE(runtime.initialization_failure());
  CHECK(runtime.health(0) == io::Health::ready);
  CHECK(runtime.health(1) == io::Health::ready);  // no hooks: ready once placed
  b.stuck = true;
  CHECK(runtime.health(2) == io::Health::faulted);
}

TEST_CASE("io runtime validation failure touches no node") {
  calls.clear();
  Node a{"a"}, b{"b"};
  b.validate_status = hal::Status::invalid_argument;
  Bare bare;
  io::Runtime<test::Event, Node, Bare, Node> runtime{"io", kTable, a, bare, b};
  REQUIRE(Init(runtime) != core::Status::ok);
  CHECK(calls == std::vector<std::string>{"validate a", "validate b"});
  REQUIRE(runtime.initialization_failure());
  CHECK(runtime.initialization_failure()->member == 2);
  CHECK(runtime.initialization_failure()->status ==
        hal::Status::invalid_argument);
  CHECK(runtime.health(0) == io::Health::down);
  CHECK(runtime.health(2) == io::Health::faulted);
}

TEST_CASE("io runtime rolls back initialized nodes in reverse on failure") {
  calls.clear();
  Node a{"a"}, b{"b"}, c{"c"};
  c.init_status = hal::Status::initialization_failed;
  constexpr std::array<io::NodeInfo, 3> table{
      {{"a", "test/a", 1, 0}, {"b", "test/b", 2, 1}, {"c", "test/c", 3, 2}}};
  io::Runtime<test::Event, Node, Node, Node> runtime{"io", table, a, b, c};
  REQUIRE(Init(runtime) != core::Status::ok);
  CHECK(calls == std::vector<std::string>{"validate a", "validate b",
                                          "validate c", "init a", "init b",
                                          "init c", "deinit b", "deinit a"});
  CHECK(runtime.initialization_failure()->member == 2);
  CHECK(runtime.health(0) == io::Health::down);
  CHECK(runtime.health(1) == io::Health::down);
  CHECK(runtime.health(2) == io::Health::faulted);
}

TEST_CASE("io runtime rolls back real HAL controllers (was hal::BusRegistry)") {
  namespace fake = daveos::platform::fake;
  namespace spi = hal::spi;
  fake::BusClock<> clock;
  fake::BusCritical ca, cb;
  fake::SpiBus a, b;
  using Bus =
      hal::Controller<fake::SpiBus, fake::BusClock<>, fake::BusCritical, 1>;
  Bus first{a, clock, ca, {{{1, 100000}}}},
      second{b, clock, cb, {{{2, 100000}}}};
  b.initialization_result = hal::Status::initialization_failed;
  constexpr std::array<io::NodeInfo, 2> table{
      {{"spi_a", "test/spi", 1, 0}, {"spi_b", "test/spi", 2, 1}}};
  io::Runtime<test::Event, Bus, Bus> runtime{"io", table, first, second};
  REQUIRE(Init(runtime) != core::Status::ok);
  CHECK(runtime.initialization_failure()->member == 1);
  CHECK(runtime.initialization_failure()->status ==
        hal::Status::initialization_failed);
  CHECK(a.disabled);  // rolled back
  CHECK(b.disabled);  // the controller quiesces its own failed init
  spi::Completion done;
  const std::array actions{spi::idle_clocks(80)};
  CHECK(done.start(first.device<0>(), actions) == hal::Status::not_initialized);
}

TEST_CASE("generated gen::Io wires providers and device indexes") {
  using Io = testing_io::gen::Io;
  STATIC_REQUIRE(testing_io::gen::kAdc0Bus == 0);
  STATIC_REQUIRE(testing_io::gen::kOledBus == 1);
  STATIC_REQUIRE(Io::Bus::kRateHz == 400000);  // 400 kHz from the description
  STATIC_REQUIRE(testing_io::gen::kNodes.size() == 4);
  STATIC_REQUIRE(testing_io::gen::kNodes[0].member == io::NodeInfo::kNoMember);
  STATIC_REQUIRE(testing_io::gen::kNodes[1].member == 0);

  test::Fake platform;
  Io generated{platform};
  CHECK(generated.bus.devices()[0].value == 0x68);
  CHECK(generated.bus.devices()[1].value == 0x3c);
  // Consumers take handles by generated index; the driver API is unchanged.
  daveos::drivers::Mcp3425 adc{
      Io::Bus::device<testing_io::gen::kAdc0Bus>(generated.bus)};
  CHECK_FALSE(adc.busy());

  testing_io::calls.clear();
  test::Sink sink;
  auto logger =
      core::make_logger(platform, core::SubscriberList{sink.subscriber()});
  auto modules = core::ModuleList{&generated.runtime};
  auto scheduler = core::make_scheduler<test::Event>(platform, modules, logger);
  // Binding checks the module's command table ("io tree", "io stats").
  core::CommandDispatcher<test::Event, decltype(modules)> dispatcher{modules,
                                                                     scheduler};
  REQUIRE(scheduler.init() == core::Status::ok);
  REQUIRE(dispatcher.bind_sources(core::CommandSourceList{}) ==
          core::Status::ok);
  CHECK(testing_io::calls == std::vector<std::string>{"validate", "init"});
  CHECK(generated.bus.initialized);
  generated.bus.counters.completed = 7;
  // Handlers run directly: dispatch needs a running scheduler.
  CHECK(generated.runtime.Tree() == core::Status::ok);
  CHECK(generated.runtime.Stats() == core::Status::ok);
  while (logger.dispatch()) {
  }
#if DAVEOS_LOGGING
  auto logged = [&](const std::string& text) {
    return std::any_of(sink.records.begin(), sink.records.end(),
                       [&](const auto& record) {
                         return record.message.find(text) != std::string::npos;
                       });
  };
  CHECK(logged("4 IO nodes in init order"));
  CHECK(logged("#0 id 0 mcu test/mcu -"));
  CHECK(logged("#1 id 0 bus test/fake-i2c ready"));
  CHECK(logged("bus: reads=0 writes=0 completed=7"));
#endif
}
