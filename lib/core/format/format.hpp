#pragma once

#include <array>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <type_traits>

namespace tasuki::core {


  // Bounded, allocation-free text formatting without C varargs or the C I/O
  // library (MISRA C++:2023 rules 21.10.1 and 30.0.1), safe in interrupts.
  //
  //   char text[32];
  //   core::format_to(text, "rate {} Hz on {}", rate, name);
  //
  // A placeholder is {spec}; `{{` and `}}` are literal braces. The spec is
  // [-][0][width][.precision][x|X]:
  //   -          left-align in the width (default: right)
  //   0          pad numbers with zeros instead of spaces
  //   width      minimum characters
  //   .precision maximum characters of a string
  //   x, X       hexadecimal (integers only)
  // Arguments: integers (any width, signed or not), bool (true/false), char
  // (the character), strings (const char*, char arrays, std::string_view),
  // enums with an ADL enum_name() (lib/core/enum), and types with a member
  // `void format(FormatSink&) const`. The format string is checked at compile
  // time: placeholder count, spec syntax, and hex only for integers.

  // Characters written (excluding the terminating NUL) and whether output
  // was cut to fit.
  struct FormatResult {
    std::size_t length = 0;
    bool truncated = false;
  };

  // Writes into caller storage, always leaving room for a terminating NUL.
  class FormatSink {
   public:
    explicit FormatSink(std::span<char> out) : out_(out) {}

    void put(char c) {
      if (length_ + 1 < out_.size()) {
        out_[length_++] = c;
      } else {
        truncated_ = true;
      }
    }

    void put(std::string_view text) {
      for (const char c : text) {
        put(c);
      }
    }

    FormatResult finish() {
      if (!out_.empty()) {
        out_[length_] = '\0';
      }
      return {length_, truncated_};
    }

   private:
    std::span<char> out_;
    std::size_t length_ = 0;
    bool truncated_ = false;
  };

  struct FormatSpec {
    bool left = false;
    bool zero = false;
    bool hex = false;
    bool upper = false;
    std::size_t width = 0;
    std::size_t precision = static_cast<std::size_t>(-1);
  };

  namespace format_detail {
    enum class Kind { integer, other };

    template <typename T>
    concept HasEnumName =
        std::is_enum_v<T> && requires(T value) {
                               {
                                 enum_name(value)
                                 } -> std::convertible_to<const char*>;
                             };

    template <typename T>
    concept SelfFormatting = requires(const T& value, FormatSink& sink) {
                               { value.format(sink) } -> std::same_as<void>;
                             };

    template <typename T>
    constexpr bool kString =
        std::is_same_v<T, const char*> || std::is_same_v<T, char*> ||
        std::is_same_v<T, std::string_view> ||
        (std::is_array_v<T> &&
         std::is_same_v<std::remove_cv_t<std::remove_extent_t<T>>, char>);

    template <typename T>
    constexpr bool kInteger =
        std::is_integral_v<T> && !std::is_same_v<T, bool> &&
        !std::is_same_v<T, char>;

    template <typename T>
    constexpr bool kSupported =
        kInteger<T> || std::is_same_v<T, bool> || std::is_same_v<T, char> ||
        kString<T> || HasEnumName<T> || SelfFormatting<T>;

    // Called only from the compile-time check; being non-constexpr, a call
    // makes the format string's error a compile error naming the problem.
    void format_error_wrong_argument_count();
    void format_error_unmatched_brace();
    void format_error_bad_spec();
    void format_error_hex_needs_an_integer();

    // A sub-view without std::string_view::substr, whose range check can
    // throw and so links exception support into firmware
    // (docs/guides/memory.md). The caller guarantees pos <= text.size().
    constexpr std::string_view Slice(std::string_view text, std::size_t pos,
                                     std::size_t count) {
      const auto available = text.size() - pos;
      return {text.data() + pos, count < available ? count : available};
    }

    // Parses a spec (between the braces); returns false if malformed.
    constexpr bool ParseSpec(std::string_view text, FormatSpec& spec) {
      std::size_t i = 0;
      if (i < text.size() && text[i] == '-') {
        spec.left = true;
        ++i;
      }
      if (i < text.size() && text[i] == '0') {
        spec.zero = true;
        ++i;
      }
      while (i < text.size() && text[i] >= '0' && text[i] <= '9') {
        spec.width = spec.width * 10 + static_cast<std::size_t>(text[i] - '0');
        ++i;
      }
      if (i < text.size() && text[i] == '.') {
        ++i;
        if (i == text.size() || text[i] < '0' || text[i] > '9') {
          return false;
        }
        spec.precision = 0;
        while (i < text.size() && text[i] >= '0' && text[i] <= '9') {
          spec.precision =
              spec.precision * 10 + static_cast<std::size_t>(text[i] - '0');
          ++i;
        }
      }
      if (i < text.size() && (text[i] == 'x' || text[i] == 'X')) {
        spec.hex = true;
        spec.upper = text[i] == 'X';
        ++i;
      }
      return i == text.size();
    }

    template <typename... Args>
    consteval void Check(std::string_view text) {
      constexpr std::array<Kind, sizeof...(Args) + 1> kinds{
          (kInteger<std::remove_cvref_t<Args>> ? Kind::integer
                                               : Kind::other)...,
          Kind::other};
      std::size_t index = 0;
      for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '}') {
          if (i + 1 < text.size() && text[i + 1] == '}') {
            ++i;
            continue;
          }
          format_error_unmatched_brace();
        }
        if (text[i] != '{') {
          continue;
        }
        if (i + 1 < text.size() && text[i + 1] == '{') {
          ++i;
          continue;
        }
        const auto close = text.find('}', i);
        if (close == std::string_view::npos) {
          format_error_unmatched_brace();
        }
        FormatSpec spec;
        if (!ParseSpec(Slice(text, i + 1, close - i - 1), spec)) {
          format_error_bad_spec();
        }
        if (index >= sizeof...(Args)) {
          format_error_wrong_argument_count();
        }
        if (spec.hex && kinds[index] != Kind::integer) {
          format_error_hex_needs_an_integer();
        }
        ++index;
        i = close;
      }
      if (index != sizeof...(Args)) {
        format_error_wrong_argument_count();
      }
    }

    inline void Pad(FormatSink& sink, std::size_t count, char fill) {
      for (std::size_t i = 0; i < count; ++i) {
        sink.put(fill);
      }
    }

    inline void PutAligned(FormatSink& sink, const FormatSpec& spec,
                           std::string_view text, char fill = ' ') {
      const auto padding =
          spec.width > text.size() ? spec.width - text.size() : std::size_t{0};
      if (!spec.left) {
        Pad(sink, padding, fill);
      }
      sink.put(text);
      if (spec.left) {
        Pad(sink, padding, ' ');
      }
    }

    inline void PutUnsigned(FormatSink& sink, const FormatSpec& spec,
                            std::uint64_t value, bool negative) {
      std::array<char, 21> digits{};  // 20 decimal digits, plus a sign
      std::size_t start = digits.size();
      const std::uint64_t base = spec.hex ? 16 : 10;
      const char* alphabet =
          spec.upper ? "0123456789ABCDEF" : "0123456789abcdef";
      do {
        digits[--start] = alphabet[value % base];
        value /= base;
      } while (value != 0);
      const std::string_view number(digits.data() + start,
                                    digits.size() - start);
      const std::size_t length = number.size() + (negative ? 1 : 0);
      const auto padding =
          spec.width > length ? spec.width - length : std::size_t{0};
      if (spec.zero && !spec.left) {
        if (negative) {
          sink.put('-');
        }
        Pad(sink, padding, '0');
        sink.put(number);
        return;
      }
      if (!spec.left) {
        Pad(sink, padding, ' ');
      }
      if (negative) {
        sink.put('-');
      }
      sink.put(number);
      if (spec.left) {
        Pad(sink, padding, ' ');
      }
    }

    inline void PutString(FormatSink& sink, const FormatSpec& spec,
                          std::string_view text) {
      PutAligned(sink, spec, Slice(text, 0, spec.precision));
    }

    template <typename T>
    void Write(FormatSink& sink, const FormatSpec& spec, const void* pointer) {
      const T& value = *static_cast<const T*>(pointer);
      if constexpr (std::is_same_v<T, bool>) {
        PutAligned(sink, spec, value ? "true" : "false");
      } else if constexpr (std::is_same_v<T, char>) {
        PutAligned(sink, spec, std::string_view(&value, 1));
      } else if constexpr (kInteger<T>) {
        if constexpr (std::is_signed_v<T>) {
          const bool negative = value < 0;
          // Negate in unsigned arithmetic, so the minimum value is exact.
          const auto magnitude = static_cast<std::uint64_t>(value);
          PutUnsigned(sink, spec, negative ? ~magnitude + 1 : magnitude,
                      negative);
        } else {
          PutUnsigned(sink, spec, static_cast<std::uint64_t>(value), false);
        }
      } else if constexpr (std::is_array_v<T>) {
        PutString(sink, spec, std::string_view(value));
      } else if constexpr (kString<T>) {
        if constexpr (std::is_pointer_v<T>) {
          PutString(sink, spec, value ? std::string_view(value) : "(null)");
        } else {
          PutString(sink, spec, value);
        }
      } else if constexpr (HasEnumName<T>) {
        PutString(sink, spec, enum_name(value));
      } else {
        value.format(sink);
      }
    }
  }  // namespace format_detail

  // One argument, type-erased: its address and the function that writes it.
  struct FormatArg {
    const void* value;
    void (*write)(FormatSink&, const FormatSpec&, const void*);
  };

  // A checked format string and its arguments, type-erased so they can cross
  // non-template interfaces (the scheduler's log operation). Borrows both;
  // valid for the full expression that made it.
  struct FormatArgs {
    std::string_view text;
    std::span<const FormatArg> args;
  };

  // The format string's type: checked against the argument types at compile
  // time (std::type_identity keeps it from steering template deduction).
  template <typename... Args>
  struct BasicFormat {
    template <typename S>
      requires std::convertible_to<const S&, std::string_view>
    consteval BasicFormat(const S& text)  // NOLINT: implicit, like a literal
        : text(text) {
      format_detail::Check<Args...>(this->text);
    }

    std::string_view text;
  };

  template <typename... Args>
  using Format = BasicFormat<std::type_identity_t<Args>...>;

  // Holds the erased arguments for a FormatArgs view.
  template <std::size_t N>
  struct FormatArgStore {
    std::array<FormatArg, N> args;
    std::string_view text;

    FormatArgs view() const { return {text, args}; }
  };

  template <typename... Args>
  auto make_format_args(Format<Args...> format, const Args&... args) {
    static_assert((format_detail::kSupported<std::remove_cvref_t<Args>> && ...),
                  "unsupported format argument type");
    return FormatArgStore<sizeof...(Args)>{
        {FormatArg{&args, &format_detail::Write<std::remove_cvref_t<Args>>}...},
        format.text};
  }

  // The engine: one non-template function, shared by every call site.
  inline FormatResult format_to(std::span<char> out, const FormatArgs& format) {
    FormatSink sink(out);
    const auto text = format.text;
    std::size_t index = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
      const char c = text[i];
      if ((c == '{' || c == '}') && i + 1 < text.size() && text[i + 1] == c) {
        sink.put(c);
        ++i;
        continue;
      }
      if (c != '{') {
        sink.put(c);
        continue;
      }
      const auto close = text.find('}', i);
      FormatSpec spec;
      (void)format_detail::ParseSpec(
          format_detail::Slice(text, i + 1, close - i - 1), spec);
      if (index < format.args.size()) {
        const auto& arg = format.args[index];
        arg.write(sink, spec, arg.value);
      }
      ++index;
      i = close;
    }
    return sink.finish();
  }

  template <typename... Args>
  FormatResult format_to(std::span<char> out, Format<Args...> format,
                         const Args&... args) {
    return format_to(out, make_format_args<Args...>(format, args...).view());
  }


}  // namespace tasuki::core
