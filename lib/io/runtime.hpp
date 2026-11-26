#pragma once

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cinttypes>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <tuple>

#include "core/enum/enum.h"
#include "core/schedule/module.hpp"
#include "core/state_machine/state_machine.hpp"
#include "hal/i2c/action.hpp"
#include "hal/status.h"
#include "hal/transaction.hpp"

namespace daveos::io {


#define DAVEOS_IO_HEALTH_VALUES(X) \
  X(absent)                        \
  X(down)                          \
  X(ready)                         \
  X(faulted)
  DAVEOS_ENUM(Health, std::uint8_t, DAVEOS_IO_HEALTH_VALUES)
#undef DAVEOS_IO_HEALTH_VALUES

  // One row per node present in the build, in init order (generated). Nodes
  // without C++ objects (an MCU, an unused bus) have member == kNoMember.
  struct NodeInfo {
    static constexpr std::uint16_t kNoMember = 0xffff;
    const char* path;
    const char* compatible;
    std::uint16_t id;      // io.lock identity
    std::uint16_t member;  // index into the Runtime's node pack
    // Automatic recovery of a faulted provider: first backoff and its cap,
    // doubling between attempts. 0 disables it (`auto_reset: off`).
    std::uint32_t backoff_ms = 100, max_backoff_ms = 5000;
  };

  // A generated dependency between two members: `consumer` uses `provider`.
  struct Edge {
    std::uint16_t consumer, provider;
  };

  struct InitFailure {
    std::size_t member;  // index into the node pack
    hal::Status status;
  };

  // The IO layer's scheduler module (default name "io"). It owns the
  // lifecycle of the generated provider objects; it does not own them.
  //
  // Admission: init() runs at stage1 only, before any transfer. It calls
  //   validate() on every node first, then init(scheduler) (or init()) in
  //   pack order, which the generator makes provider-first. Each hook is
  //   optional per node; this replaces hal::BusRegistry.
  // Failure: initialization is all-or-nothing. On the first failure the
  //   nodes already initialized are deinit()ed in reverse order, the failure
  //   is logged and kept, and init returns initialization_failed.
  // Execution: task context only; no interrupts are routed here. A 1 ms
  //   task ticks members that have tick(now), in init order, with the
  //   platform's monotonic microseconds.
  // Readiness: every tick, a member that becomes ready (initialized, not
  //   faulted) gets the next generation; consumers of a recovered provider
  //   are invalidate()d. Faulted I2C providers are reset automatically with
  //   a doubling backoff (NodeInfo::backoff_ms, 0 disables), which also
  //   covers a bus held low at startup.
  // Bus tools: `io scan [bus]` and `io reset [bus]` work on every member that
  //   is an I2C provider (acquire/release, probe, reset). Each request leases
  //   all selected buses at task time, rolling back on busy, so client
  //   sequences are never interleaved. A probe or reset rejected as busy by
  //   another client's in-flight transfer is retried on later ticks. A provider
  //   that is faulted after init (for example a held-low bus) gets one deferred
  //   startup reset.
  // Lifetime: borrows the table and nodes; both outlive the module.
  template <typename Event, typename Platform, typename... Nodes>
  class Runtime
      : public core::Module<Runtime<Event, Platform, Nodes...>, Event> {
    using Base = core::Module<Runtime<Event, Platform, Nodes...>, Event>;
    static constexpr std::size_t kCount = sizeof...(Nodes);
    static constexpr auto kProbeTimeout = std::chrono::milliseconds{10};
    static constexpr auto kResetTimeout = std::chrono::milliseconds{100};
    static constexpr std::size_t kBusyRetries = 1000;  // ticks, about 1 s

    template <typename Node>
    static constexpr bool kI2cBus =
        requires(Node & node, hal::i2c::Callback probe,
                 hal::Callback<hal::ResetResult> reset) {
          node.acquire();
          node.release();
          node.probe(hal::i2c::Address{0x08}, probe, std::nullopt);
          node.reset(reset, std::nullopt);
        };
    static constexpr std::array<bool, kCount> kI2cMembers{kI2cBus<Nodes>...};

   public:
    Runtime(const char* name, std::span<const NodeInfo> table,
            std::span<const Edge> edges, Platform& platform, Nodes&... nodes)
        : Base(name),
          table_(table),
          edges_(edges),
          platform_(platform),
          nodes_(&nodes...) {
      for (const auto& row : table_) {
        if (row.member < kCount) {
          backoff_ms_[row.member] = row.backoff_ms;
        }
      }
    }

    static constexpr const char* name() { return "io"; }

    static constexpr auto tasks() {
      return std::array{
          DAVEOS_PERIODIC(Runtime, Tick, std::chrono::milliseconds{1})};
    }

    static constexpr auto commands() {
      return std::array{
          DAVEOS_COMMAND(
              Runtime, Tree, "tree",
              "List IO nodes in init order with identity and health"),
          DAVEOS_COMMAND(Runtime, Stats, "stats",
                         "Show transfer counters for IO nodes that keep them"),
          DAVEOS_COMMAND(Runtime, Scan, "scan",
                         "Map ACK addresses on one or all I2C buses",
                         core::arg("bus")),
          DAVEOS_COMMAND(Runtime, Reset, "reset",
                         "Recover one or all I2C buses", core::arg("bus"))};
    }

    core::Status init(core::InitStage stage) {
      if (stage != core::InitStage::stage1) {
        return core::Status::ok;
      }
      failure_.reset();
      for (std::size_t index = 0; index < kCount && !failure_; ++index) {
        Visit(index, [&](auto& node) {
          if constexpr (requires { node.validate(); }) {
            const hal::Status status = node.validate();
            if (status != hal::Status::ok) {
              failure_ = InitFailure{index, status};
            }
          }
        });
      }
      for (std::size_t index = 0; index < kCount && !failure_; ++index) {
        Visit(index, [&](auto& node) {
          hal::Status status = hal::Status::ok;
          if constexpr (requires { node.init(this->scheduler()); }) {
            status = node.init(this->scheduler());
          } else if constexpr (requires { node.init(); }) {
            status = node.init();
          }
          if (status != hal::Status::ok) {
            failure_ = InitFailure{index, status};
            return;
          }
          initialized_[index] = true;
        });
      }
      if (!failure_) {
        // Startup recovery is the policy's first case: a provider faulted
        // at init is reset from the first task tick, never during init.
        return core::Status::ok;
      }
      for (std::size_t index = kCount; index-- > 0;) {
        if (initialized_[index]) {
          Visit(index, [](auto& node) {
            if constexpr (requires { node.deinit(); }) {
              node.deinit();
            }
          });
          initialized_[index] = false;
        }
      }
      E_("%s failed to initialize: %s", Path(failure_->member),
         enum_name(failure_->status));
      return core::Status::initialization_failed;
    }

    std::optional<InitFailure> initialization_failure() const {
      return failure_;
    }

    Health health(std::size_t member) const {
      if (member >= kCount || !initialized_[member]) {
        return failure_ && failure_->member == member ? Health::faulted
                                                      : Health::down;
      }
      bool faulted = false;
      Visit(member, [&](const auto& node) {
        if constexpr (requires { node.faulted(); }) {
          faulted = node.faulted();
        }
      });
      return faulted ? Health::faulted : Health::ready;
    }

    core::Status Tree() {
      I_("%u IO nodes in init order", static_cast<unsigned>(table_.size()));
      for (std::size_t index = 0; index < table_.size(); ++index) {
        const auto& row = table_[index];
        if (row.member == NodeInfo::kNoMember) {
          I_("#%u id %u %s %s -", static_cast<unsigned>(index),
             static_cast<unsigned>(row.id), row.path, row.compatible);
        } else {
          I_("#%u id %u %s %s %s gen %" PRIu32, static_cast<unsigned>(index),
             static_cast<unsigned>(row.id), row.path, row.compatible,
             enum_name(health(row.member)), generation_[row.member]);
        }
      }
      return core::Status::ok;
    }

    core::Status Stats() {
      bool any = false;
      for (std::size_t index = 0; index < kCount; ++index) {
        Visit(index, [&](auto& node) {
          if constexpr (requires { node.statistics(); }) {
            any = true;
            [[maybe_unused]] const hal::Statistics s = node.statistics();
            I_("%s: reads=%" PRIu32 "%s writes=%" PRIu32 "%s completed=%" PRIu32
               "%s failed=%" PRIu32 "%s timeouts=%" PRIu32 "%s",
               Path(index), Display(s.read_attempts), Over(s.read_attempts),
               Display(s.write_attempts), Over(s.write_attempts),
               Display(s.completed), Over(s.completed), Display(s.failed),
               Over(s.failed), Display(s.timed_out), Over(s.timed_out));
          }
        });
      }
      if (!any) {
        I_("no IO node keeps transfer counters");
      }
      return core::Status::ok;
    }

    // An absent `bus` selects every I2C provider; otherwise a node path.
    core::Status Scan(std::optional<std::string_view> bus) {
      return Select(bus, false);
    }

    core::Status Reset(std::optional<std::string_view> bus) {
      return Select(bus, true);
    }

    // Every 1 ms: members with tick(now) run in init order (after a failed
    // init, none do), then the bus tools advance.
    // Every 1 ms: members with tick(now) run in init order (after a failed
    // init, none do); readiness and recovery are evaluated; the bus tools
    // advance.
    void Tick() {
      if (!failure_) {
        const core::Time now = platform_.now();
        for (std::size_t index = 0; index < kCount; ++index) {
          if (!initialized_[index]) {
            continue;
          }
          Visit(index, [&](auto& node) {
            if constexpr (requires { node.tick(now); }) {
              node.tick(now);
            }
          });
        }
        Readiness(now);
      }
      tools_.tick(*this);
    }

    // Increments each time the member becomes ready again (1 after init).
    std::uint32_t generation(std::size_t member) const {
      return member < kCount ? generation_[member] : 0;
    }

   private:
    // Readiness generations and the automatic recovery policy.
    //
    // A member is ready when initialized and not faulted(). Becoming ready
    // increments its generation; from the second generation on (a recovery),
    // every member that consumes it gets invalidate(), so it re-establishes
    // its device state. A faulted I2C provider with a nonzero backoff is
    // reset through the bus tools after that backoff, doubling up to the
    // cap; a manual `io reset` and the automatic one share the same path.
    void Readiness(core::Time now) {
      for (std::size_t index = 0; index < kCount; ++index) {
        const bool ready = health(index) == Health::ready;
        if (ready && !member_ready_[index]) {
          member_ready_[index] = true;
          if (++generation_[index] > 1) {
            Invalidate(index);
          }
          backoff_us_[index] = 0;  // a recovered member backs off afresh
          retry_at_[index] = 0;
        } else if (!ready) {
          member_ready_[index] = false;
        }
        if (!ready && kI2cMembers[index] && backoff_ms_[index] && !requested_ &&
            now >= retry_at_[index]) {
          std::array<bool, kCount> one{};
          one[index] = true;
          if (Request(one, true) == core::Status::ok) {
            const std::uint64_t first =
                std::uint64_t{backoff_ms_[index]} * 1000;
            const std::uint64_t cap = std::uint64_t{MaxBackoffMs(index)} * 1000;
            backoff_us_[index] = backoff_us_[index]
                                     ? std::min(backoff_us_[index] * 2, cap)
                                     : first;
            retry_at_[index] = now + backoff_us_[index];
            I_("%s faulted: automatic reset", BusName(index));
          }
        }
      }
    }

    void Invalidate(std::size_t provider) {
      for (const auto& edge : edges_) {
        if (edge.provider != provider || edge.consumer >= kCount) {
          continue;
        }
        Visit(edge.consumer, [](auto& node) {
          if constexpr (requires { node.invalidate(); }) {
            node.invalidate();
          }
        });
      }
    }

    std::uint32_t MaxBackoffMs(std::size_t member) const {
      for (const auto& row : table_) {
        if (row.member == member) {
          return row.max_backoff_ms;
        }
      }
      return 5000;
    }

    core::Status Select(std::optional<std::string_view> bus, bool reset) {
      std::array<bool, kCount> selected{};
      bool any = false;
      for (const auto& row : table_) {
        if (row.member == NodeInfo::kNoMember || !kI2cMembers[row.member]) {
          continue;
        }
        if (!bus || *bus == row.path) {
          selected[row.member] = any = true;
        }
      }
      if (!any) {
        E_("no I2C bus %.*s", bus ? static_cast<int>(bus->size()) : 0,
           bus ? bus->data() : "");
        return core::Status::invalid_argument;
      }
      return Request(selected, reset);
    }

    core::Status Request(const std::array<bool, kCount>& selected, bool reset) {
      if (requested_) {
        return core::Status::busy;
      }
      // Task-only, nonblocking reservation; roll back partial acquisition.
      for (std::size_t index = 0; index < kCount; ++index) {
        if (!selected[index]) {
          continue;
        }
        bool acquired = true;
        VisitBus(index, [&](auto& node) { acquired = node.acquire(); });
        if (!acquired) {
          for (std::size_t previous = 0; previous < index; ++previous) {
            if (selected[previous]) {
              VisitBus(previous, [](auto& node) { node.release(); });
            }
          }
          return core::Status::busy;
        }
      }
      selected_ = selected;
      reset_requested_ = reset;
      requested_ = true;
      return core::Status::ok;
    }

    enum class State : std::uint8_t { idle, probing, resetting };

    class Tools : public core::StateMachine<Tools, State, State::idle, 3> {
     public:
      void Step(State cs, State& ns, Runtime& self) {
        switch (cs) {
          case State::idle:
            if (self.requested_) {
              self.bus_ = self.Next(0);
              self.BeginBus();
              ns = self.reset_requested_ ? State::resetting : State::probing;
            }
            break;
          case State::probing:
            if (self.ready_.load(std::memory_order_acquire)) {
              const auto status = self.completion_;
              if (self.RetryBusy(status)) {
                self.StartProbe();  // another client's transfer: same address
                break;
              }
              const bool error =
                  status != hal::Status::ok && status != hal::Status::nack;
              if (error) {
                self.ScanError(status);
              } else if (status == hal::Status::ok) {
                self.map_[self.address_] = '*';
              }
              if (error || ++self.address_ == 0x78) {
                if (!error) {
                  self.PrintMap();
                }
                self.bus_ = self.Next(self.bus_ + 1);
                if (self.bus_ == kCount) {
                  self.Finish();
                  ns = State::idle;
                } else {
                  self.BeginBus();
                }
              } else {
                self.StartProbe();
              }
            }
            break;
          case State::resetting:
            if (self.ready_.load(std::memory_order_acquire)) {
              if (self.RetryBusy(self.completion_)) {
                self.BeginBus();
                break;
              }
              self.ReportReset();
              self.bus_ = self.Next(self.bus_ + 1);
              if (self.bus_ == kCount) {
                self.Finish();
                ns = State::idle;
              } else {
                self.BeginBus();
              }
            }
            break;
        }
      }
    };

    // `busy` means another client's transfer holds the controller (clients
    // with single-transaction operations, such as an expander, do not take
    // the lease). Retry the same step on later ticks, up to a bound.
    bool RetryBusy(hal::Status status) {
      if (status == hal::Status::busy && busy_retries_ < kBusyRetries) {
        ++busy_retries_;
        return true;
      }
      busy_retries_ = 0;
      return false;
    }

    std::size_t Next(std::size_t from) const {
      while (from < kCount && !selected_[from]) {
        ++from;
      }
      return from;
    }

    template <typename Function>
    void VisitBus(std::size_t target, Function function) {
      Visit(target, [&](auto& node) {
        if constexpr (kI2cBus<std::remove_cvref_t<decltype(node)>>) {
          function(node);
        }
      });
    }

    const char* BusName(std::size_t member) {
      const char* name = Path(member);
      VisitBus(member, [&](auto& node) {
        if constexpr (requires { node.name(); }) {
          name = node.name();
        }
      });
      return name;
    }

    void Publish(hal::Status status) {
      completion_ = status;
      ready_.store(true, std::memory_order_release);
    }

    void ProbeDone(const hal::i2c::Result& result) { Publish(result.status); }

    void ResetDone(const hal::ResetResult& result) { Publish(result.status); }

    void BeginBus() {
      map_.fill(' ');
      address_ = 8;
      if (!reset_requested_) {
        StartProbe();
        return;
      }
      ready_.store(false, std::memory_order_relaxed);
      VisitBus(bus_, [&](auto& node) {
        const auto status = node.reset(
            hal::Callback<hal::ResetResult>::template bind<&Runtime::ResetDone>(
                *this),
            kResetTimeout);
        if (status != hal::Status::ok) {
          Publish(status);
        }
      });
    }

    void StartProbe() {
      ready_.store(false, std::memory_order_relaxed);
      VisitBus(bus_, [&](auto& node) {
        const auto status = node.probe(
            hal::i2c::Address{address_},
            hal::i2c::Callback::template bind<&Runtime::ProbeDone>(*this),
            kProbeTimeout);
        if (status != hal::Status::ok) {
          Publish(status);
        }
      });
    }

    void ReportReset() {
      if (completion_ == hal::Status::ok) {
        I_("%s reset: ok", BusName(bus_));
      } else {
        E_("%s reset: %s", BusName(bus_), enum_name(completion_));
      }
    }

    void Finish() {
      for (std::size_t index = 0; index < kCount; ++index) {
        if (selected_[index]) {
          VisitBus(index, [](auto& node) { node.release(); });
        }
      }
      requested_ = false;
      I_("I2C %s complete", reset_requested_ ? "reset" : "scan");
    }

    void ScanError([[maybe_unused]] hal::Status status) {
      E_("%s scan aborted at 0x%02" PRIx32 ": %s", BusName(bus_),
         static_cast<std::uint32_t>(address_), enum_name(status));
    }

    void PrintMap() {
      I_("%s ACK map (7-bit; reserved addresses not probed)", BusName(bus_));
      I_("   0 1 2 3 4 5 6 7 8 9 a b c d e f");
      for (std::uint32_t row = 0; row < 8; ++row) {
        std::array<char, 31> cells;
        cells.fill(' ');
        for (std::size_t column = 0; column < 16; ++column) {
          cells[column * 2] = map_[row * 16 + column];
        }
        I_("%02" PRIx32 " %.*s", row * 16, 31, cells.data());
      }
    }

    const char* Path(std::size_t member) const {
      for (const auto& row : table_) {
        if (row.member == member) {
          return row.path;
        }
      }
      return "?";
    }

    template <typename Function>
    void Visit(std::size_t target, Function function) const {
      std::size_t index = 0;
      std::apply(
          [&](auto*... nodes) {
            ((index++ == target ? (void)function(*nodes) : (void)0), ...);
          },
          nodes_);
    }

    static std::uint32_t Display(std::uint64_t value) {
      return static_cast<std::uint32_t>(
          std::min(value, std::uint64_t{UINT32_MAX}));
    }

    static const char* Over(std::uint64_t value) {
      return value > UINT32_MAX ? "+" : "";
    }

    std::span<const NodeInfo> table_;
    std::span<const Edge> edges_;
    Platform& platform_;
    std::tuple<Nodes*...> nodes_;
    std::array<bool, kCount> initialized_{};
    std::optional<InitFailure> failure_;
    // Readiness and recovery state per member.
    std::array<bool, kCount> member_ready_{};
    std::array<std::uint32_t, kCount> generation_{}, backoff_ms_{};
    std::array<std::uint64_t, kCount> backoff_us_{}, retry_at_{};
    // Bus tools state (scan/reset); the state machine is the only transition.
    Tools tools_;
    std::array<bool, kCount> selected_{};
    std::array<char, 128> map_{};
    std::atomic<bool> ready_{false};
    hal::Status completion_ = hal::Status::ok;
    std::size_t bus_ = 0;
    std::uint8_t address_ = 8;
    std::size_t busy_retries_ = 0;
    bool requested_ = false, reset_requested_ = false;
  };


}  // namespace daveos::io
