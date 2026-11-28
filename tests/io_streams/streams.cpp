// io::stream::Ring and console::Console over several ports.
#include <algorithm>

#include "console/console.hpp"
#include "core/command/command.hpp"
#include "fake_stream.hpp"
#include "support.hpp"

namespace core = daveos::core;
namespace io = daveos::io;
namespace test = testing;
using testing_streams::FakeStream;

TEST_CASE("the ring passes bytes in order, wraps and counts overflow") {
  io::stream::Ring<8> ring;
  CHECK(ring.peek().empty());
  for (char c : std::string_view{"abcdef"}) {
    REQUIRE(ring.push(c));
  }
  CHECK(std::string_view(ring.peek().data(), ring.peek().size()) == "abcdef");
  ring.consume(4);
  for (char c : std::string_view{"ghij"}) {
    REQUIRE(ring.push(c));
  }
  // Contiguous runs: "efgh" to the end of storage, then "ij".
  CHECK(std::string_view(ring.peek().data(), ring.peek().size()) == "efgh");
  ring.consume(4);
  CHECK(std::string_view(ring.peek().data(), ring.peek().size()) == "ij");
  for (int i = 0; i < 6; ++i) {
    REQUIRE(ring.push('x'));
  }
  CHECK_FALSE(ring.push('y'));  // full: dropped, never blocking
  CHECK(ring.dropped() == 1);
  ring.consume(1);  // "i" gone: "j" and six x, contiguous from slot 1
  CHECK(ring.peek().size() == 7);
  ring.consume(100);  // more than buffered: clamps to what is there
  CHECK(ring.peek().empty());
  REQUIRE(ring.push('z'));
  ring.clear();
  CHECK(ring.peek().empty());
}

namespace {
  core::LogRecord Record(std::string_view message) {
    return {0, core::Level::info, "test", "task", message};
  }
}  // namespace

TEST_CASE("one console takes lines from every port and logs to all of them") {
  test::Fake platform;
  FakeStream uart, tcp;
  tcp.echo = false;
  daveos::console::Console<test::Event, test::Fake, 2> console{
      platform, {uart.port(), tcp.port()}};
  daveos::console::Line line;
  CHECK_FALSE(console.poll_line(line));
  uart.type("he");
  CHECK_FALSE(console.poll_line(line));
  CHECK(uart.output == "he");  // a terminal: echoed as typed
  tcp.type("stats\r\n");
  REQUIRE(console.poll_line(line));
  CHECK(line.view() == "stats");
  CHECK(tcp.output.empty());  // the TCP client echoes locally
  uart.type("lp\r");
  REQUIRE(console.poll_line(line));
  CHECK(line.view() == "help");
  // A log line goes to every connected port, around the typed line.
  uart.output.clear();
  uart.type("ve");
  CHECK_FALSE(console.poll_line(line));
  console.output(Record("hello"));
  CHECK(tcp.output.find("hello\r\n") != std::string::npos);
  // UART: the partial "ve" is erased, the log written, then "ve" redrawn.
  const auto erased = uart.output.find("\r\x1b[2K");
  const auto logged = uart.output.find("hello\r\n");
  REQUIRE(erased != std::string::npos);
  REQUIRE(logged != std::string::npos);
  CHECK(erased < logged);
  CHECK(uart.output.ends_with("ve"));
}

TEST_CASE(
    "a new session drops the partial line; a disconnected port is skipped") {
  test::Fake platform;
  FakeStream usb, tcp;
  daveos::console::Console<test::Event, test::Fake, 2> console{
      platform, {usb.port(), tcp.port()}};
  daveos::console::Line line;
  tcp.type("rese");
  CHECK_FALSE(console.poll_line(line));
  tcp.reconnect();
  tcp.type("t\n");
  REQUIRE(console.poll_line(line));
  CHECK(line.view() == "t");  // not "reset"
  usb.session = 0;            // unplugged
  usb.output.clear();
  console.output(Record("x"));
  CHECK(usb.output.empty());
  CHECK(usb.counters.tx_dropped == 0);  // not even attempted
}

TEST_CASE("warnings show where they were logged, unless turned off") {
  test::Fake platform;
  FakeStream tcp;
  tcp.echo = false;
  daveos::console::Console<test::Event, test::Fake, 1> console{platform,
                                                               {tcp.port()}};
  core::LogRecord record{0, core::Level::warning, "test", "task", "careful"};
  record.location = {"careful.cpp", 12};
  console.output(record);
  CHECK(tcp.output.ends_with("careful (careful.cpp:12)\r\n"));
  tcp.output.clear();
  console.locations(false);
  console.output(record);
  CHECK(tcp.output.ends_with(": careful\r\n"));
  tcp.output.clear();
  console.output(Record("plain"));  // no location: nothing added
  CHECK(tcp.output.ends_with(": plain\r\n"));
}

TEST_CASE("a log line that does not fit is dropped whole") {
  test::Fake platform;
  FakeStream uart;
  uart.capacity = 10;
  daveos::console::Console<test::Event, test::Fake, 1> console{platform,
                                                               {uart.port()}};
  console.output(Record("a message longer than ten bytes"));
  CHECK(uart.output.empty());  // never a fragment
  CHECK(uart.counters.tx_dropped == 1);
}

TEST_CASE("ports are polled round robin, one line per tick") {
  test::Fake platform;
  FakeStream a, b;
  daveos::console::Console<test::Event, test::Fake, 2> console{
      platform, {a.port(), b.port()}};
  daveos::console::Line line;
  a.type("a1\na2\n");
  b.type("b1\n");
  std::vector<std::string> lines;
  while (console.poll_line(line)) {
    lines.emplace_back(line.view());
  }
  CHECK(lines == std::vector<std::string>{"a1", "b1", "a2"});
}

TEST_CASE("a console with no ports is valid") {
  test::Fake platform;
  daveos::console::Console<test::Event, test::Fake, 0> console{platform, {}};
  daveos::console::Line line;
  CHECK_FALSE(console.poll_line(line));
  console.output(Record("nobody listens"));
}

#include "io/stream_bridge.hpp"

TEST_CASE("a bridge copies both ways and waits while a side is full or gone") {
  FakeStream tcp, usb;
  tcp.echo = false;
  daveos::io::StreamBridge bridge{tcp.port(), usb.port()};
  tcp.type("hello");
  usb.type("world");
  bridge.tick(0);
  CHECK(usb.output == "hello");
  CHECK(tcp.output == "world");
  CHECK(bridge.a_to_b() == 5);
  CHECK(bridge.b_to_a() == 5);
  // The destination is full: the bytes wait in the source, not lost.
  usb.capacity = usb.output.size() + 3;
  tcp.type("abcdef");
  bridge.tick(0);
  CHECK(usb.output == "helloabc");
  usb.capacity = 4096;
  bridge.tick(0);
  CHECK(usb.output == "helloabcdef");
  // Disconnected: nothing is written until it is back.
  tcp.session = 0;
  usb.type("later");
  bridge.tick(0);
  CHECK(tcp.output == "world");
  tcp.session = 7;
  bridge.tick(0);
  CHECK(tcp.output == "worldlater");
}

TEST_CASE("a receive error on a port discards the line being typed") {
  test::Fake platform;
  FakeStream uart;
  daveos::console::Console<test::Event, test::Fake, 1> console{platform,
                                                               {uart.port()}};
  daveos::console::Line line;
  uart.type("board led ");
  CHECK_FALSE(console.poll_line(line));
  ++uart.counters.line_errors;  // a framing error in the next bytes
  uart.type("1 on\nhelp\n");
  REQUIRE(console.poll_line(line));
  CHECK(line.view() == "help");  // "board led 1 on" never ran
  CHECK(console.take_dropped() == 1);
}
