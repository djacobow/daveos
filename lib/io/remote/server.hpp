#pragma once

// clang-format off
/* tasuki-io-binding/1
# Serves local buses and lines to other boards over the Tasuki remote-bus
# protocol (io::RemoteBusServer below). Port 1 is the served I2C bus, port 2
# the served lines (line0-line3, in order). Answers discovery by `name`.
compatible: tasuki/remote-bus-server
description: Tasuki remote-bus server over UDP.
driver:
  type: tasuki::io::RemoteBusServer<Platform>
  header: io/remote/server.hpp
  init: "{platform, $net.device, \"$name\", $i2c.bus, {$line0.device, $line1.device, $line2.device, $line3.device}}"
properties:
  name: {type: string, required: true, description: Node name that clients discover.}
consumes:
  net:
    interface: datagram
    requires: {max_payload: 1200 bytes, broadcast: true}
  i2c: {interface: i2c, whole: true, optional: true, without: [i2c]}
  line0: {interface: gpio, optional: true, without: [line0]}
  line1: {interface: gpio, optional: true, without: [line1]}
  line2: {interface: gpio, optional: true, without: [line2]}
  line3: {interface: gpio, optional: true, without: [line3]}
*/
// clang-format on

#include <array>
#include <atomic>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>

#include "hal/i2c/action.hpp"
#include "io/gpio.hpp"
#include "io/remote/protocol.hpp"
#include "net/datagram.h"

namespace tasuki::io {


  // A served I2C provider, type-erased: any member with transfer(), probe(),
  // reset(), acquire()/release() and a rate (I2C controllers, bit-banged I2C).
  struct BusPort {
    void* owner = nullptr;
    hal::Status (*transfer)(void*, hal::i2c::Address,
                            std::span<const hal::i2c::Action>,
                            hal::i2c::Callback) = nullptr;
    hal::Status (*probe)(void*, hal::i2c::Address,
                         hal::i2c::Callback) = nullptr;
    hal::Status (*reset)(void*, hal::Callback<hal::ResetResult>) = nullptr;
    bool (*acquire)(void*) = nullptr;
    void (*release)(void*) = nullptr;
    std::uint32_t rate_hz = 0;

    explicit constexpr operator bool() const { return owner != nullptr; }

    template <typename Bus>
    static BusPort of(Bus& bus) {
      BusPort port;
      port.owner = &bus;
      port.transfer = [](void* self, hal::i2c::Address address,
                         std::span<const hal::i2c::Action> actions,
                         hal::i2c::Callback callback) {
        return static_cast<Bus*>(self)->transfer(address, actions, callback,
                                                 std::nullopt);
      };
      port.probe = [](void* self, hal::i2c::Address address,
                      hal::i2c::Callback callback) {
        return static_cast<Bus*>(self)->probe(address, callback, std::nullopt);
      };
      port.reset = [](void* self, hal::Callback<hal::ResetResult> callback) {
        return static_cast<Bus*>(self)->reset(callback, std::nullopt);
      };
      port.acquire = [](void* self) {
        return static_cast<Bus*>(self)->acquire();
      };
      port.release = [](void* self) { static_cast<Bus*>(self)->release(); };
      port.rate_hz = Bus::kRateHz;
      return port;
    }
  };

  // The remote-bus server (docs/spec/io.md, "Remote bus").
  //
  // Execution: tick(now) runs in task context (the io runtime): it drains the
  //   socket, answers discovery and describe at once, starts at most one I2C
  //   operation (holding the bus lease for it), and sends that reply when the
  //   bus completes. GPIO operations on the served MCU lines complete at once.
  // Ordering: one outstanding request per port. A new sequence number while
  //   one is in flight is answered `busy`; a repeat of the in-flight one is
  //   ignored; a repeat of the last answered one gets the cached reply again,
  //   so a retransmission never replays a write.
  // Session: a nonzero value chosen at the first tick from the clock; it
  //   changes across resets, which tells clients the server restarted.
  // Lifetime: the bus, lines and socket outlive this object, which does not
  //   move after the first tick.
  template <typename Platform>
  class RemoteBusServer {
   public:
    static constexpr std::size_t kLines = 4, kMaxActions = 16;
    static constexpr std::size_t kMaxWrite = 1024, kMaxRead = 1024;
    static constexpr std::uint16_t kI2cPort = 1, kGpioPort = 2;
    static constexpr std::uint32_t kBusyRetryUs = 20000;

    RemoteBusServer(Platform& platform, net::Datagram socket,
                    std::string_view name, BusPort bus,
                    const std::array<gpio::Line, kLines>& lines)
        : platform_(platform),
          socket_(socket),
          name_(name),
          bus_(bus),
          lines_(lines) {}

    RemoteBusServer(const RemoteBusServer&) = delete;
    RemoteBusServer& operator=(const RemoteBusServer&) = delete;

    std::uint16_t session() const { return session_; }

    std::uint32_t requests() const { return requests_; }

    std::uint32_t duplicates() const { return duplicates_; }

    void tick(core::Time now) {
      if (session_ == 0) {
        session_ = static_cast<std::uint16_t>((now ^ (now >> 16)) | 1);
      }
      if (!socket_.ready()) {
        return;
      }
      Finish(now);
      for (int i = 0; i < 4; ++i) {
        net::Endpoint from;
        const auto size = socket_.receive(rx_, from);
        if (size == 0) {
          break;
        }
        Handle(std::span<const std::uint8_t>{rx_.data(), size}, from, now);
      }
      Start(now);
    }

   private:
    using Header = remote::Header;
    using Op = remote::Op;

    struct Cache {
      bool valid = false;
      std::uint16_t seq = 0;
      net::Endpoint to;
      std::size_t size = 0;
      std::array<std::uint8_t, 1200> bytes{};
    };

    void Handle(std::span<const std::uint8_t> bytes, const net::Endpoint& from,
                core::Time now) {
      remote::DecodeError error;
      const auto frame = remote::Decode(bytes, error);
      if (!frame) {
        return;  // corrupt or foreign: not answerable
      }
      const auto& header = frame->header;
      // Reserved fields first, for every kind: version 1 answers a frame
      // with flags or a trailer `unsupported` and acts on nothing in it, so
      // a later version can give them meaning (an authentication tag).
      if (error == remote::DecodeError::unsupported) {
        if (header.kind == remote::Kind::request ||
            header.kind == remote::Kind::discover) {
          ++requests_;
          Error(header, from, remote::Reply::unsupported);
        }
        return;
      }
      if (header.kind == remote::Kind::discover) {
        remote::Reader r{frame->payload};
        if (r.text() == name_) {
          std::array<std::uint8_t, 64> payload{};
          remote::Writer w{payload};
          w.text(name_);
          Send({remote::kVersion, remote::Kind::announce, 0, session_, 0, 0,
                Op::describe},
               w.data(), from);
        }
        return;
      }
      if (header.kind != remote::Kind::request) {
        return;
      }
      ++requests_;
      if (header.op == Op::describe) {
        Describe(header, from);
        return;
      }
      Cache* cache = CacheFor(header.port);
      if (!cache) {
        Error(header, from, remote::Reply::unknown_port);
        return;
      }
      if (cache->valid && cache->seq == header.seq && cache->to == from) {
        ++duplicates_;
        (void)socket_.send(from, std::span{cache->bytes.data(), cache->size});
        return;
      }
      if (header.port == kGpioPort) {
        Gpio(header, frame->payload, from, *cache);
        return;
      }
      if (pending_ || active_) {
        if (!(seq_ == header.seq && client_ == from)) {
          Answer(header, from, hal::Status::busy);
        }
        return;
      }
      if (!Stage(header, frame->payload)) {
        Error(header, from, remote::Reply::bad_request);
        return;
      }
      request_ = header;
      seq_ = header.seq;
      client_ = from;
      pending_ = true;
      received_at_ = now;
    }

    Cache* CacheFor(std::uint16_t port) {
      if (port == kI2cPort && bus_) {
        return &i2c_cache_;
      }
      if (port == kGpioPort &&
          (lines_[0] || lines_[1] || lines_[2] || lines_[3])) {
        return &gpio_cache_;
      }
      return nullptr;
    }

    void Describe(const Header& request, const net::Endpoint& from) {
      std::array<std::uint8_t, 128> payload{};
      remote::Writer w{payload};
      w.u8(static_cast<std::uint8_t>(hal::Status::ok));
      w.text(name_);
      std::uint8_t count = 0;
      count += bus_ ? 1 : 0;
      count += CacheFor(kGpioPort) ? 1 : 0;
      w.u8(count);
      if (bus_) {
        w.u16(kI2cPort);
        w.u8(static_cast<std::uint8_t>(remote::Interface::i2c));
        w.text("i2c");
        w.u32(bus_.rate_hz);
        w.u16(kMaxWrite);
        w.u16(kMaxRead);
      }
      if (CacheFor(kGpioPort)) {
        w.u16(kGpioPort);
        w.u8(static_cast<std::uint8_t>(remote::Interface::gpio));
        w.text("gpio");
        w.u8(kLines);
        w.u8(0x03);  // switchable, readback
      }
      Respond(request, w.data(), from, nullptr);
    }

    // Copies an I2C request's action list and write bytes into staging.
    bool Stage(const Header& header, std::span<const std::uint8_t> payload) {
      remote::Reader r{payload};
      if (header.op == Op::reset) {
        return r.done();
      }
      address_ = hal::i2c::Address{r.u8()};
      if (header.op == Op::probe) {
        return r.ok() && r.done() && address_.valid();
      }
      if (header.op != Op::xfer) {
        return false;
      }
      count_ = r.u8();
      std::size_t written = 0, read = 0;
      if (count_ == 0 || count_ > kMaxActions || !address_.valid()) {
        return false;
      }
      for (std::size_t i = 0; i < count_; ++i) {
        const auto kind = r.u8();
        const std::size_t length = r.u16();
        if (kind == 0) {
          const auto bytes = r.bytes(length);
          if (!r.ok() || written + length > kMaxWrite) {
            return false;
          }
          std::copy(bytes.begin(), bytes.end(), tx_.begin() + written);
          actions_[i] = hal::i2c::write({tx_.data() + written, length});
          written += length;
        } else if (kind == 1) {
          if (read + length > kMaxRead) {
            return false;
          }
          actions_[i] = hal::i2c::read({read_.data() + read, length});
          read += length;
        } else {
          return false;
        }
      }
      return r.ok() && r.done();
    }

    // Starts the staged I2C operation under the bus lease; a busy bus is
    // retried on later ticks for a while, then answered busy.
    void Start(core::Time now) {
      if (!pending_ || active_) {
        return;
      }
      hal::Status status = hal::Status::busy;
      if (bus_.acquire(bus_.owner)) {
        done_.store(false, std::memory_order_relaxed);
        if (request_.op == Op::xfer) {
          status = bus_.transfer(
              bus_.owner, address_, std::span{actions_.data(), count_},
              hal::i2c::Callback::bind<&RemoteBusServer::Transferred>(*this));
        } else if (request_.op == Op::probe) {
          status = bus_.probe(
              bus_.owner, address_,
              hal::i2c::Callback::bind<&RemoteBusServer::Transferred>(*this));
        } else {
          status =
              bus_.reset(bus_.owner, hal::Callback<hal::ResetResult>::bind<
                                         &RemoteBusServer::Recovered>(*this));
        }
        if (status != hal::Status::ok) {
          bus_.release(bus_.owner);
        }
      }
      if (status == hal::Status::ok) {
        active_ = true;
        pending_ = false;
        return;
      }
      if (status != hal::Status::busy || now - received_at_ > kBusyRetryUs) {
        pending_ = false;
        Answer(request_, client_, status, &i2c_cache_);
      }
    }

    // Interrupt context: publish only.
    void Transferred(const hal::i2c::Result& result) {
      result_ = result.status;
      completed_ = result.completed_actions;
      done_.store(true, std::memory_order_release);
    }

    void Recovered(const hal::ResetResult& result) {
      result_ = result.status;
      completed_ = 0;
      done_.store(true, std::memory_order_release);
    }

    void Finish(core::Time) {
      if (!active_ || !done_.load(std::memory_order_acquire)) {
        return;
      }
      active_ = false;
      bus_.release(bus_.owner);
      remote::Writer w{scratch_};
      w.u8(static_cast<std::uint8_t>(result_));
      if (request_.op == Op::xfer) {
        w.u8(static_cast<std::uint8_t>(completed_));
        for (std::size_t i = 0; i < completed_ && i < count_; ++i) {
          if (actions_[i].operation == hal::i2c::Operation::read) {
            w.bytes(actions_[i].rx);
          }
        }
      }
      Respond(request_, w.data(), client_, &i2c_cache_);
    }

    void Gpio(const Header& header, std::span<const std::uint8_t> payload,
              const net::Endpoint& from, Cache& cache) {
      remote::Reader r{payload};
      const std::size_t line = r.u8();
      if (!r.ok() || line >= kLines || !lines_[line]) {
        Error(header, from, remote::Reply::bad_request);
        return;
      }
      const auto& handle = lines_[line];
      std::array<std::uint8_t, 8> reply{};
      remote::Writer w{reply};
      if (header.op == Op::gpio_read && r.done()) {
        w.u8(static_cast<std::uint8_t>(hal::Status::ok));
        w.u8(handle.get() == gpio::Level::high ? 1 : 0);
        w.u32(0);  // sampled now
        w.u8(direction_[line] ? static_cast<std::uint8_t>(*direction_[line])
                              : 0xff);
      } else if (header.op == Op::gpio_write) {
        const auto level = r.u8() ? gpio::Level::high : gpio::Level::low;
        if (!r.ok() || !r.done()) {
          Error(header, from, remote::Reply::bad_request);
          return;
        }
        handle.set(level);
        w.u8(static_cast<std::uint8_t>(hal::Status::ok));
      } else if (header.op == Op::gpio_direction) {
        const bool output = r.u8() != 0;
        const auto level = r.u8() ? gpio::Level::high : gpio::Level::low;
        if (!r.ok() || !r.done()) {
          Error(header, from, remote::Reply::bad_request);
          return;
        }
        hal::Status status = hal::Status::ok;
        if (output) {
          handle.set(level);  // latched before the driver is enabled
          status = handle.configure(gpio::Mode::output);
        } else {
          status = handle.configure(gpio::Mode::input);
        }
        if (status == hal::Status::ok) {
          direction_[line] =
              output ? gpio::Direction::output : gpio::Direction::input;
        }
        w.u8(static_cast<std::uint8_t>(status));
      } else {
        Error(header, from, remote::Reply::unsupported);
        return;
      }
      Respond(header, w.data(), from, &cache);
    }

    void Answer(const Header& request, const net::Endpoint& to,
                hal::Status status, Cache* cache = nullptr) {
      const std::array<std::uint8_t, 1> payload{
          static_cast<std::uint8_t>(status)};
      Respond(request, payload, to, cache);
    }

    void Error(const Header& request, const net::Endpoint& to,
               remote::Reply error) {
      const std::array<std::uint8_t, 1> payload{
          static_cast<std::uint8_t>(error)};
      Respond(request, payload, to, nullptr);
    }

    void Respond(const Header& request, std::span<const std::uint8_t> payload,
                 const net::Endpoint& to, Cache* cache) {
      Header header = request;
      header.kind = remote::Kind::reply;
      header.flags = 0;
      header.session = session_;
      const auto size = remote::Encode(header, payload, tx_frame_);
      if (size == 0) {
        return;
      }
      (void)socket_.send(to, std::span{tx_frame_.data(), size});
      if (cache) {
        cache->valid = true;
        cache->seq = request.seq;
        cache->to = to;
        cache->size = size;
        std::copy_n(tx_frame_.begin(), size, cache->bytes.begin());
      }
    }

    void Send(const Header& header, std::span<const std::uint8_t> payload,
              const net::Endpoint& to) {
      const auto size = remote::Encode(header, payload, tx_frame_);
      if (size != 0) {
        (void)socket_.send(to, std::span{tx_frame_.data(), size});
      }
    }

    Platform& platform_;
    net::Datagram socket_;
    std::string_view name_;
    BusPort bus_;
    std::array<gpio::Line, kLines> lines_;
    std::array<std::optional<gpio::Direction>, kLines> direction_{};
    std::uint16_t session_ = 0;
    std::array<std::uint8_t, 1200> rx_{}, tx_frame_{};
    // The in-flight I2C operation.
    Header request_{};
    net::Endpoint client_{};
    std::uint16_t seq_ = 0;
    bool pending_ = false, active_ = false;
    core::Time received_at_ = 0;
    hal::i2c::Address address_{0};
    std::size_t count_ = 0;
    std::array<hal::i2c::Action, kMaxActions> actions_{};
    std::array<std::uint8_t, kMaxWrite> tx_{};
    std::array<std::uint8_t, kMaxRead> read_{};
    std::array<std::uint8_t, kMaxRead + 2> scratch_{};
    std::atomic<bool> done_{false};
    hal::Status result_ = hal::Status::ok;
    std::size_t completed_ = 0;
    Cache i2c_cache_, gpio_cache_;
    std::uint32_t requests_ = 0, duplicates_ = 0;
  };


}  // namespace tasuki::io
