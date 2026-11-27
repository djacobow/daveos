// stm32::UsbStream with the USB middleware stubbed: callback routing to one
// live provider, sessions, and input through the stream.
#include "catch_amalgamated.hpp"
#include "platform/stm32/console/usb/usb.hpp"
#include "platform/stm32/console/usb/usb_device.h"

namespace {
  bool init_ok = true, ready = false;
  std::size_t starts = 0, stops = 0;

  void Feed(const char* text) {
    auto bytes = std::string_view(text);
    UsbReceive(reinterpret_cast<const std::uint8_t*>(bytes.data()),
               bytes.size());
  }

  std::string Read(daveos::io::stream::Port port) {
    std::string text;
    for (auto bytes = port.peek(); !bytes.empty(); bytes = port.peek()) {
      text.append(bytes.data(), bytes.size());
      port.consume(bytes.size());
    }
    return text;
  }
}  // namespace

extern "C" bool UsbDeviceInit() {
  ++starts;
  ready = init_ok;
  return init_ok;
}

extern "C" void UsbDeviceStop() {
  ++stops;
  ready = false;
}

extern "C" bool UsbDeviceReady() { return ready; }

extern "C" bool UsbDeviceTransmit(const std::uint8_t*, std::uint32_t) {
  return ready;
}

TEST_CASE("USB callback routing borrows one live application-owned provider") {
  board::Platform platform;
  starts = stops = 0;
  init_ok = true;
  daveos::platform::stm32::UsbStream first(platform), second(platform);
  const auto port = first.stream();
  CHECK(port.session() == 0);  // not started
  REQUIRE(first.init() == daveos::hal::Status::ok);
  REQUIRE(first.init() != daveos::hal::Status::ok);
  REQUIRE(second.init() != daveos::hal::Status::ok);
  CHECK(starts == 1);
  const auto session = port.session();
  CHECK(session != 0);
  Feed("first\n");
  CHECK(Read(port) == "first\n");
  CHECK(Read(second.stream()).empty());
  CHECK(port.write("out"));
  // A host reset is a new session: input from the old one is gone.
  Feed("stale");
  UsbSessionReset();
  CHECK(port.session() != session);
  Feed("fresh\n");
  CHECK(Read(port) == "fresh\n");
  // Unplugged: no session, nothing written.
  ready = false;
  CHECK(port.session() == 0);
  CHECK_FALSE(port.write("lost"));
  ready = true;
  first.deinit();
  Feed("unrouted\n");
  REQUIRE(second.init() == daveos::hal::Status::ok);
  Feed("second\n");
  CHECK(Read(second.stream()) == "second\n");
  first.deinit();  // Stopping a former owner cannot stop the current owner.
  CHECK(stops == 1);
  second.deinit();
  CHECK(stops == 2);
  CHECK(port.counters().rx_bytes == 17);  // including "stale", later discarded
}

TEST_CASE("USB initialization failure releases the callback route") {
  board::Platform platform;
  init_ok = false;
  daveos::platform::stm32::UsbStream failed(platform), next(platform);
  REQUIRE(failed.init() != daveos::hal::Status::ok);
  init_ok = true;
  REQUIRE(failed.init() != daveos::hal::Status::ok);
  REQUIRE(next.init() == daveos::hal::Status::ok);
  failed.deinit();
  Feed("next\n");
  CHECK(Read(next.stream()) == "next\n");
}
