#include "machine_check/flash.hpp"
#include "machine_check/module.hpp"
#include "machine_check/ram.hpp"
#include "support.hpp"

namespace {
  namespace mc = tasuki::machine_check;
  using tasuki::core::Status;

  // Fail one read during the ascending March element, after writing patterns.
  struct Cell {
    std::uint32_t value;
    unsigned reads = 0;
    unsigned fail_read = 0;

    operator std::uint32_t() { return ++reads == fail_read ? ~value : value; }

    void operator=(std::uint32_t v) { value = v; }
  };

  TEST_CASE("March restores every word even after a readback mismatch") {
    const auto barrier = [] {};
    std::array<Cell, mc::kRamWords + 2> cells;
    for (std::size_t i = 0; i < cells.size(); ++i) {
      cells[i].value = 17 * i + 103;
    }
    const auto original = cells;
    CHECK(mc::march(cells.data() + 1, mc::kRamWords, barrier));
    // Reject a backup mismatch before starting the destructive pass.
    cells[3].fail_read = cells[3].reads + 2;
    CHECK_FALSE(mc::march(cells.data() + 1, mc::kRamWords, barrier));
    cells[3].fail_read = cells[3].reads + 3;
    CHECK_FALSE(mc::march(cells.data() + 1, mc::kRamWords, barrier));
    for (std::size_t i = 0; i < cells.size(); ++i) {
      CHECK(cells[i].value == original[i].value);
    }
    CHECK(cells.front().reads == 0);
    CHECK(cells.back().reads == 0);
    CHECK_FALSE(mc::march(cells.data(), 0, barrier));
    CHECK_FALSE(mc::march(cells.data(), cells.size(), barrier));
    CHECK(mc::march(cells.data(), 1, barrier));
  }

  TEST_CASE(
      "March uses the supplied backup capacity and restores a partial chunk") {
    std::array<std::uint32_t, 51> words;
    for (std::size_t i = 0; i < words.size(); ++i) {
      words[i] = 0x98760000 + i;
    }
    const auto original = words;
    std::array<std::uint32_t, 98> scratch;
    const auto barrier = [] {};
    CHECK(mc::march(words.data() + 1, 49, barrier, scratch));
    CHECK(mc::march(words.data() + 1, 3, barrier, scratch));
    CHECK_FALSE(mc::march(words.data() + 1, 50, barrier, scratch));
    CHECK(words == original);
  }

  TEST_CASE("Flash checks select the indexed CRC and the short final block") {
    constexpr std::size_t block = 8, length = 11;
    std::array<std::byte, length + 16> image{};
    for (unsigned i = 0; i < length; ++i) {
      image[i] = std::byte(i);
    }
    // Precomputed independently with Python zlib.crc32.
    tasuki::util::wire::write32(image, length, 0x88aa689f);
    tasuki::util::wire::write32(image, length + 4, 0xc045dafd);
    Status table_status = Status::ok;
    auto read = [&](std::uintptr_t pos, std::span<std::byte> bytes) {
      REQUIRE(pos + bytes.size() <= image.size());
      std::copy_n(image.begin() + pos, bytes.size(), bytes.begin());
      return pos >= length ? table_status : Status::ok;
    };
    auto check = [&](std::size_t offset) {
      return mc::check_flash<block>(0, length, offset, read);
    };
    // Each block may need several ECC-guarded reads, including a short tail.
    std::array<std::byte, 3> scratch;
    CHECK(mc::check_flash<block>(0, length, 0, read, scratch).next == block);
    CHECK(mc::check_flash<block>(0, length, block, read, scratch).status ==
          Status::ok);
    CHECK(mc::check_flash<block>(0, length, 0, read, std::span<std::byte>{})
              .status == Status::invalid_argument);
    CHECK(check(0).next == block);
    CHECK(check(block).status == Status::ok);
    CHECK(check(block).next == 0);
    table_status = Status::busy;
    CHECK(check(block).status == Status::busy);
    table_status = Status::io_error;
    CHECK(check(0).status == Status::io_error);
    table_status = Status::ok;
    image[block] ^= std::byte{0x80};
    CHECK(check(block).status == Status::checksum_error);
    CHECK(check(0).status == Status::ok);
    image[length] ^= std::byte{1};
    CHECK(check(0).status == Status::checksum_error);
    CHECK(check(length).status == Status::invalid_argument);
    // A relocated slot selects its own pair of entries in the shared table.
    auto payload = std::span(image).first(length);
    tasuki::util::wire::write32(
        image, length + 8,
        tasuki::util::crc32::calculate(payload.first(block)));
    tasuki::util::wire::write32(
        image, length + 12,
        tasuki::util::crc32::calculate(payload.subspan(block)));
    CHECK(mc::check_flash<block>(0, length, 0, read, 1).next == block);
    auto last = mc::check_flash<block>(0, length, block, read, 1);
    CHECK(last.status == Status::ok);
    CHECK(last.next == 0);
  }

  struct Backend {
    unsigned cpu = 0;
    Status result = Status::ok;
    bool busy = false;

    Status registers() {
      ++cpu;
      return result;
    }

    mc::Slice ram(std::size_t offset) {
      return {Status::ok, offset ? 0u : 64u};
    }

    mc::Slice flash(std::size_t offset) {
      return busy ? mc::Slice{Status::busy}
                  : mc::Slice{Status::ok, offset ? 0u : 256u};
    }
  };

  TEST_CASE(
      "An independent observer distinguishes starvation, deferral and faults") {
    mc::Scan<Backend> scan;
    Backend hw;
    auto tick = [&] { REQUIRE(scan.tick(hw) == Status::ok); };
    const auto startup = scan.snapshot();
    CHECK(startup.slices == 0);
    CHECK(scan.snapshot().activity_since(startup) == mc::Activity::starved);

    hw.result = Status::busy;
    tick();
    const auto deferred = scan.snapshot();
    CHECK(deferred.activity_since(startup) == mc::Activity::deferred);
    CHECK(deferred.phase == mc::Phase::ram);
    hw.result = Status::ok;
    // Exactly two RAM and flash chunks take both cursors back to zero.
    for (int i = 0; i < 5; ++i) {
      tick();
    }
    const auto completed = scan.snapshot();
    CHECK(completed.ram.offset == startup.ram.offset);
    CHECK(completed.flash.offset == startup.flash.offset);
    CHECK(completed.ram.sweeps == 1);
    CHECK(completed.flash.sweeps == 1);
    CHECK(completed.activity_since(deferred) == mc::Activity::advancing);
    CHECK(scan.snapshot().activity_since(completed) == mc::Activity::starved);
    tick();
    CHECK(scan.snapshot().activity_since(completed) == mc::Activity::advancing);
    tick();
    hw.busy = true;
    const auto before_flash = scan.snapshot();
    tick();
    CHECK(scan.snapshot().activity_since(before_flash) ==
          mc::Activity::deferred);
    hw.result = Status::health_failed;
    tick();
    const auto fault = scan.snapshot();
    CHECK(fault.activity_since(completed) == mc::Activity::failed);
    tick();
    CHECK(scan.snapshot().slices == fault.slices);
    CHECK(scan.snapshot().activity_since(fault) == mc::Activity::failed);
  }

  TEST_CASE("One check per slice, busy retry and sticky first failure") {
    mc::Scan<Backend> scan;
    Backend hw;
    auto tick = [&]() { REQUIRE(scan.tick(hw) == Status::ok); };
    tick();
    REQUIRE(hw.cpu == 1);
    REQUIRE(scan.ram.offset == 0);
    tick();
    REQUIRE(scan.ram.offset == 64);
    tick();
    REQUIRE(scan.flash.offset == 256);
    hw.busy = true;
    tick();
    tick();
    tick();
    REQUIRE(scan.ram.sweeps == 1);
    REQUIRE(scan.flash.offset == 256);
    hw.busy = false;
    tick();
    tick();
    tick();
    REQUIRE(scan.flash.sweeps == 1);
    hw.result = Status::health_failed;
    tick();
    REQUIRE(scan.failed_check == mc::Phase::registers);
    REQUIRE(scan.failure == hw.result);
    tick();
    CHECK(hw.cpu == 4);
    CHECK(scan.state() == mc::Phase::failed);
  }
}  // namespace
