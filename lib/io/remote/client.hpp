#pragma once

// clang-format off
/* tasuki-io-binding/1
# Another board's buses over the Tasuki remote-bus protocol
# (io::RemoteBus below). Finds the server named `server` by UDP broadcast,
# or uses `address` when given, and checks its describe reply (served I2C
# rate) against `rate`. Its lines are the server's served lines, in order.
# Recovery is its own: a lost link or a server restart is rediscovered, so
# give the node `auto_reset: off`.
compatible: tasuki/remote-bus
description: Tasuki remote-bus client; provides the server's I2C bus and lines.
driver:
  type: tasuki::io::RemoteBus<Platform, $i2c.size>
  header: io/remote/client.hpp
  init: "{platform, $net.device, \"$server\", \"$address\", $rate, {{$i2c.table}}}"
properties:
  server: {type: string, required: true, description: The server's node name.}
  address: {type: string, default: "", description: Server IPv4 (dotted); empty discovers it.}
  rate: {type: frequency, required: true, description: The served bus's rate; checked at link-up.}
consumes:
  net:
    interface: datagram
    requires: {max_payload: 1200 bytes, broadcast: true}
provides:
  i2c:
    interface: i2c
    capabilities:
      rate: $rate
      max_write: 1024 bytes
      max_read: 1024 bytes
      repeated_start: full
      probe: true
      completion: task
      latency_per_transaction: 2 ms
  gpio:
    interface: gpio
    count: 4
    capabilities: {line: deferred, switchable: true, readback: true}
*/
// clang-format on

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>

#include "core/platform/timer_callback.hpp"
#include "core/schedule/module.hpp"
#include "core/state_machine/state_machine.hpp"
#include "hal/i2c/action.hpp"
#include "io/gpio.hpp"
#include "io/remote/protocol.hpp"
#include "net/datagram.h"

namespace tasuki::io {


  // Parses a dotted IPv4 address; empty or malformed gives nullopt.
  inline std::optional<net::Endpoint> ParseEndpoint(std::string_view text,
                                                    std::uint16_t port) {
    net::Endpoint endpoint{{}, port};
    std::size_t part = 0;
    std::uint32_t value = 0;
    bool digit = false;
    for (std::size_t i = 0; i <= text.size(); ++i) {
      if (i == text.size() || text[i] == '.') {
        if (!digit || part > 3) {
          return std::nullopt;
        }
        endpoint.address[part++] = static_cast<std::uint8_t>(value);
        value = 0;
        digit = false;
      } else if (text[i] >= '0' && text[i] <= '9' && value < 100) {
        value = value * 10 + static_cast<std::uint32_t>(text[i] - '0');
        digit = true;
        if (value > 255) {
          return std::nullopt;
        }
      } else {
        return std::nullopt;
      }
    }
    if (part != 4) {
      return std::nullopt;
    }
    return endpoint;
  }

  // The remote-bus client as a generated provider of an I2C bus (devices by
  // index, like an MCU controller) and four deferred GPIO lines.
  //
  // Admission: Device::start() may run in task or interrupt context, as for
  //   any provider: it validates the action list against the 1024-byte
  //   limits, stages it and returns ok, busy (one transaction at a time) or
  //   unavailable (no link). The io runtime's tick sends it.
  // Completion: exactly once, in interrupt context: the tick copies reply
  //   bytes into the caller's read buffers, then hands the result to a 1 us
  //   scheduler timer (io::CompletionRelay, design: "small additions to the
  //   transport contract"), whose callback runs in the HAL interrupt domain.
  // Deadline: end-to-end from start(): the driver's timeout (or the HAL
  //   estimate) plus 50 ms for the network. Requests are retransmitted with
  //   the same sequence number every 30 ms; the server answers repeats from
  //   its cache, so a write is never replayed. At expiry the status is
  //   `timeout`, or `uncertain` if the request carried a write and was sent.
  // Link: a state machine discovers the server (broadcast, or `address`),
  //   checks its describe reply, and serves requests while up. Three expired
  //   requests in a row, or a reply with a new session (the server
  //   restarted), take the link down; faulted() is true until it is back, and
  //   the io runtime's readiness generation then invalidates consumers. After
  //   a restart the lines' last commanded state is re-applied.
  // Pins: requests (task context) are flushed one per round trip; read()
  //   returns the last sample, refreshed every 20 ms for lines in use.
  // Lifetime: the socket and scheduler outlive this object, which does not
  //   move after init().
  template <typename Platform, std::size_t N>
  class RemoteBus {
    using Status = hal::Status;
    using Action = hal::i2c::Action;
    using Level = gpio::Level;
    using Direction = gpio::Direction;
    static constexpr core::Time kRetransmitUs = 30000, kLinkAllowanceUs = 50000,
                                kDiscoverUs = 250000, kDescribeUs = 300000,
                                kPinSampleUs = 20000;
    static constexpr std::size_t kMaxActions = 16, kMaxBytes = 1024,
                                 kLinkFailures = 3;

   public:
    static constexpr std::size_t kLines = 4;
    static constexpr std::uint16_t kI2cPort = 1, kGpioPort = 2;

    RemoteBus(Platform& platform, net::Datagram socket, std::string_view server,
              std::string_view address, std::uint32_t rate_hz,
              std::array<hal::i2c::Address, N> devices)
        : platform_(platform),
          socket_(socket),
          server_name_(server),
          fixed_(ParseEndpoint(address, remote::kServerPort)),
          rate_hz_(rate_hz),
          devices_(devices) {}

    RemoteBus(const RemoteBus&) = delete;
    RemoteBus& operator=(const RemoteBus&) = delete;

    template <std::size_t Index>
    static hal::i2c::Device device(RemoteBus& owner) {
      static_assert(Index < N);
      return {&owner, Index, &kOperations};
    }

    io::gpio::Pin pin(std::size_t line) {
      return {this, line, &kPinOperations};
    }

    const char* name() const { return name_.data(); }

    template <typename Event>
    hal::Status init(core::SchedulerInterface<Event>& scheduler) {
      // Arms the 1 us relay timer from the tick; both run in task context,
      // and the callback in the timer's interrupt domain.
      relay_context_ = &scheduler;
      relay_ = [](void* context, const core::TimerCallback& callback) {
        return static_cast<core::SchedulerInterface<Event>*>(context)->timer(
                   std::chrono::microseconds{1}, callback) == core::Status::ok;
      };
      std::size_t length = server_name_.size() < 15 ? server_name_.size() : 15;
      for (std::size_t i = 0; i < length; ++i) {
        name_[i] = server_name_[i];
      }
      return hal::Status::ok;
    }

    void tick(core::Time now) { machine_.tick(*this, now); }

    // Link down, describe mismatch, or not yet up.
    bool faulted() const { return machine_.state() != State::up; }

    bool mismatch() const { return mismatch_; }

    std::uint16_t session() const { return session_; }

    // ----- io runtime bus tools ----------------------------------------------
    bool acquire() {
      if (leased_) {
        return false;
      }
      leased_ = true;
      return true;
    }

    void release() { leased_ = false; }

    Status probe(hal::i2c::Address address, hal::i2c::Callback callback,
                 std::optional<hal::Duration> timeout) {
      return Stage(remote::Op::probe, address, kProbeActions, callback,
                   timeout);
    }

    Status reset(hal::Callback<hal::ResetResult> callback,
                 std::optional<hal::Duration>) {
      if (!callback) {
        return Status::invalid_argument;
      }
      reset_callback_ = callback;
      return Stage(remote::Op::reset, hal::i2c::Address{0x08}, {}, {},
                   std::nullopt);
    }

    const hal::Statistics& statistics() const { return statistics_; }

    // Request round trips (first send to reply), for `io stats` and the
    // binding's latency capability.
    struct RoundTrips {
      std::uint32_t count = 0;
      std::uint64_t total_us = 0;
      std::uint32_t max_us = 0;
    };

    const RoundTrips& round_trips() const { return round_trips_; }

   private:
    enum class State : std::uint8_t { discovering, describing, up };

    class Link : public core::StateMachine<Link, State, State::discovering, 3> {
     public:
      void Step(State cs, State& ns, RemoteBus& self, core::Time now) {
        switch (cs) {
          case State::discovering:
            if (self.fixed_) {
              self.server_ = *self.fixed_;
              ns = State::describing;
            } else if (self.Announced()) {
              ns = State::describing;
            } else {
              self.Discover(now);
            }
            break;
          case State::describing:
            switch (self.Describing(now)) {
              case Outcome::pending:
                break;
              case Outcome::done:
                ns = State::up;
                break;
              case Outcome::failed:
                ns = self.fixed_ ? State::describing : State::discovering;
                break;
            }
            break;
          case State::up:
            if (!self.Serve(now)) {
              ns = self.restarted_ ? State::describing : State::discovering;
            }
            break;
        }
      }
    };

    enum class Outcome : std::uint8_t { pending, done, failed };

    // The one request on the wire.
    struct Request {
      bool active = false;
      remote::Op op = remote::Op::describe;
      std::uint16_t seq = 0, port = 0;
      core::Time sent_at = 0, first_sent = 0, deadline = 0;
      bool sent = false, writes = false;
      std::size_t size = 0;  // encoded frame in tx_
      int line = -1;         // GPIO line, or -1
    };

    struct Line {
      std::optional<Direction> commanded, confirmed;
      Level level = Level::low;  // commanded output level
      bool direction_dirty = false, level_dirty = false, used = false;
      core::Time next_sample = 0;
      std::optional<Level> sampled;
      core::Time captured_at = 0;
      Status status = Status::not_initialized;
    };

    // ----- staging (task or interrupt context) ------------------------------
    Status Stage(remote::Op op, hal::i2c::Address address,
                 std::span<const Action> actions, hal::i2c::Callback callback,
                 std::optional<hal::Duration> timeout) {
      if (op != remote::Op::reset && (!callback || !address.valid())) {
        return Status::invalid_argument;
      }
      if (actions.size() > kMaxActions) {
        return Status::unsupported_buffer;
      }
      std::size_t written = 0, read = 0;
      bool writes = false;
      for (const auto& action : actions) {
        if (action.operation == hal::i2c::Operation::write) {
          written += action.tx.size();
          writes = true;
        } else if (action.operation == hal::i2c::Operation::read) {
          read += action.rx.size();
        }
      }
      if (written > kMaxBytes || read > kMaxBytes) {
        return Status::unsupported_buffer;
      }
      if (faulted()) {
        return Status::unavailable;
      }
      bool expected = false;
      if (!staging_.compare_exchange_strong(expected, true,
                                            std::memory_order_acq_rel)) {
        return Status::busy;
      }
      std::uint64_t wire = 0;
      for (const auto& action : actions) {
        wire += 9ull * (action.tx.size() + action.rx.size() + 1);
      }
      const std::uint64_t budget =
          timeout ? timeout->microseconds()
                  : std::max<std::uint64_t>(
                        10000,
                        4 * wire * 1000000 / (rate_hz_ ? rate_hz_ : 1) + 1000);
      i2c_op_ = op;
      i2c_address_ = address;
      i2c_actions_ = actions;
      i2c_callback_ = callback;
      i2c_writes_ = writes;
      i2c_deadline_ = platform_.now() + budget + kLinkAllowanceUs;
      ++statistics_.accepted;
      staged_.store(true, std::memory_order_release);
      return Status::ok;
    }

    static Status Start(void* owner, std::size_t index,
                        std::span<const Action> actions,
                        hal::i2c::Callback callback,
                        std::optional<hal::Duration> timeout) {
      auto& self = *static_cast<RemoteBus*>(owner);
      if (index >= N) {
        return Status::invalid_argument;
      }
      bool probe_only = true;
      for (const auto& action : actions) {
        probe_only =
            probe_only && action.operation == hal::i2c::Operation::probe;
      }
      return self.Stage(probe_only ? remote::Op::probe : remote::Op::xfer,
                        self.devices_[index], actions, callback, timeout);
    }

    static hal::Statistics Statistics(void* owner, std::size_t) {
      return static_cast<RemoteBus*>(owner)->statistics_;
    }

    static void Clear(void* owner, std::size_t) {
      static_cast<RemoteBus*>(owner)->statistics_ = {};
    }

    // ----- link
    // ---------------------------------------------------------------
    void Discover(core::Time now) {
      if (!socket_.ready() || (sent_discover_ && now < next_discover_)) {
        Drain();
        return;
      }
      std::array<std::uint8_t, 32> payload{};
      remote::Writer w{payload};
      w.text(server_name_);
      const auto size =
          remote::Encode({remote::kVersion, remote::Kind::discover, 0, 0, 0, 0,
                          remote::Op::describe},
                         w.data(), tx_);
      (void)socket_.send({net::kBroadcast, remote::kServerPort},
                         std::span{tx_.data(), size});
      sent_discover_ = true;
      next_discover_ = now + kDiscoverUs;
    }

    // Reads datagrams until an announce from our server arrives.
    bool Announced() {
      for (int i = 0; i < 4; ++i) {
        net::Endpoint from;
        const auto size = socket_.receive(rx_, from);
        if (size == 0) {
          return false;
        }
        remote::DecodeError error;
        const auto frame = remote::Decode(
            std::span<const std::uint8_t>{rx_.data(), size}, error);
        if (!frame || error != remote::DecodeError::none ||
            frame->header.kind != remote::Kind::announce) {
          continue;
        }
        remote::Reader r{frame->payload};
        if (r.text() == server_name_) {
          server_ = from;
          return true;
        }
      }
      return false;
    }

    void Drain() {
      net::Endpoint from;
      while (socket_.receive(rx_, from) != 0) {
      }
    }

    Outcome Describing(core::Time now) {
      if (!request_.active) {
        if (!socket_.ready()) {
          return Outcome::pending;
        }
        Send(remote::Op::describe, 0, {}, now, now + kDescribeUs, false, -1);
        return Outcome::pending;
      }
      const auto reply = Poll(now);
      if (!reply) {
        if (Expired(now)) {
          request_.active = false;
          return Outcome::failed;
        }
        return Outcome::pending;
      }
      request_.active = false;
      session_ = reply->header.session;
      restarted_ = false;
      remote::Reader r{reply->payload};
      const auto status = r.u8();
      (void)r.text();
      const std::size_t count = r.u8();
      bool i2c_ok = N == 0, gpio_ok = false;
      for (std::size_t i = 0; i < count && r.ok(); ++i) {
        const auto port = r.u16();
        const auto interface = static_cast<remote::Interface>(r.u8());
        (void)r.text();
        if (interface == remote::Interface::i2c) {
          const auto rate = r.u32();
          (void)r.u16();
          (void)r.u16();
          i2c_ok = i2c_ok || (port == kI2cPort && rate == rate_hz_);
        } else {
          (void)r.u8();
          (void)r.u8();
          gpio_ok = port == kGpioPort;
        }
      }
      (void)gpio_ok;
      mismatch_ = status != 0 || !r.ok() || !i2c_ok;
      if (mismatch_) {
        return Outcome::failed;
      }
      failures_ = 0;
      for (auto& line : lines_) {
        // After a link-up (first or after a restart) re-apply the commanded
        // state; the server's lines may have been reset.
        line.direction_dirty = line.commanded.has_value();
        line.level_dirty = line.commanded == Direction::output;
        line.confirmed.reset();
      }
      return Outcome::done;
    }

    // Serves staged requests while up; false when the link must restart.
    bool Serve(core::Time now) {
      if (request_.active) {
        const auto reply = Poll(now);
        if (restarted_) {
          // The server restarted: what it held is gone. The request in
          // flight ends as if expired (uncertain if it carried a write).
          request_.active = false;
          Expire();
          return false;
        }
        if (reply) {
          request_.active = false;
          failures_ = 0;
          Complete(*reply, now);
        } else if (Expired(now)) {
          request_.active = false;
          Expire();
          if (++failures_ >= kLinkFailures) {
            FailAll(Status::unavailable);
            return false;
          }
        }
        return true;
      }
      if (delivering_.load(std::memory_order_acquire)) {
        ArmRelay();
        return true;
      }
      if (staged_.load(std::memory_order_acquire)) {
        if (now >= i2c_deadline_) {
          Finish(Status::timeout, 0);
          return true;
        }
        SendI2c(now);
        return true;
      }
      Pins(now);
      Drain();
      return true;
    }

    void SendI2c(core::Time now) {
      std::array<std::uint8_t, kMaxBytes + 3 * kMaxActions + 2> payload{};
      remote::Writer w{payload};
      if (i2c_op_ != remote::Op::reset) {
        w.u8(i2c_address_.value);
      }
      if (i2c_op_ == remote::Op::xfer) {
        w.u8(static_cast<std::uint8_t>(i2c_actions_.size()));
        for (const auto& action : i2c_actions_) {
          if (action.operation == hal::i2c::Operation::write) {
            w.u8(0);
            w.u16(static_cast<std::uint16_t>(action.tx.size()));
            w.bytes(action.tx);
          } else {
            w.u8(1);
            w.u16(static_cast<std::uint16_t>(action.rx.size()));
          }
        }
      }
      Send(i2c_op_, kI2cPort, w.data(), now, i2c_deadline_, i2c_writes_, -1);
    }

    void Pins(core::Time now) {
      for (std::size_t i = 0; i < kLines; ++i) {
        auto& line = lines_[i];
        std::array<std::uint8_t, 3> payload{static_cast<std::uint8_t>(i)};
        if (line.direction_dirty) {
          const bool output = line.commanded == Direction::output;
          payload[1] = output ? 1 : 0;
          payload[2] = line.level == Level::high ? 1 : 0;
          line.direction_dirty = false;
          line.level_dirty = false;
          Send(remote::Op::gpio_direction, kGpioPort, payload, now,
               now + kLinkAllowanceUs, true, static_cast<int>(i));
          return;
        }
        if (line.level_dirty) {
          payload[1] = line.level == Level::high ? 1 : 0;
          line.level_dirty = false;
          Send(remote::Op::gpio_write, kGpioPort, std::span{payload}.first(2),
               now, now + kLinkAllowanceUs, true, static_cast<int>(i));
          return;
        }
      }
      for (std::size_t n = 0; n < kLines; ++n) {
        const std::size_t i = (next_line_ + n) % kLines;
        auto& line = lines_[i];
        if (line.used && now >= line.next_sample) {
          line.next_sample = now + kPinSampleUs;
          next_line_ = (i + 1) % kLines;
          const std::array<std::uint8_t, 1> payload{
              static_cast<std::uint8_t>(i)};
          Send(remote::Op::gpio_read, kGpioPort, payload, now,
               now + kLinkAllowanceUs, false, static_cast<int>(i));
          return;
        }
      }
    }

    void Send(remote::Op op, std::uint16_t port,
              std::span<const std::uint8_t> payload, core::Time now,
              core::Time deadline, bool writes, int line) {
      request_ = {};
      request_.active = true;
      request_.op = op;
      request_.seq = ++seq_ == 0 ? ++seq_ : seq_;
      request_.port = port;
      request_.deadline = deadline;
      request_.writes = writes;
      request_.line = line;
      request_.size = remote::Encode({remote::kVersion, remote::Kind::request,
                                      0, session_, request_.seq, port, op},
                                     payload, tx_);
      request_.first_sent = now;
      Transmit(now);
    }

    void Transmit(core::Time now) {
      if (request_.size &&
          socket_.send(server_, std::span{tx_.data(), request_.size})) {
        request_.sent = true;
      }
      request_.sent_at = now;
    }

    bool Expired(core::Time now) const { return now >= request_.deadline; }

    // The matching reply, retransmitting while none arrives.
    std::optional<remote::Frame> Poll(core::Time now) {
      for (int i = 0; i < 4; ++i) {
        net::Endpoint from;
        const auto size = socket_.receive(rx_, from);
        if (size == 0) {
          break;
        }
        remote::DecodeError error;
        const auto frame = remote::Decode(
            std::span<const std::uint8_t>{rx_.data(), size}, error);
        if (!frame || error != remote::DecodeError::none ||
            frame->header.kind != remote::Kind::reply ||
            frame->header.seq != request_.seq || from != server_) {
          continue;  // stale, foreign or late
        }
        if (request_.op != remote::Op::describe && session_ != 0 &&
            frame->header.session != session_) {
          restarted_ = true;
          return std::nullopt;
        }
        return frame;
      }
      if (now - request_.sent_at >= kRetransmitUs) {
        Transmit(now);
      }
      return std::nullopt;
    }

    void Complete(const remote::Frame& reply, core::Time now) {
      const auto trip = static_cast<std::uint32_t>(now - request_.first_sent);
      ++round_trips_.count;
      round_trips_.total_us += trip;
      round_trips_.max_us = std::max(round_trips_.max_us, trip);
      remote::Reader r{reply.payload};
      const auto code = r.u8();
      const auto status = code <= static_cast<std::uint8_t>(Status::uncertain)
                              ? static_cast<Status>(code)
                              : Status::hardware_error;
      if (request_.line >= 0) {
        auto& line = lines_[static_cast<std::size_t>(request_.line)];
        line.status = status;
        if (request_.op == remote::Op::gpio_read && status == Status::ok) {
          line.sampled = r.u8() ? Level::high : Level::low;
          const auto age = r.u32();
          line.captured_at = now > age ? now - age : 0;
          const auto direction = r.u8();
          if (direction <= 1) {
            line.confirmed = static_cast<Direction>(direction);
          }
        } else if (request_.op == remote::Op::gpio_direction &&
                   status == Status::ok) {
          line.confirmed = line.commanded;
        }
        return;
      }
      if (request_.op == remote::Op::reset) {
        FinishReset(status);
        return;
      }
      std::size_t completed = 0;
      if (request_.op == remote::Op::xfer) {
        completed = r.u8();
        for (std::size_t i = 0; i < completed && i < i2c_actions_.size(); ++i) {
          const auto& action = i2c_actions_[i];
          if (action.operation == hal::i2c::Operation::read) {
            const auto bytes = r.bytes(action.rx.size());
            std::copy(bytes.begin(), bytes.end(), action.rx.begin());
          }
        }
      } else if (status == Status::ok) {
        completed = i2c_actions_.size();
      }
      Finish(r.ok() ? status : Status::response_mismatch, completed);
    }

    void Expire() {
      if (request_.line >= 0) {
        lines_[static_cast<std::size_t>(request_.line)].status =
            Status::timeout;
        return;
      }
      if (request_.op == remote::Op::reset) {
        FinishReset(Status::timeout);
        return;
      }
      Finish(request_.writes && request_.sent ? Status::uncertain
                                              : Status::timeout,
             0);
    }

    void FailAll(Status status) {
      if (staged_.load(std::memory_order_acquire) &&
          !delivering_.load(std::memory_order_acquire)) {
        if (i2c_op_ == remote::Op::reset) {
          FinishReset(status);
        } else {
          Finish(status, 0);
        }
      }
      sent_discover_ = false;
    }

    // Hands the I2C result to the relay; staging stays claimed until the
    // callback has run.
    void Finish(Status status, std::size_t completed) {
      result_ = {status, completed, i2c_actions_};
      if (status == Status::ok) {
        ++statistics_.completed;
      } else if (status == Status::timeout || status == Status::uncertain) {
        ++statistics_.timed_out;
      } else {
        ++statistics_.failed;
      }
      reset_result_.reset();
      delivering_.store(true, std::memory_order_release);
      ArmRelay();
    }

    void FinishReset(Status status) {
      result_ = {status, 0, {}};
      reset_result_ = hal::ResetResult{status};
      delivering_.store(true, std::memory_order_release);
      ArmRelay();
    }

    // Marked armed before arming, so a callback that fires at once cannot
    // be followed by a stale "armed" that blocks the next delivery.
    void ArmRelay() {
      if (!relay_ || relay_armed_.exchange(true, std::memory_order_acq_rel)) {
        return;
      }
      if (!relay_(relay_context_,
                  core::TimerCallback::bind<&RemoteBus::Deliver>(*this))) {
        relay_armed_.store(false, std::memory_order_release);  // next tick
      }
    }

    // Timer interrupt: deliver exactly once, then free the slot.
    void Deliver() {
      relay_armed_.store(false, std::memory_order_release);
      if (!delivering_.load(std::memory_order_acquire)) {
        return;
      }
      const auto callback = i2c_callback_;
      const auto reset_callback = reset_callback_;
      const auto result = result_;
      const auto reset = reset_result_;
      staged_.store(false, std::memory_order_relaxed);
      delivering_.store(false, std::memory_order_relaxed);
      staging_.store(false, std::memory_order_release);
      if (reset) {
        if (reset_callback) {
          reset_callback(*reset);
        }
      } else if (callback) {
        callback(result);
      }
    }

    // ----- pins
    // ---------------------------------------------------------------
    static RemoteBus& Self(void* owner) {
      return *static_cast<RemoteBus*>(owner);
    }

    static Status PinWrite(void* owner, std::size_t i, Level level) {
      if (i >= kLines) {
        return Status::invalid_argument;
      }
      auto& line = Self(owner).lines_[i];
      line.level = level;
      line.used = true;
      line.level_dirty = line.commanded == Direction::output;
      return Status::ok;
    }

    static Status PinDirection(void* owner, std::size_t i, Direction direction,
                               std::optional<Level> level) {
      if (i >= kLines || (direction == Direction::output && !level)) {
        return Status::invalid_argument;
      }
      auto& line = Self(owner).lines_[i];
      line.commanded = direction;
      if (level) {
        line.level = *level;
      }
      line.used = true;
      line.direction_dirty = true;
      return Status::ok;
    }

    static gpio::Sample PinRead(void* owner, std::size_t i) {
      if (i >= kLines) {
        return {Status::invalid_argument, std::nullopt};
      }
      auto& self = Self(owner);
      auto& line = self.lines_[i];
      line.used = true;
      gpio::Sample sample{line.status, std::nullopt};
      if (line.sampled) {
        const core::Time now = self.platform_.now();
        sample.last = gpio::Reading{
            *line.sampled, now > line.captured_at ? now - line.captured_at : 0};
      }
      return sample;
    }

    static std::optional<Direction> PinConfirmed(void* owner, std::size_t i) {
      return i < kLines ? Self(owner).lines_[i].confirmed : std::nullopt;
    }

    static bool PinPending(void* owner, std::size_t i) {
      if (i >= kLines) {
        return false;
      }
      const auto& self = Self(owner);
      const auto& line = self.lines_[i];
      return line.direction_dirty || line.level_dirty ||
             (self.request_.active &&
              self.request_.line == static_cast<int>(i) &&
              self.request_.op != remote::Op::gpio_read) ||
             line.confirmed != line.commanded;
    }

    static constexpr hal::i2c::Device::Operations kOperations{Start, Statistics,
                                                              Clear};
    static constexpr io::gpio::Pin::Operations kPinOperations{
        PinWrite, PinDirection, PinRead, PinConfirmed, PinPending};
    inline static constexpr std::array kProbeActions{hal::i2c::probe()};

    Platform& platform_;
    net::Datagram socket_;
    std::string_view server_name_;
    std::array<char, 16> name_{};
    std::optional<net::Endpoint> fixed_;
    std::uint32_t rate_hz_;
    std::array<hal::i2c::Address, N> devices_;
    Link machine_;
    net::Endpoint server_{};
    std::uint16_t session_ = 0, seq_ = 0;
    bool restarted_ = false, mismatch_ = false, sent_discover_ = false;
    core::Time next_discover_ = 0;
    std::size_t failures_ = 0, next_line_ = 0;
    Request request_;
    std::array<Line, kLines> lines_{};
    std::array<std::uint8_t, 1200> tx_{}, rx_{};
    // The staged I2C transaction, written by Stage() before `staged_`.
    std::atomic<bool> staging_{false}, staged_{false}, delivering_{false};
    remote::Op i2c_op_ = remote::Op::xfer;
    hal::i2c::Address i2c_address_{0x08};
    std::span<const Action> i2c_actions_;
    hal::i2c::Callback i2c_callback_;
    hal::Callback<hal::ResetResult> reset_callback_;
    bool i2c_writes_ = false;
    core::Time i2c_deadline_ = 0;
    hal::i2c::Result result_{};
    std::optional<hal::ResetResult> reset_result_;
    std::atomic<bool> relay_armed_{false};
    void* relay_context_ = nullptr;
    bool (*relay_)(void*, const core::TimerCallback&) = nullptr;
    bool leased_ = false;
    hal::Statistics statistics_{};
    RoundTrips round_trips_{};
  };


}  // namespace tasuki::io
