#pragma once

#include <cstdint>

#include "choices.hpp"

// Define at namespace scope using one X-macro list, then undefine the list:
//   #define APP_COLORS(X) X(red) X(green, 7) X(blue)
//   TASUKI_ENUM(Color, std::uint32_t, APP_COLORS)
//   #undef APP_COLORS
// This generates an enum class and an ADL-visible constexpr enum_name(Color).
// enum_choices(Type{}) also returns a constexpr array of EnumChoice<Type>.
// Names are static, null-terminated strings without the enum type prefix.
// Unrecognized values return "unknown". Explicit values may be sparse or
// negative; aliases with duplicate values are rejected by the generated switch.
// No allocation, runtime initialization, or sentinel enumerator is introduced.
#define TASUKI_DETAIL_ENUM_VALUE(name, ...) name __VA_OPT__(= __VA_ARGS__),
#define TASUKI_DETAIL_ENUM_CASE(name, ...) \
  case TasukiEnum::name:                   \
    return #name;
#define TASUKI_DETAIL_ENUM_COUNT(...) +1
#define TASUKI_DETAIL_ENUM_CHOICE(name, ...) \
  ::tasuki::core::EnumChoice<TasukiEnum>{#name, TasukiEnum::name},
#define TASUKI_ENUM(Type, Underlying, Values)                        \
  enum class Type : Underlying { Values(TASUKI_DETAIL_ENUM_VALUE) }; \
  [[nodiscard]] constexpr const char* enum_name(Type value) {        \
    using TasukiEnum = Type;                                         \
    switch (value) {                                                 \
      Values(TASUKI_DETAIL_ENUM_CASE) default : return "unknown";    \
    }                                                                \
  }                                                                  \
  [[nodiscard]] constexpr auto enum_choices(Type) {                  \
    using TasukiEnum = Type;                                         \
    return std::array<::tasuki::core::EnumChoice<Type>,              \
                      0 Values(TASUKI_DETAIL_ENUM_COUNT)>{           \
        Values(TASUKI_DETAIL_ENUM_CHOICE)};                          \
  }
