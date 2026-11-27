#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>

#include "util/crc32.h"

// The DaveOS remote-bus wire format, version 1 (docs/spec/io.md, "Remote
// bus"). tools/daveos_io/remote.py is the Python reference; both are checked
// against tests/io_remote/vectors.txt.
//
// Frame, little-endian:
//   version u8 | kind u8 | flags u8 | session u16 | seq u16 | port u16 |
//   op u8 | len u16 | payload[len] | trailer_len u8 | trailer | crc32 u32
// The CRC (as Python's binascii.crc32) covers every byte before it.
// Version 1 sends flags = 0 and trailer_len = 0 (reserved for
// authentication, decision D3); a receiver answers nonzero values with
// Reply::unsupported, never by ignoring them.
namespace daveos::io::remote {


  inline constexpr std::uint8_t kVersion = 1;
  inline constexpr std::size_t kHeader = 12, kOverhead = kHeader + 1 + 4;
  inline constexpr std::uint16_t kServerPort = 5701;  // default server UDP port

  enum class Kind : std::uint8_t {
    request = 0,
    reply = 1,
    discover = 2,
    announce = 3
  };

  // Requests name a served port (except discover/describe, port 0).
  enum class Op : std::uint8_t {
    describe = 0,        // -> name, served ports and capabilities
    xfer = 1,            // I2C action list on one address
    probe = 2,           // I2C address-only transaction
    reset = 3,           // recover the served bus
    gpio_write = 4,      // line u8, level u8
    gpio_read = 5,       // line u8 -> level, age, direction
    gpio_direction = 6,  // line u8, direction u8, level u8
  };

  // Reply payload byte 0: a hal::Status value (0-15), or a protocol error.
  enum class Reply : std::uint8_t {
    unsupported = 0x80,   // nonzero flags/trailer, unknown op
    unknown_port = 0x81,  // no such served port
    bad_request = 0x82,   // malformed payload
  };

  enum class Interface : std::uint8_t { i2c = 0, gpio = 1 };

  struct Header {
    std::uint8_t version = kVersion;
    Kind kind = Kind::request;
    std::uint8_t flags = 0;
    std::uint16_t session = 0, seq = 0, port = 0;
    Op op = Op::describe;
    friend constexpr bool operator==(const Header&, const Header&) = default;
  };

  struct Frame {
    Header header;
    std::span<const std::uint8_t> payload;
    std::uint8_t trailer_length = 0;
  };

  enum class DecodeError : std::uint8_t {
    none,
    truncated,
    bad_crc,
    bad_version,
    unsupported,  // flags or trailer present
  };

  // Bounded little-endian writer; ok() turns false on overflow.
  class Writer {
   public:
    explicit constexpr Writer(std::span<std::uint8_t> out) : out_(out) {}

    constexpr void u8(std::uint8_t value) {
      if (size_ < out_.size()) {
        out_[size_] = value;
      } else {
        overflow_ = true;
      }
      ++size_;
    }

    constexpr void u16(std::uint16_t value) {
      u8(static_cast<std::uint8_t>(value));
      u8(static_cast<std::uint8_t>(value >> 8));
    }

    constexpr void u32(std::uint32_t value) {
      u16(static_cast<std::uint16_t>(value));
      u16(static_cast<std::uint16_t>(value >> 16));
    }

    constexpr void bytes(std::span<const std::uint8_t> data) {
      for (auto byte : data) {
        u8(byte);
      }
    }

    // A length-prefixed string of at most 255 bytes.
    constexpr void text(std::string_view value) {
      const auto length = value.size() > 255 ? 255 : value.size();
      u8(static_cast<std::uint8_t>(length));
      for (std::size_t i = 0; i < length; ++i) {
        u8(static_cast<std::uint8_t>(value[i]));
      }
    }

    constexpr std::size_t size() const { return size_; }

    constexpr bool ok() const { return !overflow_; }

    constexpr std::span<std::uint8_t> data() const {
      return out_.first(size_ < out_.size() ? size_ : out_.size());
    }

   private:
    std::span<std::uint8_t> out_;
    std::size_t size_ = 0;
    bool overflow_ = false;
  };

  // Bounded little-endian reader; ok() turns false on underflow.
  class Reader {
   public:
    explicit constexpr Reader(std::span<const std::uint8_t> in) : in_(in) {}

    constexpr std::uint8_t u8() {
      if (offset_ >= in_.size()) {
        underflow_ = true;
        return 0;
      }
      return in_[offset_++];
    }

    constexpr std::uint16_t u16() {
      const std::uint16_t low = u8();
      return static_cast<std::uint16_t>(low | (u8() << 8));
    }

    constexpr std::uint32_t u32() {
      const std::uint32_t low = u16();
      return low | (std::uint32_t{u16()} << 16);
    }

    constexpr std::span<const std::uint8_t> bytes(std::size_t count) {
      if (in_.size() - offset_ < count || offset_ > in_.size()) {
        underflow_ = true;
        return {};
      }
      const auto result = in_.subspan(offset_, count);
      offset_ += count;
      return result;
    }

    std::string_view text() {
      const auto data = bytes(u8());
      return {reinterpret_cast<const char*>(data.data()), data.size()};
    }

    constexpr bool ok() const { return !underflow_; }

    constexpr bool done() const { return offset_ == in_.size(); }

    constexpr std::size_t remaining() const {
      return offset_ <= in_.size() ? in_.size() - offset_ : 0;
    }

   private:
    std::span<const std::uint8_t> in_;
    std::size_t offset_ = 0;
    bool underflow_ = false;
  };

  inline std::uint32_t Crc(std::span<const std::uint8_t> bytes) {
    return util::crc32::calculate(std::as_bytes(bytes));
  }

  // Encodes a complete version-1 frame into `out`; returns its size, or 0
  // when `out` is too small or the payload exceeds 65535 bytes.
  inline std::size_t Encode(const Header& header,
                            std::span<const std::uint8_t> payload,
                            std::span<std::uint8_t> out) {
    if (payload.size() > 0xffff) {
      return 0;
    }
    Writer w{out};
    w.u8(header.version);
    w.u8(static_cast<std::uint8_t>(header.kind));
    w.u8(header.flags);
    w.u16(header.session);
    w.u16(header.seq);
    w.u16(header.port);
    w.u8(static_cast<std::uint8_t>(header.op));
    w.u16(static_cast<std::uint16_t>(payload.size()));
    w.bytes(payload);
    w.u8(0);  // trailer_len
    if (!w.ok() || w.size() + 4 > out.size()) {
      return 0;
    }
    w.u32(Crc(out.first(w.size())));
    return w.size();
  }

  // Decodes a frame; the payload borrows `bytes`. A frame with flags or a
  // trailer decodes with DecodeError::unsupported and its header filled in,
  // so the receiver can answer it.
  inline std::optional<Frame> Decode(std::span<const std::uint8_t> bytes,
                                     DecodeError& error) {
    error = DecodeError::truncated;
    if (bytes.size() < kOverhead) {
      return std::nullopt;
    }
    Reader r{bytes.first(bytes.size() - 4)};
    Frame frame;
    frame.header.version = r.u8();
    frame.header.kind = static_cast<Kind>(r.u8());
    frame.header.flags = r.u8();
    frame.header.session = r.u16();
    frame.header.seq = r.u16();
    frame.header.port = r.u16();
    frame.header.op = static_cast<Op>(r.u8());
    frame.payload = r.bytes(r.u16());
    frame.trailer_length = r.u8();
    (void)r.bytes(frame.trailer_length);
    if (!r.ok() || !r.done()) {
      return std::nullopt;
    }
    Reader tail{bytes.last(4)};
    if (tail.u32() != Crc(bytes.first(bytes.size() - 4))) {
      error = DecodeError::bad_crc;
      return std::nullopt;
    }
    if (frame.header.version != kVersion) {
      error = DecodeError::bad_version;
      return std::nullopt;
    }
    error = frame.header.flags != 0 || frame.trailer_length != 0
                ? DecodeError::unsupported
                : DecodeError::none;
    return frame;
  }


}  // namespace daveos::io::remote
