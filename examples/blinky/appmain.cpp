// Blinky: a UART console with the board commands, and the board's first LED
// (its `led1` signal) toggled every 500 ms. io.hpp is generated from
// app.io.yaml and the board's description.
#include "appmain.h"

#include "board_console.hpp"
#include "io.hpp"

namespace app {
  using std::chrono_literals::operator""ms;

  class Blink final : public core::Module<Blink, Event> {
   public:
    explicit Blink(gen::Io& io) : io_(io) {}

    static constexpr const char* name() { return "blink"; }

    static constexpr auto tasks() {
      return std::array{TASUKI_PERIODIC(Blink, Toggle, 500ms)};
    }

   private:
    void Toggle() {
      on_ = !on_;
      (void)io_.signals.write(gen::signals::led1, on_);
    }

    gen::Io& io_;
    bool on_ = false;
  };

  Blink blink{board::console::io};
  auto application = board::console::MakeApplication(blink);
}  // namespace app

extern "C" void TIM2_IRQHandler() { board::console::TimerInterrupt(); }

extern "C" void appmain() { board::console::Run(app::application); }
