#pragma once

#include <array>
#include <cinttypes>
#include <cstdint>
#include <optional>
#include <span>
#include <tuple>

#include "core/enum/enum.h"
#include "core/schedule/module.hpp"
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
  // Execution: task context only; no interrupts are routed here.
  // Lifetime: borrows the table and nodes; both outlive the module.
  template <typename Event, typename... Nodes>
  class Runtime : public core::Module<Runtime<Event, Nodes...>, Event> {
    using Base = core::Module<Runtime<Event, Nodes...>, Event>;
    static constexpr std::size_t kCount = sizeof...(Nodes);

   public:
    Runtime(const char* name, std::span<const NodeInfo> table, Nodes&... nodes)
        : Base(name), table_(table), nodes_(&nodes...) {}

    static constexpr const char* name() { return "io"; }

    static constexpr auto commands() {
      return std::array{
          DAVEOS_COMMAND(
              Runtime, Tree, "tree",
              "List IO nodes in init order with identity and health"),
          DAVEOS_COMMAND(Runtime, Stats, "stats",
                         "Show transfer counters for IO nodes that keep them")};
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
        I_("#%u id %u %s %s %s", static_cast<unsigned>(index),
           static_cast<unsigned>(row.id), row.path, row.compatible,
           row.member == NodeInfo::kNoMember ? "-"
                                             : enum_name(health(row.member)));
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

   private:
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
    std::tuple<Nodes*...> nodes_;
    std::array<bool, kCount> initialized_{};
    std::optional<InitFailure> failure_;
  };


}  // namespace daveos::io
