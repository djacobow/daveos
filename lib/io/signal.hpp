#pragma once

#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <type_traits>
#include <variant>

#include "core/enum/enum.h"
#include "core/format/format.hpp"
#include "core/foundation/types.hpp"
#include "io/analog.hpp"
#include "io/gpio.hpp"
#include "io/units.hpp"

// The signal layer (docs/spec/io.md, "Signals"): typed, named values above
// the device layer. A signal names one provider channel (an MCU line, an
// expander pin, an analog input); no device can name a signal.
namespace tasuki::io {


#define TASUKI_IO_SAMPLE_STATUS_VALUES(X) \
  X(ok)                                   \
  X(not_attempted)                        \
  X(device_error)                         \
  X(out_of_range)                         \
  X(absent)                               \
  X(inactive)
  TASUKI_ENUM(SampleStatus, std::uint8_t, TASUKI_IO_SAMPLE_STATUS_VALUES)
#undef TASUKI_IO_SAMPLE_STATUS_VALUES

  // Signal-layer request outcomes; not transport statuses (hal::Status).
#define TASUKI_IO_STATUS_VALUES(X) \
  X(ok)                            \
  X(busy)                          \
  X(invalid_argument)              \
  X(wrong_mode)                    \
  X(unavailable)
  TASUKI_ENUM(Status, std::uint8_t, TASUKI_IO_STATUS_VALUES)
#undef TASUKI_IO_STATUS_VALUES

#define TASUKI_IO_DIRECTION_VALUES(X) \
  X(in)                               \
  X(out)                              \
  X(inout)
  TASUKI_ENUM(Direction, std::uint8_t, TASUKI_IO_DIRECTION_VALUES)
#undef TASUKI_IO_DIRECTION_VALUES

#define TASUKI_IO_KIND_VALUES(X) \
  X(level)                       \
  X(boolean)                     \
  X(uint)                        \
  X(sint)                        \
  X(quantity)
  TASUKI_ENUM(Kind, std::uint8_t, TASUKI_IO_KIND_VALUES)
#undef TASUKI_IO_KIND_VALUES

#define TASUKI_IO_MODE_VALUES(X) \
  X(in)                          \
  X(out)
  TASUKI_ENUM(Mode, std::uint8_t, TASUKI_IO_MODE_VALUES)
#undef TASUKI_IO_MODE_VALUES

  // A quantity in SI units; the signal's descriptor knows its dimension and
  // display unit.
  struct QuantityValue {
    float si = 0.0f;
    friend constexpr bool operator==(const QuantityValue&,
                                     const QuantityValue&) = default;
  };

  // Untyped access (console, telemetry): exactly the native kinds. All
  // alternatives are trivially copyable, so it is never valueless; use
  // std::get_if or std::visit, never the throwing std::get.
  using Value = std::variant<gpio::Level, bool, std::uint32_t, std::int32_t,
                             QuantityValue>;

  // Views a descriptor offers; the generated handle type carries them.
  namespace views {
    inline constexpr unsigned raw = 1u << 0;       // channel code
    inline constexpr unsigned volts = 1u << 1;     // pin voltage
    inline constexpr unsigned floating = 1u << 2;  // quantity value
    inline constexpr unsigned level = 1u << 3;     // bool before polarity
    inline constexpr unsigned readback = 1u << 4;  // observed output
  }                                                // namespace views

  // The last good reading and its age at the moment of read() (D7).
  template <typename T>
  struct Reading {
    T value;
    core::Time age;  // microseconds since capture
  };

  // `status` is the most recent attempt; `last` the most recent success,
  // empty until the first one: a never-read signal has no value and no age.
  template <typename T>
  struct Sample {
    SampleStatus status = SampleStatus::not_attempted;
    std::optional<Reading<T>> last;
  };

  struct ModeState {
    Mode commanded = Mode::in;
    std::optional<Mode> confirmed;  // empty while unknown
  };

  // Typed handles. The direction is the type; the native kind is T.
  template <typename T, unsigned Views = 0>
  struct InputRef {
    using value_type = T;
    static constexpr unsigned kViews = Views;
    std::uint16_t index;
  };

  template <typename T, unsigned Views = 0>
  struct OutputRef {
    using value_type = T;
    static constexpr unsigned kViews = Views;
    std::uint16_t index;
  };

  template <typename T, unsigned Views = 0>
  struct InoutRef {
    using value_type = T;
    static constexpr unsigned kViews = Views;
    std::uint16_t index;
  };

  template <typename Ref>
  concept Readable = requires {
                       typename Ref::value_type;
                       Ref::kViews;
                     };

  template <typename Ref>
  concept Writable =
      std::same_as<Ref, OutputRef<typename Ref::value_type, Ref::kViews>> ||
      std::same_as<Ref, InoutRef<typename Ref::value_type, Ref::kViews>>;

  // A signal's provider channel, built from a generated provider member.
  using Channel = std::variant<gpio::Line, gpio::Pin, analog::In, analog::Out>;

  // Generated, constant description of one signal.
  struct SignalInfo {
    const char* path;
    std::uint16_t id;  // io.lock identity
    Direction direction;
    Kind kind;
    std::uint32_t period_us = 0;  // sampling (inputs) or readback period
    unsigned views = 0;
    bool active_low = false;      // bool kind: true drives/reads low
    bool configure_line = false;  // apply line_mode (MCU lines)
    gpio::Mode line_mode = gpio::Mode::input;
    // On-chip (MCU) line: set up before any device initializes, so board
    // and fixture pins (a device's power switch, say) are in order first.
    bool early = false;
    // Outputs: driven to this at startup (`initial:`); for the bool kind,
    // true is asserted, for the level kind, true is high.
    bool has_initial = false;
    bool initial = false;
    // Microseconds devices wait after this output takes its start level (a
    // supply rising, say); applies to early (on-chip) lines.
    std::uint32_t settle_us = 0;
    float volts_per_code = 0.0f;  // analog with full-scale metadata
    // Pipeline, SI in and out: channel to signal for inputs, signal to
    // channel for outputs; `inverse` maps an output's readback back.
    float (*convert)(float) = nullptr;
    float (*inverse)(float) = nullptr;
    std::uint32_t max_code = 0;  // analog outputs: largest code
    bool filtered = false;
    float alpha = 1.0f, max_step = 0.0f;  // ewma
    bool has_range = false;
    float range_low = 0.0f, range_high = 0.0f;    // SI
    const char* unit = "";                        // display unit
    float unit_scale = 1.0f, unit_offset = 0.0f;  // display = (si-offset)/scale
  };

  // Per-signal runtime state; the generated aggregate holds an array.
  struct SignalState {
    SampleStatus status = SampleStatus::not_attempted;
    bool has_last = false, has_raw = false, has_readback = false;
    Value last{};
    core::Time captured_at = 0;
    std::int32_t raw = 0;
    core::Time raw_at = 0;
    SampleStatus readback_status = SampleStatus::not_attempted;
    Value readback{};
    core::Time readback_at = 0;
    core::Time due = 0;
    bool in_flight = false;
    // Outputs and modes.
    bool driven = false, pending = false;
    Value commanded{};
    Mode commanded_mode = Mode::in;
    bool mode_known = false, mode_pending = false;
    Mode confirmed_mode = Mode::in;
    // Filter and statistics.
    bool seeded = false;
    float filter = 0.0f;
    std::uint32_t samples = 0, failures = 0;
    core::Time first_sample = 0;
  };

  // Formats a value for the console: levels and bools as words, quantities
  // in the display unit to six significant digits (no floating-point printf).
  inline void FormatValue(char* out, std::size_t size, const SignalInfo& info,
                          const Value& value) {
    if (const auto* level = std::get_if<gpio::Level>(&value)) {
      ::tasuki::core::format_to(std::span<char>(out, size), "{}",
                                enum_name(*level));
    } else if (const auto* flag = std::get_if<bool>(&value)) {
      ::tasuki::core::format_to(std::span<char>(out, size), "{}",
                                *flag ? "true" : "false");
    } else if (const auto* u = std::get_if<std::uint32_t>(&value)) {
      ::tasuki::core::format_to(std::span<char>(out, size), "{}", *u);
    } else if (const auto* s = std::get_if<std::int32_t>(&value)) {
      ::tasuki::core::format_to(std::span<char>(out, size), "{}", *s);
    } else if (const auto* q = std::get_if<QuantityValue>(&value)) {
      const float shown = (q->si - info.unit_offset) / info.unit_scale;
      const char* sign = shown < 0 ? "-" : "";
      float magnitude = std::fabs(shown);
      std::uint32_t digits = 6, power = 1000000;
      while (digits > 0 && magnitude * static_cast<float>(power) >= 1e6f) {
        --digits;
        power /= 10;
      }
      if (magnitude >= 4e9f) {
        ::tasuki::core::format_to(std::span<char>(out, size), "{}>4e9 {}", sign,
                                  info.unit);
        return;
      }
      const auto scaled = static_cast<std::uint32_t>(
          std::lround(magnitude * static_cast<float>(power)));
      if (digits == 0) {
        ::tasuki::core::format_to(std::span<char>(out, size), "{}{} {}", sign,
                                  scaled, info.unit);
      } else {
        // The fraction, zero-padded to `digits` places (at most six).
        std::array<char, 8> fraction{};
        std::uint32_t rest = scaled % power;
        for (auto i = digits; i > 0; --i) {
          fraction[i - 1] = static_cast<char>('0' + rest % 10);
          rest /= 10;
        }
        ::tasuki::core::format_to(
            std::span<char>(out, size), "{}{}.{} {}", sign, scaled / power,
            std::string_view(fraction.data(), digits), info.unit);
      }
    }
  }

  // The signal store and its sampling task.
  //
  // Admission: task context only (the io runtime's tick and console, and
  //   application modules). Nothing here runs from interrupts.
  // Sampling: tick(now) acquires each due signal: MCU lines by one register
  //   read, expander pins from the provider's sample cache, analog channels
  //   by request() and a later result(). A busy converter is retried on the
  //   next tick. Age is measured from the capture time the provider reports.
  // Outputs: write() on an MCU line sets the level and, the first time,
  //   configures the line as an output (level first, so no glitch). On a
  //   deferred pin it is a request; read() keeps the last confirmed value
  //   and pending() is true until the provider confirms.
  // Modes (inout): set_mode() requests a direction; out needs its level.
  //   A confirmed change clears the last reading (a sampled input and a
  //   commanded output are different facts).
  // Lifetime: borrows the descriptors, channels and state; all outlive it.
  template <typename Platform>
  class Signals {
   public:
    Signals(std::span<const SignalInfo> info, std::span<Channel> channels,
            std::span<SignalState> state, Platform& platform)
        : info_(info),
          channels_(channels),
          state_(state),
          platform_(platform) {}

    std::size_t size() const { return info_.size(); }

    const SignalInfo& info(std::size_t index) const { return info_[index]; }

    const SignalState& state(std::size_t index) const { return state_[index]; }

    std::optional<std::size_t> find(std::string_view path) const {
      for (std::size_t index = 0; index < info_.size(); ++index) {
        if (path == info_[index].path) {
          return index;
        }
      }
      return std::nullopt;
    }

    // On-chip GPIO first: applies the declared line modes, inout initial
    // modes and output start levels of signals on MCU lines. The io runtime
    // calls it before any device initializes, and then waits the returned
    // settle time (the longest declared) before initializing devices.
    core::Time init_early() {
      core::Time settle = 0;
      for (std::size_t index = 0; index < info_.size(); ++index) {
        if (info_[index].early) {
          Start(index);
          if (info_[index].settle_us > settle) {
            settle = info_[index].settle_us;
          }
        }
      }
      return settle;
    }

    // The same for every other signal; the io runtime calls it after every
    // provider has initialized.
    void init() {
      for (std::size_t index = 0; index < info_.size(); ++index) {
        if (!info_[index].early) {
          Start(index);
        }
      }
    }

    void tick(core::Time now) {
      for (std::size_t index = 0; index < info_.size(); ++index) {
        Confirm(index, now);
        Poll(index, now);
      }
    }

    // ----- typed access ----------------------------------------------------
    template <Readable Ref>
    io::Sample<typename Ref::value_type> read(Ref ref) const {
      const auto& state = state_[ref.index];
      io::Sample<typename Ref::value_type> sample{state.status, std::nullopt};
      if (state.has_last) {
        sample.last = Reading<typename Ref::value_type>{
            Native<typename Ref::value_type>(state.last),
            Age(state.captured_at)};
      }
      return sample;
    }

    template <Writable Ref>
    Status write(Ref ref, typename Ref::value_type value) {
      return Write(ref.index, Encode(value));
    }

    template <typename T, unsigned V>
    Status set_mode(InoutRef<T, V> ref, Mode mode) {
      if (mode == Mode::out) {
        return Status::invalid_argument;  // an output needs its level (D5)
      }
      return RequestMode(ref.index, mode, std::nullopt);
    }

    template <typename T, unsigned V>
    Status set_mode(InoutRef<T, V> ref, Mode mode, T value) {
      return RequestMode(ref.index, mode, Encode(value));
    }

    template <typename T, unsigned V>
    ModeState mode(InoutRef<T, V> ref) const {
      return Modes(ref.index);
    }

    template <Readable Ref>
    bool pending(Ref ref) const {
      return state_[ref.index].pending || state_[ref.index].mode_pending;
    }

    template <Readable Ref>
      requires((Ref::kViews & views::readback) != 0)
    io::Sample<typename Ref::value_type> read_back(Ref ref) const {
      const auto& state = state_[ref.index];
      io::Sample<typename Ref::value_type> sample{state.readback_status,
                                                  std::nullopt};
      if (state.has_readback) {
        sample.last = Reading<typename Ref::value_type>{
            Native<typename Ref::value_type>(state.readback),
            Age(state.readback_at)};
      }
      return sample;
    }

    template <Readable Ref>
      requires((Ref::kViews & views::raw) != 0)
    io::Sample<std::int32_t> read_raw(Ref ref) const {
      const auto& state = state_[ref.index];
      io::Sample<std::int32_t> sample{state.status, std::nullopt};
      if (state.has_raw) {
        sample.last = Reading<std::int32_t>{state.raw, Age(state.raw_at)};
      }
      return sample;
    }

    template <Readable Ref>
      requires((Ref::kViews & views::volts) != 0)
    io::Sample<units::Volts> read_volts(Ref ref) const {
      const auto& state = state_[ref.index];
      io::Sample<units::Volts> sample{state.status, std::nullopt};
      if (state.has_raw) {
        sample.last =
            Reading<units::Volts>{units::Volts{static_cast<float>(state.raw) *
                                               info_[ref.index].volts_per_code},
                                  Age(state.raw_at)};
      }
      return sample;
    }

    // The electrical level behind a bool signal (before polarity).
    template <Readable Ref>
      requires((Ref::kViews & views::level) != 0)
    io::Sample<gpio::Level> read_level(Ref ref) const {
      const auto sample = read(ref);
      io::Sample<gpio::Level> result{sample.status, std::nullopt};
      if (sample.last) {
        result.last = Reading<gpio::Level>{
            LevelOf(ref.index, Value{sample.last->value}), sample.last->age};
      }
      return result;
    }

    // ----- untyped access --------------------------------------------------
    io::Sample<Value> read_any(std::size_t index) const {
      const auto& state = state_[index];
      io::Sample<Value> sample{state.status, std::nullopt};
      if (state.has_last) {
        sample.last = Reading<Value>{state.last, Age(state.captured_at)};
      }
      return sample;
    }

    io::Sample<Value> read_back_any(std::size_t index) const {
      const auto& state = state_[index];
      io::Sample<Value> sample{state.readback_status, std::nullopt};
      if (state.has_readback) {
        sample.last = Reading<Value>{state.readback, Age(state.readback_at)};
      }
      return sample;
    }

    // Rejects an input, a kind mismatch (invalid_argument) and an inout
    // signal not in out mode (wrong_mode).
    Status write_any(std::size_t index, const Value& value) {
      if (index >= info_.size() || info_[index].direction == Direction::in ||
          !Matches(info_[index].kind, value)) {
        return Status::invalid_argument;
      }
      return Write(index, value);
    }

    Status set_mode_any(std::size_t index, Mode mode,
                        std::optional<Value> value) {
      if (index >= info_.size() || info_[index].direction != Direction::inout ||
          (mode == Mode::out &&
           (!value || !Matches(info_[index].kind, *value)))) {
        return Status::invalid_argument;
      }
      return RequestMode(index, mode, mode == Mode::out ? value : std::nullopt);
    }

    ModeState mode_any(std::size_t index) const { return Modes(index); }

    bool pending_any(std::size_t index) const {
      return state_[index].pending || state_[index].mode_pending;
    }

   private:
    core::Time Age(core::Time captured) const {
      const core::Time now = platform_.now();
      return now > captured ? now - captured : 0;
    }

    template <typename T>
    static T Native(const Value& value) {
      if constexpr (std::is_same_v<T, gpio::Level> || std::is_same_v<T, bool> ||
                    std::is_same_v<T, std::uint32_t> ||
                    std::is_same_v<T, std::int32_t>) {
        const auto* native = std::get_if<T>(&value);
        return native ? *native : T{};
      } else {
        const auto* quantity = std::get_if<QuantityValue>(&value);
        return T{quantity ? quantity->si : 0.0f};
      }
    }

    template <typename T>
    static Value Encode(T value) {
      if constexpr (std::is_same_v<T, gpio::Level> || std::is_same_v<T, bool> ||
                    std::is_same_v<T, std::uint32_t> ||
                    std::is_same_v<T, std::int32_t>) {
        return Value{value};
      } else {
        return Value{QuantityValue{value.si()}};
      }
    }

    static bool Matches(Kind kind, const Value& value) {
      switch (kind) {
        case Kind::level:
          return std::holds_alternative<gpio::Level>(value);
        case Kind::boolean:
          return std::holds_alternative<bool>(value);
        case Kind::uint:
          return std::holds_alternative<std::uint32_t>(value);
        case Kind::sint:
          return std::holds_alternative<std::int32_t>(value);
        case Kind::quantity:
          return std::holds_alternative<QuantityValue>(value);
      }
      return false;
    }

    // Electrical level for a level or bool value.
    gpio::Level LevelOf(std::size_t index, const Value& value) const {
      if (const auto* level = std::get_if<gpio::Level>(&value)) {
        return *level;
      }
      const bool asserted =
          std::get_if<bool>(&value) && *std::get_if<bool>(&value);
      return asserted != info_[index].active_low ? gpio::Level::high
                                                 : gpio::Level::low;
    }

    Value FromLevel(std::size_t index, gpio::Level level) const {
      if (info_[index].kind == Kind::boolean) {
        return Value{(level == gpio::Level::high) != info_[index].active_low};
      }
      return Value{level};
    }

    ModeState Modes(std::size_t index) const {
      const auto& state = state_[index];
      ModeState result{state.commanded_mode, std::nullopt};
      if (state.mode_known) {
        result.confirmed = state.confirmed_mode;
      }
      return result;
    }

    bool OutputMode(std::size_t index) const {
      const auto& state = state_[index];
      return info_[index].direction == Direction::out ||
             (state.mode_known && state.confirmed_mode == Mode::out &&
              state.commanded_mode == Mode::out);
    }

    void Start(std::size_t index) {
      const auto& info = info_[index];
      auto& state = state_[index];
      if (info.direction == Direction::inout) {
        state.commanded_mode = Mode::in;
        (void)RequestMode(index, Mode::in, std::nullopt);
      } else if (info.direction == Direction::in && info.configure_line) {
        if (const auto* line = std::get_if<gpio::Line>(&channels_[index])) {
          (void)line->configure(info.line_mode);
        }
      } else if (info.direction == Direction::out && info.has_initial) {
        const Value value =
            info.kind == Kind::level
                ? Value{info.initial ? gpio::Level::high : gpio::Level::low}
                : Value{info.initial};
        (void)Write(index, value);
      }
    }

    Status Write(std::size_t index, const Value& value) {
      const auto& info = info_[index];
      auto& state = state_[index];
      if (info.direction == Direction::in) {
        return Status::invalid_argument;
      }
      if (!OutputMode(index)) {
        return Status::wrong_mode;
      }
      const auto level = LevelOf(index, value);
      const core::Time now = platform_.now();
      if (const auto* line = std::get_if<gpio::Line>(&channels_[index])) {
        line->set(level);  // latched before the driver is enabled
        if (!state.driven) {
          if (line->configure(info.configure_line
                                  ? info.line_mode
                                  : gpio::Mode::output) != hal::Status::ok) {
            return Status::unavailable;
          }
          state.driven = true;
        }
        Commit(state, value, now);
        return Status::ok;
      }
      if (const auto* pin = std::get_if<gpio::Pin>(&channels_[index])) {
        const auto status =
            state.driven ? pin->write(level)
                         : pin->set_direction(gpio::Direction::output, level);
        if (status != hal::Status::ok) {
          return Status::unavailable;
        }
        state.driven = true;
        state.commanded = value;
        state.pending = true;
        return Status::ok;
      }
      if (const auto* out = std::get_if<analog::Out>(&channels_[index])) {
        const auto code = Code(index, value);
        if (!code) {
          return Status::invalid_argument;
        }
        if (out->write(*code) != hal::Status::ok) {
          return Status::unavailable;
        }
        state.commanded = value;
        state.pending = true;
        return Status::ok;
      }
      return Status::invalid_argument;
    }

    // An output value as a DAC code: raw codes as given, quantities through
    // the declared range, the pipeline and the channel's volts per code.
    // Out-of-range values are rejected, never clamped.
    std::optional<std::uint32_t> Code(std::size_t index,
                                      const Value& value) const {
      const auto& info = info_[index];
      if (const auto* raw = std::get_if<std::uint32_t>(&value)) {
        return *raw <= info.max_code ? std::optional{*raw} : std::nullopt;
      }
      const auto* quantity = std::get_if<QuantityValue>(&value);
      if (!quantity || info.volts_per_code <= 0.0f ||
          (info.has_range &&
           (quantity->si < info.range_low || quantity->si > info.range_high))) {
        return std::nullopt;
      }
      const float volts =
          info.convert ? info.convert(quantity->si) : quantity->si;
      const float code = std::round(volts / info.volts_per_code);
      if (!std::isfinite(code) || code < 0.0f ||
          code > static_cast<float>(info.max_code)) {
        return std::nullopt;
      }
      return static_cast<std::uint32_t>(code);
    }

    Status RequestMode(std::size_t index, Mode mode,
                       std::optional<Value> value) {
      const auto& info = info_[index];
      auto& state = state_[index];
      if (info.direction != Direction::inout) {
        return Status::invalid_argument;
      }
      if (state.mode_pending || state.pending) {
        return Status::busy;
      }
      const core::Time now = platform_.now();
      if (const auto* line = std::get_if<gpio::Line>(&channels_[index])) {
        hal::Status status = hal::Status::ok;
        if (mode == Mode::out) {
          line->set(LevelOf(index, *value));
          status = line->configure(
              info.configure_line && (info.line_mode == gpio::Mode::output ||
                                      info.line_mode == gpio::Mode::open_drain)
                  ? info.line_mode
                  : gpio::Mode::output);
        } else {
          status = line->configure(
              info.configure_line && info.line_mode != gpio::Mode::output &&
                      info.line_mode != gpio::Mode::open_drain
                  ? info.line_mode
                  : gpio::Mode::input);
        }
        if (status != hal::Status::ok) {
          return Status::unavailable;
        }
        state.commanded_mode = mode;
        ModeConfirmed(state, mode);
        if (mode == Mode::out) {
          state.driven = true;
          Commit(state, *value, now);
        }
        return Status::ok;
      }
      if (const auto* pin = std::get_if<gpio::Pin>(&channels_[index])) {
        const auto status = mode == Mode::out
                                ? pin->set_direction(gpio::Direction::output,
                                                     LevelOf(index, *value))
                                : pin->set_direction(gpio::Direction::input);
        if (status != hal::Status::ok) {
          return Status::unavailable;
        }
        state.commanded_mode = mode;
        state.mode_pending = true;
        if (mode == Mode::out) {
          state.commanded = *value;
        }
        return Status::ok;
      }
      return Status::invalid_argument;
    }

    void ModeConfirmed(SignalState& state, Mode mode) {
      if (!state.mode_known || state.confirmed_mode != mode) {
        state.has_last = state.seeded = false;
        state.status = SampleStatus::not_attempted;
      }
      state.mode_known = true;
      state.confirmed_mode = mode;
    }

    static void Commit(SignalState& state, const Value& value, core::Time now) {
      state.last = value;
      state.has_last = true;
      state.captured_at = now;
      state.status = SampleStatus::ok;
    }

    // Deferred pins: a write or mode change is confirmed once the provider
    // has applied it.
    void Confirm(std::size_t index, core::Time now) {
      auto& state = state_[index];
      if (const auto* out = std::get_if<analog::Out>(&channels_[index])) {
        if (state.pending && !out->pending()) {
          state.pending = false;
          Commit(state, state.commanded, now);
        }
        return;
      }
      const auto* pin = std::get_if<gpio::Pin>(&channels_[index]);
      if (!pin || (!state.pending && !state.mode_pending) || pin->pending()) {
        return;
      }
      const auto direction = pin->direction();
      if (state.mode_pending) {
        const Mode wanted = state.commanded_mode;
        const auto expected = wanted == Mode::out ? gpio::Direction::output
                                                  : gpio::Direction::input;
        if (direction != expected) {
          return;
        }
        state.mode_pending = false;
        ModeConfirmed(state, wanted);
        if (wanted == Mode::out) {
          state.driven = true;
          Commit(state, state.commanded, now);
        }
        return;
      }
      if (direction == gpio::Direction::output) {
        state.pending = false;
        Commit(state, state.commanded, now);
      }
    }

    void Poll(std::size_t index, core::Time now) {
      const auto& info = info_[index];
      auto& state = state_[index];
      if (info.period_us == 0) {
        return;
      }
      const bool reading_input =
          info.direction == Direction::in ||
          (info.direction == Direction::inout && state.mode_known &&
           state.confirmed_mode == Mode::in && !state.mode_pending);
      const bool readback = !reading_input &&
                            (info.views & views::readback) != 0 &&
                            info.direction != Direction::in;
      if (!reading_input && !readback) {
        return;
      }
      if (!state.in_flight && now < state.due) {
        return;
      }
      std::visit(
          [&](const auto& channel) {
            Acquire(index, channel, now, reading_input);
          },
          channels_[index]);
    }

    void Schedule(SignalState& state, std::uint32_t period, core::Time now) {
      state.due = state.due + period > now ? state.due + period : now + period;
    }

    void Acquire(std::size_t index, const gpio::Line& line, core::Time now,
                 bool input) {
      auto& state = state_[index];
      Schedule(state, info_[index].period_us, now);
      Deliver(index, FromLevel(index, line.get()), now, input);
    }

    void Acquire(std::size_t index, const gpio::Pin& pin, core::Time now,
                 bool input) {
      auto& state = state_[index];
      Schedule(state, info_[index].period_us, now);
      const auto sample = pin.read();
      if (!sample.last) {
        Fail(index, input,
             sample.status == hal::Status::ok ? SampleStatus::not_attempted
                                              : SampleStatus::device_error);
        return;
      }
      const core::Time captured =
          now > sample.last->age ? now - sample.last->age : 0;
      if (sample.status != hal::Status::ok) {
        Fail(index, input, SampleStatus::device_error);
        return;
      }
      Deliver(index, FromLevel(index, sample.last->level), captured, input);
    }

    void Acquire(std::size_t index, const analog::In& channel, core::Time now,
                 bool) {
      const auto& info = info_[index];
      auto& state = state_[index];
      if (!state.in_flight) {
        const auto status = channel.request();
        if (status == hal::Status::busy) {
          return;  // the converter serves someone else; retry next tick
        }
        if (status != hal::Status::ok) {
          Schedule(state, info.period_us, now);
          Fail(index, true, SampleStatus::device_error);
          return;
        }
        state.in_flight = true;
        return;
      }
      const auto result = channel.result();
      if (!result) {
        return;
      }
      state.in_flight = false;
      if (result->status == hal::Status::busy) {
        return;  // the bus was leased (e.g. io scan); retry next tick
      }
      Schedule(state, info.period_us, now);
      if (result->status != hal::Status::ok) {
        Fail(index, true, SampleStatus::device_error);
        return;
      }
      state.raw = result->code;
      state.raw_at = result->captured_at;
      state.has_raw = true;
      if (info.kind == Kind::sint) {
        Deliver(index, Value{result->code}, result->captured_at, true);
        return;
      }
      if (info.kind == Kind::uint) {
        Deliver(index, Value{static_cast<std::uint32_t>(result->code)},
                result->captured_at, true);
        return;
      }
      float x = static_cast<float>(result->code);
      if (info.volts_per_code != 0.0f) {
        x *= info.volts_per_code;
      }
      if (info.convert) {
        x = info.convert(x);
      }
      if (!std::isfinite(x) ||
          (info.has_range && (x < info.range_low || x > info.range_high))) {
        Fail(index, true, SampleStatus::out_of_range);
        return;
      }
      if (info.filtered) {
        float delta = info.alpha * (x - state.filter);
        if (state.seeded && info.max_step > 0.0f) {
          delta = std::fmax(-info.max_step, std::fmin(info.max_step, delta));
        }
        state.filter = state.seeded ? state.filter + delta : x;
        state.seeded = true;
        x = state.filter;
      }
      Deliver(index, Value{QuantityValue{x}}, result->captured_at, true);
    }

    // Readback of an analog output: the code the device reports, through
    // the inverse pipeline for quantities.
    void Acquire(std::size_t index, const analog::Out& out, core::Time now,
                 bool) {
      const auto& info = info_[index];
      Schedule(state_[index], info.period_us, now);
      const auto sample = out.readback();
      if (!sample) {
        return;
      }
      if (sample->status != hal::Status::ok) {
        Fail(index, false, SampleStatus::device_error);
        return;
      }
      if (info.kind == Kind::uint) {
        Deliver(index, Value{static_cast<std::uint32_t>(sample->code)},
                sample->captured_at, false);
        return;
      }
      float x = static_cast<float>(sample->code) * info.volts_per_code;
      if (info.inverse) {
        x = info.inverse(x);
      }
      Deliver(index, Value{QuantityValue{x}}, sample->captured_at, false);
    }

    void Deliver(std::size_t index, const Value& value, core::Time captured,
                 bool input) {
      auto& state = state_[index];
      if (!input) {
        state.readback = value;
        state.readback_at = captured;
        state.has_readback = true;
        state.readback_status = SampleStatus::ok;
        return;
      }
      if (state.samples++ == 0) {
        state.first_sample = captured;
      }
      Commit(state, value, captured);
    }

    void Fail(std::size_t index, bool input, SampleStatus status) {
      auto& state = state_[index];
      if (!input) {
        state.readback_status = status;
        return;
      }
      ++state.failures;
      state.status = status;
    }

    std::span<const SignalInfo> info_;
    std::span<Channel> channels_;
    std::span<SignalState> state_;
    Platform& platform_;
  };


}  // namespace tasuki::io
