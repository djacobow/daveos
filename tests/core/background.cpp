#include "support.hpp"
#include "watchdog/watchdog.hpp"

namespace {
  namespace core = tasuki::core;
  namespace test = testing;
  using namespace std::chrono_literals;

  struct Worker : core::Module<Worker, test::Event> {
    static constexpr const char* name() { return "worker"; }

    static constexpr auto tasks() {
      return std::array{TASUKI_BACKGROUND_PERIODIC(Worker, Periodic, 10ms),
                        TASUKI_BACKGROUND(Worker, Chunk)};
    }

    std::function<void()> periodic, chunk;

    void Periodic() { periodic(); }

    void Chunk() { chunk(); }
  };

  TEST_CASE(
      "background periods start from dispatch and expose current starvation") {
    test::Fake platform;
    Worker worker;
    test::TestModule normal;
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&worker, &normal});
    normal.first_action = [&] {
      platform.advance(37000);
      auto snapshot = scheduler.snapshot();
      const auto& waiting = snapshot.tasks[0];
      CHECK(waiting.task_class == core::TaskClass::background);
      CHECK(waiting.scheduled);
      CHECK_FALSE(waiting.executing);
      CHECK(waiting.last_start == core::kForever);
      CHECK(snapshot.now - waiting.next_eligible == 37000);
      CHECK(scheduler.yield() == core::Status::empty);
      CHECK(tasuki::watchdog::check_progress(scheduler.progress(), 0).status ==
            core::Status::ok);
    };
    std::vector<core::Time> starts;
    worker.periodic = [&] {
      const auto snapshot = scheduler.snapshot();
      const auto& active = snapshot.tasks[0];
      starts.push_back(snapshot.now);
      CHECK(active.executing);
      CHECK(active.last_start == snapshot.now);
      CHECK(active.next_eligible == snapshot.now + 10000);
      if (starts.size() == 1) {
        platform.advance(1000);
      } else {
        scheduler.stop();
      }
    };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 10ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    REQUIRE(starts == std::vector<core::Time>{47000, 57000});
    const auto stats = scheduler.snapshot().tasks[0];
    CHECK(stats.late_starts == 0);
    CHECK(stats.max_wait == 37000);
    CHECK(stats.total_wait == 37000);
    CHECK_FALSE(stats.scheduled);
    scheduler.reset_statistics();
    CHECK(scheduler.snapshot().tasks[0].last_start == 57000);
  }

  TEST_CASE(
      "background callbacks can yield to normal work and replace a repeat") {
    test::Fake platform;
    Worker worker;
    test::TestModule normal;
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&worker, &normal});
    int normal_runs = 0;
    normal.first_action = [&] { ++normal_runs; };
    std::vector<core::Time> starts;
    worker.periodic = [&] {
      starts.push_back(platform.now());
      if (starts.size() == 1) {
        REQUIRE(scheduler.schedule<&Worker::Periodic>(worker, 2ms) ==
                core::Status::ok);
        REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
                core::Status::ok);
        CHECK(scheduler.yield() == core::Status::ok);
        CHECK(normal_runs == 1);
      } else {
        CHECK_FALSE(scheduler.snapshot().tasks[0].scheduled);
        scheduler.stop();
      }
    };
    REQUIRE(scheduler.run() == core::Status::ok);
    CHECK(starts == std::vector<core::Time>{10000, 12000});
  }

  TEST_CASE(
      "an interrupt can replace a pending background deadline and cancellation "
      "permits sleep") {
    test::Fake platform;
    Worker worker;
    test::TestModule normal;
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&worker, &normal});
    int runs = 0;
    normal.first_action = [&] {
      REQUIRE(scheduler.cancel<&Worker::Periodic>(worker) == core::Status::ok);
      CHECK_FALSE(scheduler.snapshot().tasks[0].scheduled);
      REQUIRE(scheduler.timer(3ms, test::Timer) == core::Status::ok);
    };
    test::timer_action = [&] {
      REQUIRE(scheduler.schedule<&Worker::Chunk>(worker, 2ms) ==
              core::Status::ok);
    };
    worker.chunk = [&] {
      ++runs;
      CHECK(platform.now() == 6000);
      CHECK(scheduler.snapshot().tasks[1].executing);
      scheduler.stop();
    };
    REQUIRE(scheduler.schedule<&Worker::Chunk>(worker, 7ms) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 1ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    CHECK(runs == 1);
    test::timer_action = {};
  }

  TEST_CASE(
      "round robin covers equal-time tasks and a log backlog, rechecking "
      "normal work each turn") {
    test::Fake platform;
    Worker worker;
    test::TestModule normal;
    std::string order;
    core::Subscriber subscriber{&order, [](void* p, const core::LogRecord&) {
                                  static_cast<std::string*>(p)->push_back('L');
                                }};
    auto logger = core::make_logger(platform, core::SubscriberList{subscriber});
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&worker, &normal}, logger);
    int calls = 0;
    worker.periodic = [&] {
      order += 'A';
      if (++calls == 3) {
        scheduler.stop();
        return;
      }
      REQUIRE(scheduler.schedule<&Worker::Periodic>(worker, 0us) ==
              core::Status::ok);
      REQUIRE(scheduler.post(test::First{}, &worker) == core::Status::ok);
    };
    normal.receiver = [&](test::Event) { order += 'E'; };
    worker.chunk = [&] {
      order += 'B';
      REQUIRE(scheduler.schedule<&Worker::Chunk>(worker, 0us) ==
              core::Status::ok);
    };
    REQUIRE(scheduler.log(core::Level::info, "one") == core::Status::ok);
    REQUIRE(scheduler.log(core::Level::info, "two") == core::Status::ok);
    REQUIRE(scheduler.log(core::Level::info, "shutdown flush") ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&Worker::Periodic>(worker, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&Worker::Chunk>(worker, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
#if TASUKI_LOGGING
    CHECK(order == "AEBLAEBLAL");
    CHECK(logger.counters().delivered == 3);
#else
    CHECK(order == "AEBAEBA");
#endif
  }
#if TASUKI_LOGGING
  TEST_CASE("the task table identifies idle-only work and reports its wait") {
    test::Fake platform;
    Worker worker;
    test::TestModule normal;
    test::Sink sink;
    auto logger =
        core::make_logger(platform, core::SubscriberList{sink.subscriber()});
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&worker, &normal}, logger);
    normal.first_action = [&] { platform.advance(15000); };
    worker.periodic = [&] { platform.advance(2); };
    normal.second_action = [&] {
      scheduler.log_statistics();
      scheduler.stop();
    };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 20ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    CHECK(std::any_of(
        sink.records.begin(), sink.records.end(), [](const auto& record) {
          return record.message ==
                 "worker/Periodic (bg) | 1 0 | 5000 5000.0 | 2 2 2.0 | 2 0";
        }));
  }

  TEST_CASE("log wait and delivery are timed separately across subscribers") {
    test::Fake platform;
    core::Subscriber sink{&platform, [](void* p, const core::LogRecord&) {
                            static_cast<test::Fake*>(p)->advance(4);
                          }};
    auto logger =
        core::make_logger<1>(platform, core::SubscriberList{sink, sink});
    test::TestModule normal;
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&normal}, logger);
    REQUIRE(scheduler.log(core::Level::info, "queued") == core::Status::ok);
    REQUIRE(scheduler.log(core::Level::info, "dropped") == core::Status::full);
    normal.first_action = [&] { platform.advance(12); };
    normal.second_action = [&] { scheduler.stop(); };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 30us) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    auto logs = logger.counters();
    CHECK(logs.max_wait == 12);
    CHECK(logs.total_delivery == 8);
    CHECK(logs.delivered == 1);
    CHECK(logs.dropped == 1);
  }
#endif
}  // namespace
