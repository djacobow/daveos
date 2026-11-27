#pragma once

#include <cstdint>

namespace daveos::io::units {


  // Exponents over the base dimensions of lib/io/units.yaml, in its order.
  struct Dimension {
    std::int8_t length = 0, mass = 0, time = 0, current = 0, temperature = 0,
                information = 0;

    friend constexpr bool operator==(const Dimension&,
                                     const Dimension&) = default;

    constexpr Dimension operator+(const Dimension& other) const {
      return {static_cast<std::int8_t>(length + other.length),
              static_cast<std::int8_t>(mass + other.mass),
              static_cast<std::int8_t>(time + other.time),
              static_cast<std::int8_t>(current + other.current),
              static_cast<std::int8_t>(temperature + other.temperature),
              static_cast<std::int8_t>(information + other.information)};
    }

    constexpr Dimension operator-() const {
      return {static_cast<std::int8_t>(-length),
              static_cast<std::int8_t>(-mass),
              static_cast<std::int8_t>(-time),
              static_cast<std::int8_t>(-current),
              static_cast<std::int8_t>(-temperature),
              static_cast<std::int8_t>(-information)};
    }

    constexpr Dimension operator-(const Dimension& other) const {
      return *this + -other;
    }
  };

  inline constexpr Dimension kDimensionless{};
  inline constexpr Dimension kLength{.length = 1};
  inline constexpr Dimension kTime{.time = 1};
  inline constexpr Dimension kFrequency{.time = -1};
  inline constexpr Dimension kCurrent{.current = 1};
  inline constexpr Dimension kTemperature{.temperature = 1};
  inline constexpr Dimension kVoltage{
      .length = 2, .mass = 1, .time = -3, .current = -1};
  inline constexpr Dimension kResistance{
      .length = 2, .mass = 1, .time = -3, .current = -2};
  inline constexpr Dimension kPower{.length = 2, .mass = 1, .time = -3};
  inline constexpr Dimension kPressure{.length = -1, .mass = 1, .time = -2};

  // A value in SI units with a compile-time dimension. Zero-cost: one Rep.
  // Arithmetic checks dimensions at compile time: adding volts to amps, or
  // assigning volts to ohms, does not compile. Temperatures are kelvin; the
  // degC display offset is a formatting concern (units.yaml), not a type.
  // Deliberately minimal (design: "Value kinds and views"); not mp-units.
  template <Dimension D, typename Rep = float>
  class Quantity {
   public:
    static constexpr Dimension kDimension = D;
    using rep = Rep;

    constexpr Quantity() = default;

    // Explicit: a bare number has no unit. Use the helpers below.
    explicit constexpr Quantity(Rep si) : value_(si) {}

    // The value in SI units (volts, ohms, kelvin, seconds, ...).
    constexpr Rep si() const { return value_; }

    constexpr Quantity operator+(Quantity other) const {
      return Quantity{value_ + other.value_};
    }

    constexpr Quantity operator-(Quantity other) const {
      return Quantity{value_ - other.value_};
    }

    constexpr Quantity operator-() const { return Quantity{-value_}; }

    constexpr Quantity operator*(Rep scale) const {
      return Quantity{value_ * scale};
    }

    constexpr Quantity operator/(Rep scale) const {
      return Quantity{value_ / scale};
    }

    friend constexpr Quantity operator*(Rep scale, Quantity quantity) {
      return Quantity{scale * quantity.value_};
    }

    template <Dimension E>
    constexpr Quantity<D + E, Rep> operator*(Quantity<E, Rep> other) const {
      return Quantity<D + E, Rep>{value_ * other.si()};
    }

    template <Dimension E>
    constexpr Quantity<D - E, Rep> operator/(Quantity<E, Rep> other) const {
      return Quantity<D - E, Rep>{value_ / other.si()};
    }

    friend constexpr auto operator<=>(const Quantity&,
                                      const Quantity&) = default;

   private:
    Rep value_{};
  };

  // A dimensionless quantity is not silently a Rep: use si().

  using Scalar = Quantity<kDimensionless>;
  using Seconds = Quantity<kTime>;
  using Hertz = Quantity<kFrequency>;
  using Amperes = Quantity<kCurrent>;
  using Kelvin = Quantity<kTemperature>;
  using Volts = Quantity<kVoltage>;
  using Ohms = Quantity<kResistance>;
  using Watts = Quantity<kPower>;
  using Pascals = Quantity<kPressure>;

  constexpr Volts volts(float value) { return Volts{value}; }

  constexpr Volts millivolts(float value) { return Volts{value / 1000.0f}; }

  constexpr Amperes amperes(float value) { return Amperes{value}; }

  constexpr Amperes milliamperes(float value) {
    return Amperes{value / 1000.0f};
  }

  constexpr Ohms ohms(float value) { return Ohms{value}; }

  constexpr Seconds seconds(float value) { return Seconds{value}; }

  constexpr Kelvin kelvin(float value) { return Kelvin{value}; }

  inline constexpr float kCelsiusOffset = 273.15f;

  constexpr Kelvin celsius(float value) {
    return Kelvin{value + kCelsiusOffset};
  }

  constexpr float to_celsius(Kelvin value) {
    return value.si() - kCelsiusOffset;
  }


}  // namespace daveos::io::units
