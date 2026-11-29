// console::Input (line collection from a byte stream) and LineDisplay.
#include <string>
#include <string_view>
#include <vector>

#include "catch_amalgamated.hpp"
#include "console/input.hpp"

namespace {
  // Every complete line in `bytes`, consumed as a console would.
  std::vector<std::string> Feed(tasuki::console::Input& input,
                                std::string_view bytes) {
    std::vector<std::string> lines;
    tasuki::console::Line line;
    while (!bytes.empty()) {
      const auto consumed = input.consume(bytes, line);
      bytes.remove_prefix(consumed.bytes);
      if (consumed.complete) {
        lines.emplace_back(line.view());
      }
    }
    return lines;
  }

  using Lines = std::vector<std::string>;
}  // namespace

TEST_CASE("lines accept CR, LF and CRLF without duplicate commands") {
  tasuki::console::Input input;
  CHECK(Feed(input, "one\rtwo\nthree\r\nfour") == Lines{"one", "two", "three"});
  CHECK(Feed(input, "\n") == Lines{"four"});
  // A CRLF split between chunks is one terminator.
  CHECK(Feed(input, "five\r") == Lines{"five"});
  CHECK(Feed(input, "\nsix\n") == Lines{"six"});
}

TEST_CASE("overlength input remains one rejected line") {
  tasuki::console::Input input;
  tasuki::console::Line line;
  const std::string longer(400, 'x');
  CHECK_FALSE(input.consume(longer, line).complete);
  const auto consumed = input.consume(std::string_view{"\nhelp\n"}, line);
  REQUIRE(consumed.complete);
  CHECK(line.size == 257);  // the dispatcher reports it as too long
  CHECK(Feed(input, "help\n") == Lines{"help"});
}

TEST_CASE("a receive error discards the damaged line through its terminator") {
  tasuki::console::Input input;
  CHECK(Feed(input, "board led ").empty());
  input.error();
  input.error();
  CHECK(Feed(input, "1 on\r\nhelp\n") == Lines{"help"});
  CHECK(input.take_dropped() == 1);
  CHECK(input.take_dropped() == 0);
}

TEST_CASE("the preview tracks editing and clears after Return or an error") {
  tasuki::console::Input input;
  CHECK(Feed(input, "helx\bp\x7fp").empty());
  CHECK(input.preview().view() == "help");
  CHECK(Feed(input, "\r\n") == Lines{"help"});
  CHECK(input.preview().view().empty());
  CHECK(Feed(input, "bad").empty());
  input.error();
  CHECK(input.preview().view().empty());
}

TEST_CASE("a reset discards the partial line and parser state") {
  tasuki::console::Input input;
  CHECK(Feed(input, "partial").empty());
  input.error();
  input.reset();
  CHECK(input.preview().view().empty());
  CHECK(input.take_dropped() == 1);
  CHECK(Feed(input, "fresh\r").size() == 1);
  input.reset();
  CHECK(Feed(input, "\n") == Lines{""});  // a lone LF after a reset is a line
}

TEST_CASE("separate inputs keep interleaved commands independent") {
  tasuki::console::Input uart, usb;
  CHECK(Feed(uart, "board ").empty());
  CHECK(Feed(usb, "help\n") == Lines{"help"});
  CHECK(Feed(uart, "stats\n") == Lines{"board stats"});
}

TEST_CASE(
    "Chunk consumption stops at one line and retains partial CRLF state") {
  tasuki::console::Input input;
  tasuki::console::Line line;
  std::string_view bytes = "one\r\ntwo\nthree\rfour";
  for (auto expected : {"one", "two", "three"}) {
    const auto result = input.consume(bytes, line);
    REQUIRE(result.complete);
    CHECK(line.view() == expected);
    bytes.remove_prefix(result.bytes);
  }
  auto result = input.consume(bytes, line);
  CHECK_FALSE(result.complete);
  CHECK(result.bytes == 4);
  result = input.consume(std::string_view(" more\r"), line);
  REQUIRE(result.complete);
  CHECK(line.view() == "four more");
  result = input.consume(std::string_view("\nfive\n"), line);
  REQUIRE(result.complete);
  CHECK(line.view() == "five");
  CHECK(result.bytes == 6);
}

namespace {
  std::string terminal_output;

  void TerminalWrite(std::string_view text) { terminal_output += text; }
}  // namespace

TEST_CASE("UART echo clears on submit and preserves input around log output") {
  terminal_output.clear();
  tasuki::console::LineDisplay display(
      nullptr, [](void*, std::string_view text) { TerminalWrite(text); });
  tasuki::console::Line line;
  line.bytes[0] = 'h';
  line.size = 1;
  display.show(line);
  CHECK(terminal_output == "h");
  display.show(line);
  CHECK(terminal_output == "h");
  line.bytes[1] = 'i';
  line.size = 2;
  display.show(line);
  CHECK(terminal_output == "hi");
  terminal_output.clear();
  display.before_log();
  TerminalWrite("log\r\n");
  display.after_log();
  CHECK(terminal_output == "\r\x1b[2Klog\r\nhi");
  terminal_output.clear();
  display.clear();
  CHECK(terminal_output == "\r\x1b[2K");
  display.after_log();
  CHECK(terminal_output == "\r\x1b[2K");
}
