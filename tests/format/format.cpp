// core::format_to: placeholders, specs, argument types and truncation.
#include "core/format/format.hpp"

#include <cstdint>
#include <limits>
#include <string>

#include "catch_amalgamated.hpp"
#include "core/enum/enum.h"

namespace core = daveos::core;

namespace {
#define COLORS(X) X(red) X(green)
  DAVEOS_ENUM(Color, std::uint8_t, COLORS)
#undef COLORS

  struct Tenths {
    int value;

    void format(core::FormatSink& sink) const {
      sink.put(static_cast<char>('0' + value / 10));
      sink.put('.');
      sink.put(static_cast<char>('0' + value % 10));
    }
  };

  template <typename... Args>
  std::string Format(core::Format<Args...> format, const Args&... args) {
    char text[96];
    const auto result = core::format_to(text, format, args...);
    REQUIRE_FALSE(result.truncated);
    CHECK(text[result.length] == '\0');
    return {text, result.length};
  }
}  // namespace

TEST_CASE("placeholders take arguments in order; braces escape") {
  CHECK(Format("plain") == "plain");
  CHECK(Format("{} and {}", 1, "two") == "1 and two");
  CHECK(Format("{{literal}} {}", 3) == "{literal} 3");
}

TEST_CASE("integers in decimal and hex, with width and padding") {
  CHECK(Format("{}", std::uint64_t{18446744073709551615u}) ==
        "18446744073709551615");
  CHECK(Format("{}", std::numeric_limits<std::int64_t>::min()) ==
        "-9223372036854775808");
  CHECK(Format("{}", -5) == "-5");
  CHECK(Format("{03}", 7u) == "007");
  CHECK(Format("{03}", -7) == "-07");
  CHECK(Format("{5}|{-5}|", 42, 42) == "   42|42   |");
  CHECK(Format("{x} {X} {08x}", 0xbeefu, 0xbeefu, 0x1234u) ==
        "beef BEEF 00001234");
  CHECK(Format("{02x}", std::uint8_t{5}) == "05");
}

TEST_CASE("strings, chars, bools, enums and self-formatting types") {
  const char* name = "board";
  CHECK(Format("{}.{}", name, std::string_view("Button")) == "board.Button");
  CHECK(Format("[{.3}]", "abcdef") == "[abc]");
  CHECK(Format("[{-6}]", "ab") == "[ab    ]");
  CHECK(Format("[{6}]", "ab") == "[    ab]");
  CHECK(Format("{} {} {}", 'A', true, false) == "A true false");
  CHECK(Format("{}", Color::green) == "green");
  CHECK(Format("{}", Tenths{37}) == "3.7");
  const char* none = nullptr;
  CHECK(Format("{}", none) == "(null)");
}

TEST_CASE("output is cut to fit, keeps its NUL, and says so") {
  char text[8];
  auto result = core::format_to(text, "value {}", 12345);
  CHECK(result.truncated);
  CHECK(result.length == 7);
  CHECK(std::string(text) == "value 1");
  char none[1];
  result = core::format_to(none, "x");
  CHECK(result.truncated);
  CHECK(none[0] == '\0');
}
