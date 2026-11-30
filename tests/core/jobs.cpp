#include <string>
#include <vector>

#include "support.hpp"

namespace {
  namespace core = tasuki::core;
  namespace test = testing;
  using namespace std::chrono_literals;

  // A job whose steps the test writes.
  struct Steps {
    std::function<core::JobStep(const core::JobTurn&)> step;
    unsigned calls = 0;
    core::Job job = core::Job::bind<&Steps::Step>(*this, "jobs", "steps");

    core::JobStep Step(const core::JobTurn& turn) {
      ++calls;
      return step(turn);
    }
  };

  TEST_CASE("a job steps in spare time until it reports done") {
    test::Fake platform;
    test::TestModule normal;
    auto scheduler =
        core::make_scheduler<test::Event>(platform, core::ModuleList{&normal});
    Steps steps;
    std::vector<std::string> order;
    steps.step = [&](const core::JobTurn& turn) {
      CHECK(turn.log_room() == core::JobTurn::kUnlimited);  // no logger
      order.push_back("step");
      return steps.calls == 3 ? core::JobStep::done : core::JobStep::more;
    };
    normal.first_action = [&] {
      order.push_back("first");
      REQUIRE(scheduler.start(steps.job) == core::Status::ok);
      CHECK(scheduler.start(steps.job) == core::Status::busy);
      REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 0us) ==
              core::Status::ok);
    };
    normal.second_action = [&] { order.push_back("second"); };
    normal.third_action = [&] { scheduler.stop(); };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::third>(normal, 1ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    // Normal work due now runs before the job's first step.
    CHECK(order ==
          std::vector<std::string>{"first", "second", "step", "step", "step"});
    CHECK_FALSE(steps.job.active());
    CHECK(scheduler.cancel(steps.job) == core::Status::not_found);
  }

  TEST_CASE("a listing job fills the log queue and waits while it is full") {
    test::Fake platform;
    test::TestModule normal;
    test::Sink sink;
    auto logger =
        core::make_logger<4>(platform, core::SubscriberList{sink.subscriber()});
    auto scheduler = core::make_scheduler<test::Event>(
        platform, core::ModuleList{&normal}, logger);
    Steps steps;
    unsigned printed = 0, empty_turns = 0;
    steps.step = [&](const core::JobTurn& turn) {
      if (steps.calls == 1) {
        // Four free, one kept for others; logging compiled out discards all.
        CHECK(turn.log_room() ==
              (TASUKI_LOGGING ? 3 : core::JobTurn::kUnlimited));
      }
      if (turn.log_room() == 0) {
        ++empty_turns;
      }
      for (std::size_t room = turn.log_room(); room && printed < 20; --room) {
        scheduler.log(core::Level::info, "row {}", printed++);
      }
      if (printed == 20) {
        return core::JobStep::done;
      }
      return core::JobStep::log_full;
    };
    normal.first_action = [&] {
      REQUIRE(scheduler.start(steps.job) == core::Status::ok);
    };
    normal.second_action = [&] { scheduler.stop(); };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 1ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
#if TASUKI_LOGGING
    REQUIRE(sink.records.size() == 20);
    for (unsigned i = 0; i < 20; ++i) {
      CHECK(sink.records[i].message == "row " + std::to_string(i));
      CHECK(sink.records[i].module == "jobs");  // the job's context
      CHECK(sink.records[i].task == "steps");
    }
#endif
    CHECK(logger.counters().dropped == 0);
    // log_full means no turn until room returns.
    CHECK(empty_turns == 0);
  }

  TEST_CASE("active jobs take turns and share one place with other work") {
    test::Fake platform;
    test::TestModule normal;
    auto scheduler =
        core::make_scheduler<test::Event>(platform, core::ModuleList{&normal});
    Steps a, b;
    std::string order;
    a.step = [&](const core::JobTurn&) {
      order += 'a';
      return a.calls == 3 ? core::JobStep::done : core::JobStep::more;
    };
    b.step = [&](const core::JobTurn&) {
      order += 'b';
      return b.calls == 2 ? core::JobStep::done : core::JobStep::more;
    };
    normal.first_action = [&] {
      REQUIRE(scheduler.start(a.job) == core::Status::ok);
      REQUIRE(scheduler.start(b.job) == core::Status::ok);
    };
    normal.second_action = [&] { scheduler.stop(); };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 1ms) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
    CHECK(order == "ababa");
  }

  TEST_CASE("cancelling, restarting and stopping end jobs") {
    test::Fake platform;
    test::TestModule normal;
    auto scheduler =
        core::make_scheduler<test::Event>(platform, core::ModuleList{&normal});
    Steps steps, forever;
    unsigned restarts = 0;
    steps.step = [&](const core::JobTurn&) {
      if (steps.calls == 2 && restarts++ == 0) {
        // Cancel and restart from inside a step: the restart wins, so the
        // step's own "done" does not end the new run.
        CHECK(scheduler.cancel(steps.job) == core::Status::ok);
        CHECK(scheduler.start(steps.job) == core::Status::ok);
        return core::JobStep::done;
      }
      return steps.calls == 4 ? core::JobStep::done : core::JobStep::more;
    };
    forever.step = [&](const core::JobTurn&) {
      platform.advance(10);  // a step takes time; fake time moves only so
      return core::JobStep::more;
    };
    normal.first_action = [&] {
      REQUIRE(scheduler.start(steps.job) == core::Status::ok);
      REQUIRE(scheduler.start(forever.job) == core::Status::ok);
    };
    normal.second_action = [&] {
      CHECK_FALSE(steps.job.active());
      CHECK(steps.calls == 4);
      CHECK(forever.job.active());
      scheduler.stop();
    };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 1ms) ==
            core::Status::ok);
    // A job that never finishes keeps the scheduler from idling; normal work
    // still runs when it falls due.
    REQUIRE(scheduler.run() == core::Status::ok);
    CHECK_FALSE(forever.job.active());  // stop discards it
    CHECK(scheduler.start(forever.job) == core::Status::not_running);
  }

  TEST_CASE("cancel stops a job between steps; yield never runs one") {
    test::Fake platform;
    test::TestModule normal;
    auto scheduler =
        core::make_scheduler<test::Event>(platform, core::ModuleList{&normal});
    Steps steps;
    steps.step = [&](const core::JobTurn&) {
      platform.advance(10);
      return core::JobStep::more;
    };
    normal.first_action = [&] {
      REQUIRE(scheduler.start(steps.job) == core::Status::ok);
      CHECK(scheduler.yield() == core::Status::empty);
      CHECK(steps.calls == 0);
      REQUIRE(scheduler.schedule<&test::TestModule::second>(normal, 100us) ==
              core::Status::ok);
    };
    normal.second_action = [&] {
      CHECK(steps.calls > 0);
      CHECK(scheduler.cancel(steps.job) == core::Status::ok);
      steps.step = [&](const core::JobTurn&) {
        FAIL("a cancelled job stepped");
        return core::JobStep::done;
      };
      REQUIRE(scheduler.schedule<&test::TestModule::third>(normal, 100us) ==
              core::Status::ok);
    };
    normal.third_action = [&] { scheduler.stop(); };
    REQUIRE(scheduler.schedule<&test::TestModule::first>(normal, 0us) ==
            core::Status::ok);
    REQUIRE(scheduler.run() == core::Status::ok);
  }
}  // namespace
