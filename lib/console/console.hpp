#pragma once

// clang-format off
/* tasuki-io-binding/1
# A console over up to four byte-stream ports (console::Console below). The
# application builds it from the generated <node>_ports handles (only the
# connected ports, in port order); the node reserves the ports, so no other
# consumer can take them.
compatible: tasuki/console
description: One console (commands and logs) over any subset of byte-stream ports.
handles: true
consumes:
  port0: {interface: stream, optional: true, without: [port0], requires: {max_write: 512 bytes}}
  port1: {interface: stream, optional: true, without: [port1], requires: {max_write: 512 bytes}}
  port2: {interface: stream, optional: true, without: [port2], requires: {max_write: 512 bytes}}
  port3: {interface: stream, optional: true, without: [port3], requires: {max_write: 512 bytes}}
*/
// clang-format on

#include <array>
#include <utility>

#include "core/logging/log_format.hpp"
#include "io/stream.hpp"
#include "module.hpp"

namespace tasuki::console {

  // The console behavior over any subset of byte-stream ports (UART, USB
  // CDC, TCP, ...; docs/spec/io.md "Byte streams"), without the module:
  // Console below, and standalone consoles that own their port, wrap it.
  //
  // Every log line goes to every connected port, written atomically. Each
  // port has its own line collection and, where the far end is a terminal
  // (Port::echo), its own echo of the line being typed, kept below
  // asynchronous log output. A port whose session changes (a TCP or USB
  // connection, a link reset) starts with an empty line. Input is polled
  // round robin, at most one complete line per call, and at most 256 bytes
  // per port per call. Task context only.
  template <typename Platform, std::size_t N>
  class PortSet {
   public:
    PortSet(Platform& platform, const std::array<io::stream::Port, N>& ports)
        : ports_(Make(platform, ports, std::make_index_sequence<N>{})) {}

    PortSet(const PortSet&) = delete;
    PortSet& operator=(const PortSet&) = delete;

    bool poll_line(Line& line) {
      if constexpr (N == 0) {
        return false;
      }
      for (std::size_t n = 0; n < N; ++n) {
        const std::size_t index = next_ + n < N ? next_ + n : next_ + n - N;
        if (Poll(ports_[index], line)) {
          next_ = index + 1 == N ? 0 : index + 1;
          return true;
        }
      }
      return false;
    }

    void output(const core::LogRecord& record) {
      core::LogPrefix prefix(record);
      const core::LogLocation location(record);
      const std::array<std::string_view, 4> pieces{
          prefix.view(), record.message,
          locations_ ? location.view() : std::string_view{}, "\r\n"};
      for (auto& state : ports_) {
        if (!Connected(state)) {
          continue;
        }
        if (state.port.echo()) {
          state.display.before_log();
        }
        (void)state.port.write(pieces);
        if (state.port.echo()) {
          state.display.after_log();
        }
      }
    }

    // Whether every connected port has room for this whole record now (the
    // log subscriber's ready check). Unconnected and lossy ports never hold
    // logs back.
    bool ready(const core::LogRecord& record) {
      core::LogPrefix prefix(record);
      const core::LogLocation location(record);
      const std::size_t size = prefix.view().size() + record.message.size() +
                               (locations_ ? location.view().size() : 0) + 2;
      for (auto& state : ports_) {
        if (state.port.session() == 0 || state.port.lossy()) {
          continue;
        }
        const std::size_t erase =
            state.port.echo() ? state.display.before_log_size() : 0;
        if (!state.port.room_for(erase + size)) {
          return false;
        }
      }
      return true;
    }

    // Show records' source locations after the message (on by default).
    void locations(bool show) { locations_ = show; }

    std::uint32_t take_dropped() {
      std::uint32_t dropped = 0;
      for (auto& state : ports_) {
        dropped += state.input.take_dropped();
      }
      return dropped;
    }

    template <typename Event>
    void log_statistics(
        [[maybe_unused]] core::SchedulerInterface<Event>& scheduler) {
      for (std::size_t index = 0; index < N; ++index) {
        [[maybe_unused]] const auto c = ports_[index].port.counters();
        TASUKI_LOG(scheduler, core::Level::info,
                   "console port{}: rx {} tx {} bytes, {}"
                   " dropped input bytes, {} dropped writes, {}"
                   " line errors",
                   static_cast<unsigned>(index), c.rx_bytes, c.tx_bytes,
                   c.rx_dropped, c.tx_dropped, c.line_errors);
      }
    }

   private:
    struct PortState {
      PortState(Platform&, io::stream::Port handle)
          : port(handle),
            display(this, [](void* context, std::string_view text) {
              (void)static_cast<PortState*>(context)->port.write(text);
            }) {}

      PortState(const PortState&) = delete;
      PortState& operator=(const PortState&) = delete;

      io::stream::Port port;
      Input input;
      LineDisplay display;
      std::uint32_t session = 0, line_errors = 0;
    };

    template <std::size_t... I>
    static std::array<PortState, N> Make(
        Platform& platform, const std::array<io::stream::Port, N>& ports,
        std::index_sequence<I...>) {
      return {PortState{platform, ports[I]}...};
    }

    // Tracks the port's session; false while nothing is connected.
    static bool Connected(PortState& state) {
      const auto session = state.port.session();
      if (session != state.session) {
        state.session = session;
        state.input.reset();
        state.display.reset();
        state.line_errors = state.port.counters().line_errors;
      }
      return session != 0;
    }

    static bool Poll(PortState& state, Line& line) {
      if (!Connected(state)) {
        return false;
      }
      // A receive error on the port discards the line being typed.
      const auto errors = state.port.counters().line_errors;
      if (errors != state.line_errors) {
        state.line_errors = errors;
        state.input.error();
      }
      std::size_t budget = 256;
      while (budget) {
        const auto bytes = state.port.peek();
        if (bytes.empty()) {
          break;
        }
        const auto consumed = state.input.consume(
            bytes.first(bytes.size() < budget ? bytes.size() : budget), line);
        state.port.consume(consumed.bytes);
        budget -= consumed.bytes;
        if (consumed.complete) {
          if (state.port.echo()) {
            state.display.clear();
          }
          return true;
        }
        if (consumed.bytes == 0) {
          break;
        }
      }
      if (state.port.echo()) {
        state.display.show(state.input.preview());
      }
      return false;
    }

    std::array<PortState, N> ports_;
    bool locations_ = true;
    std::size_t next_ = 0;
  };

  // One console module (a command source and log subscriber) over any
  // subset of byte-stream ports. The ports' providers own the hardware and
  // outlive this module; stop() touches nothing.
  template <typename Event, typename Platform, std::size_t N>
  class Console final : public Module<Console<Event, Platform, N>, Event> {
    using Base = Module<Console<Event, Platform, N>, Event>;

   public:
    Console(Platform& platform, const std::array<io::stream::Port, N>& ports,
            const char* name = nullptr)
        : Base(name), ports_(platform, ports) {}

    // "terminal": an application's own command module may be "console".
    static constexpr const char* name() { return "terminal"; }

    bool poll_line(Line& line) { return ports_.poll_line(line); }

    void output(const core::LogRecord& record) { ports_.output(record); }

    bool ready(const core::LogRecord& record) { return ports_.ready(record); }

    // Show where warnings and errors were logged (" (file.cpp:123)" after the
    // message); on by default.
    void locations(bool show) { ports_.locations(show); }

    std::uint32_t take_dropped() { return ports_.take_dropped(); }

    void stop() {}

    void log_statistics(core::SchedulerInterface<Event>& scheduler) {
      ports_.log_statistics(scheduler);
    }

   private:
    PortSet<Platform, N> ports_;
  };


}  // namespace tasuki::console
