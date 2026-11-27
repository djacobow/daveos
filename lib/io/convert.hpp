#pragma once

#include <cmath>
#include <type_traits>

#include "io/units.hpp"

// Conversion and filter function objects for signal pipelines
// (docs/spec/io.md, "Signals"). Signatures and inverses are declared in
// lib/io/conversions.yaml; tests/io_signals checks each declaration against
// these types. Every stage is a structural aggregate of SI floats, so the
// generator can pass it as a template argument: a pipeline is
// Run<Stage{...}, Stage{...}> with static dispatch and no conversion enum.
namespace daveos::io::convert {

  using units::Dimension;
  using units::Quantity;

  // y = gain * x + offset. gain has dimension Out/In, offset Out.
  template <Dimension In, Dimension Out>
  struct Linear {
    static constexpr Dimension kIn = In, kOut = Out;
    float gain = 1.0f, offset = 0.0f;

    constexpr Quantity<Out> operator()(Quantity<In> x) const {
      return Quantity<Out>{gain * x.si() + offset};
    }

    constexpr Quantity<In> inverse(Quantity<Out> y) const {
      return Quantity<In>{(y.si() - offset) / gain};
    }
  };

  // y = factor * x.
  template <Dimension In, Dimension Out>
  struct Scale {
    static constexpr Dimension kIn = In, kOut = Out;
    float factor = 1.0f;

    constexpr Quantity<Out> operator()(Quantity<In> x) const {
      return Quantity<Out>{factor * x.si()};
    }

    constexpr Quantity<In> inverse(Quantity<Out> y) const {
      return Quantity<In>{y.si() / factor};
    }
  };

  // A resistive divider from v_ref to ground, measured at its midpoint:
  // v = v_ref * r_bottom / (r_top + r_bottom). Exactly one resistor is the
  // unknown being measured (`unknown_r_top` selects which); the other is fixed.
  struct Divider {
    static constexpr Dimension kIn = units::kVoltage, kOut = units::kResistance;
    float r_top = 0.0f, r_bottom = 0.0f, v_ref = 0.0f;
    bool unknown_r_top = false;

    constexpr units::Ohms operator()(units::Volts v) const {
      const float x = v.si();
      return units::Ohms{unknown_r_top ? r_bottom * (v_ref - x) / x
                                       : r_top * x / (v_ref - x)};
    }

    constexpr units::Volts inverse(units::Ohms r) const {
      const float top = unknown_r_top ? r.si() : r_top;
      const float bottom = unknown_r_top ? r_bottom : r.si();
      return units::Volts{v_ref * bottom / (top + bottom)};
    }
  };

  // NTC thermistor, beta model: 1/T = 1/t0 + ln(R/r0)/beta (kelvin).
  struct NtcBeta {
    static constexpr Dimension kIn = units::kResistance,
                               kOut = units::kTemperature;
    float r0 = 0.0f, t0 = 0.0f, beta = 0.0f;

    units::Kelvin operator()(units::Ohms r) const {
      return units::Kelvin{1.0f / (1.0f / t0 + std::log(r.si() / r0) / beta)};
    }

    units::Ohms inverse(units::Kelvin t) const {
      return units::Ohms{r0 * std::exp(beta * (1.0f / t.si() - 1.0f / t0))};
    }
  };

  // Exponentially weighted moving average, a filter (stateful): the signal
  // keeps `state`; the first sample seeds it. A nonzero max_step limits how
  // far one sample can move the output (SI units of the signal).
  struct Ewma {
    float alpha = 1.0f, max_step = 0.0f;

    constexpr float step(float state, float x, bool seeded) const {
      if (!seeded) {
        return x;
      }
      float delta = alpha * (x - state);
      if (max_step > 0.0f) {
        delta = delta > max_step ? max_step : delta;
        delta = delta < -max_step ? -max_step : delta;
      }
      return state + delta;
    }
  };

  template <typename Stage>
  concept Invertible = requires(const Stage& stage, Quantity<Stage::kOut> y) {
                         {
                           stage.inverse(y)
                           } -> std::same_as<Quantity<Stage::kIn>>;
                       };

  namespace detail {
    template <auto S>
    using StageOf = std::remove_cvref_t<decltype(S)>;

    template <auto... Stages>
    constexpr bool Chained();

    template <auto A, auto B, auto... Rest>
    constexpr bool Pair() {
      return StageOf<A>::kOut == StageOf<B>::kIn && Chained<B, Rest...>();
    }

    template <auto... Stages>
    constexpr bool Chained() {
      if constexpr (sizeof...(Stages) < 2) {
        return true;
      } else {
        return Pair<Stages...>();
      }
    }

    template <auto First, auto... Rest>
    float Forward(float x) {
      const float y = First(Quantity<StageOf<First>::kIn>{x}).si();
      if constexpr (sizeof...(Rest) == 0) {
        return y;
      } else {
        return Forward<Rest...>(y);
      }
    }

    // Stages A, B: x = A.inverse(B.inverse(y)).
    template <auto First, auto... Rest>
    float Backward(float y) {
      float inner = y;
      if constexpr (sizeof...(Rest) > 0) {
        inner = Backward<Rest...>(y);
      }
      return First.inverse(Quantity<StageOf<First>::kOut>{inner}).si();
    }
  }  // namespace detail

  // A pipeline's input dimension, output dimension and whether it inverts.
  template <auto... Stages>
  struct Pipeline {
    static_assert(sizeof...(Stages) > 0, "an empty pipeline is no conversion");
    static_assert(detail::Chained<Stages...>(),
                  "each stage's input dimension must be the previous output");
    static constexpr bool kInvertible =
        (Invertible<detail::StageOf<Stages>> && ...);
  };

  // SI in, SI out: the function pointer a signal descriptor holds.
  template <auto... Stages>
  float Run(float x) {
    (void)Pipeline<Stages...>{};
    return detail::Forward<Stages...>(x);
  }

  // The inverse pipeline, for readback of quantity outputs.
  template <auto... Stages>
    requires(Pipeline<Stages...>::kInvertible)
  float Inverse(float y) {
    return detail::Backward<Stages...>(y);
  }


}  // namespace daveos::io::convert
