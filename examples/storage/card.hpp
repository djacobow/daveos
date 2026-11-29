#pragma once

#include "io.hpp"
#include "platform/stm32/app_types.hpp"

namespace app {


  // Probes the generated SD card (app.io.yaml `sd0`, a gen::Io member the io
  // runtime initializes and ticks) once dispatch starts, and reports the
  // result. Mount it with `fs mount`; `card probe` re-initializes after
  // removal or an error.
  class Card : public core::Module<Card> {
   public:
    explicit Card(gen::Io::Sd0& card) : card_(card) {}

    static constexpr const char* name() { return "card"; }

    static constexpr auto tasks() {
      return std::array{
          TASUKI_PERIODIC(Card, Report, std::chrono::milliseconds{1})};
    }

    static constexpr auto commands() {
      return std::array{
          TASUKI_COMMAND(Card, Probe, "probe", "Initialize the SD card")};
    }

    core::Status init(core::InitStage stage) {
      return stage == core::InitStage::stage1 ? core::Status::ok : Probe();
    }

    core::Status Probe() {
      reported_ = false;
      return card_.session().request() == tasuki::hal::Status::ok
                 ? core::Status::ok
                 : core::Status::busy;
    }

   private:
    void Report() {
      auto& session = card_.session();
      if (!reported_ && !session.running()) {
        reported_ = true;
        if (session.ready()) {
          I_("SD card ready: {} MiB",
             static_cast<std::uint32_t>(session.card().sectors / 2048));
        } else {
          E_("SD card not ready: {} (CMD{})", session.error(),
             session.command());
        }
      }
    }

    gen::Io::Sd0& card_;
    bool reported_ = true;
  };


}  // namespace app
