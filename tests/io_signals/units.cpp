// io::units quantities and the io::convert pipeline library.
#include <cmath>

#include "signatures.hpp"  // compile-time check of lib/io/conversions.yaml
#include "support.hpp"

namespace io = tasuki::io;
namespace units = io::units;
namespace convert = io::convert;

namespace {
  bool Near(float a, float b, float tolerance = 1e-4f) {
    return std::fabs(a - b) <= tolerance * std::max(1.0f, std::fabs(b));
  }
}  // namespace

TEST_CASE("quantities combine dimensions at compile time") {
  constexpr units::Ohms r = units::volts(3.3f) / units::milliamperes(1.0f);
  STATIC_REQUIRE(r.kDimension == units::kResistance);
  CHECK(Near(r.si(), 3300.0f));
  constexpr units::Watts p = units::volts(2.0f) * units::amperes(0.5f);
  CHECK(Near(p.si(), 1.0f));
  CHECK(units::millivolts(500.0f) < units::volts(1.0f));
  CHECK(Near((units::volts(1.0f) - units::millivolts(250.0f)).si(), 0.75f));
  CHECK(Near((2.0f * units::volts(1.5f)).si(), 3.0f));
  CHECK(Near(units::to_celsius(units::celsius(25.0f)), 25.0f));
  CHECK(Near(units::celsius(0.0f).si(), 273.15f));
}

TEST_CASE("linear and scale stages invert") {
  constexpr convert::Linear<units::kDimensionless, units::kVoltage> linear{
      .gain = 0.013288f, .offset = 0.4f};
  CHECK(Near(convert::Run<linear>(50.0f), 1.0644f));
  CHECK(Near(convert::Inverse<linear>(1.0644f), 50.0f));
  constexpr convert::Scale<units::kVoltage, units::kVoltage> gain{.factor =
                                                                      11.0f};
  CHECK(Near(convert::Run<gain>(0.3f), 3.3f));
  CHECK(Near(convert::Inverse<gain>(3.3f), 0.3f));
}

TEST_CASE("divider solves for either resistor") {
  // 10 kohm on top, unknown bottom, 3.3 V: the midpoint gives 10 kohm.
  constexpr convert::Divider bottom{
      .r_top = 10000.0f, .r_bottom = 0.0f, .v_ref = 3.3f};
  CHECK(Near(convert::Run<bottom>(1.65f), 10000.0f));
  CHECK(Near(convert::Run<bottom>(1.1f), 5000.0f));
  CHECK(Near(convert::Inverse<bottom>(5000.0f), 1.1f));
  constexpr convert::Divider top{.r_top = 0.0f,
                                 .r_bottom = 10000.0f,
                                 .v_ref = 3.3f,
                                 .unknown_r_top = true};
  CHECK(Near(convert::Run<top>(1.1f), 20000.0f));
  CHECK(Near(convert::Inverse<top>(20000.0f), 1.1f));
}

TEST_CASE("an NTC pipeline converts volts to kelvin and back") {
  constexpr convert::Divider divider{
      .r_top = 10000.0f, .r_bottom = 0.0f, .v_ref = 3.3f};
  constexpr convert::NtcBeta ntc{
      .r0 = 10000.0f, .t0 = 298.15f, .beta = 3950.0f};
  using Pipeline = convert::Pipeline<divider, ntc>;
  STATIC_REQUIRE(Pipeline::kInvertible);
  // At the midpoint the NTC equals r0, so the temperature is t0.
  CHECK(Near(convert::Run<divider, ntc>(1.65f), 298.15f));
  // A warmer NTC has less resistance, so a lower midpoint voltage.
  const float warm = convert::Run<divider, ntc>(1.2f);
  CHECK(warm > 298.15f);
  CHECK(Near(convert::Inverse<divider, ntc>(warm), 1.2f));
}

TEST_CASE("ewma seeds, smooths and limits its step") {
  constexpr convert::Ewma ewma{.alpha = 0.25f};
  float state = ewma.step(0.0f, 8.0f, false);
  CHECK(state == 8.0f);
  state = ewma.step(state, 0.0f, true);
  CHECK(Near(state, 6.0f));
  constexpr convert::Ewma limited{.alpha = 1.0f, .max_step = 0.5f};
  CHECK(Near(limited.step(1.0f, 10.0f, true), 1.5f));
  CHECK(Near(limited.step(1.0f, -10.0f, true), 0.5f));
}
