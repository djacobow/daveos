#pragma once

// An in-memory UDP network for host tests: sockets on any number of
// simulated boards, each with its own IPv4 address, in one process.

// clang-format off
/* daveos-io-binding/1
compatible: test/loopback-udp
description: Host loopback datagram sockets on one simulated address.
driver:
  type: testing_remote::LoopbackUdp<$datagram.count>
  header: loopback.hpp
  init: "{\"$address\", {{$datagram.table}}}"
properties:
  address: {type: string, required: true}
  instance: {type: instance, required: true}
provides:
  datagram:
    interface: datagram
    capabilities: {max_payload: 1472 bytes, broadcast: true}
*/
// clang-format on

#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <span>
#include <string_view>
#include <vector>

#include "io/remote/client.hpp"
#include "net/datagram.h"

namespace testing_remote {

  namespace net = daveos::net;

  struct Packet {
    net::Endpoint from, to;
    std::vector<std::uint8_t> bytes;
  };

  struct Socket {
    net::Endpoint local;
    std::deque<Packet> queue;
    bool up = true;
  };

  // Every socket in the process. `filter` sees each datagram before delivery
  // and may drop it (return false) or let a test duplicate or record it.
  struct Network {
    std::vector<Socket*> sockets;
    std::function<bool(const Packet&)> filter;
    std::size_t sent = 0, dropped = 0;

    void deliver(const Packet& packet) {
      ++sent;
      if (filter && !filter(packet)) {
        ++dropped;
        return;
      }
      for (auto* socket : sockets) {
        const bool to_me = packet.to.address == socket->local.address ||
                           (packet.to.address == net::kBroadcast &&
                            packet.from.address != socket->local.address);
        if (socket->up && to_me && packet.to.port == socket->local.port &&
            socket->queue.size() < 4) {
          socket->queue.push_back(packet);
        }
      }
    }
  };

  inline Network network;

  template <std::size_t N>
  class LoopbackUdp {
   public:
    LoopbackUdp(std::string_view address, std::array<std::uint16_t, N> ports) {
      const auto endpoint = daveos::io::ParseEndpoint(address, 0);
      for (std::size_t i = 0; i < N; ++i) {
        sockets_[i].local = {
            endpoint ? endpoint->address : std::array<std::uint8_t, 4>{},
            ports[i]};
        network.sockets.push_back(&sockets_[i]);
      }
    }

    ~LoopbackUdp() {
      for (auto& socket : sockets_) {
        std::erase(network.sockets, &socket);
      }
    }

    LoopbackUdp(const LoopbackUdp&) = delete;
    LoopbackUdp& operator=(const LoopbackUdp&) = delete;

    template <std::size_t Index>
    static net::Datagram device(LoopbackUdp& owner) {
      return {&owner, Index, &kOperations};
    }

    // Simulated link loss on this board.
    void set_up(bool up) {
      for (auto& socket : sockets_) {
        socket.up = up;
        socket.queue.clear();
      }
    }

   private:
    static Socket& At(void* owner, std::size_t i) {
      return static_cast<LoopbackUdp*>(owner)->sockets_[i];
    }

    static constexpr net::Datagram::Operations kOperations{
        [](void* owner, std::size_t i) { return At(owner, i).up; },
        [](void* owner, std::size_t i, const net::Endpoint& to,
           std::span<const std::uint8_t> bytes) {
          auto& socket = At(owner, i);
          if (!socket.up) {
            return false;
          }
          network.deliver({socket.local, to, {bytes.begin(), bytes.end()}});
          return true;
        },
        [](void* owner, std::size_t i, std::span<std::uint8_t> bytes,
           net::Endpoint& from) -> std::size_t {
          auto& socket = At(owner, i);
          if (socket.queue.empty()) {
            return 0;
          }
          const auto packet = socket.queue.front();
          socket.queue.pop_front();
          if (packet.bytes.size() > bytes.size()) {
            return 0;
          }
          std::copy(packet.bytes.begin(), packet.bytes.end(), bytes.begin());
          from = packet.from;
          return packet.bytes.size();
        },
        [](void* owner, std::size_t i) { return At(owner, i).local.port; }};

    std::array<Socket, N> sockets_{};
  };

}  // namespace testing_remote
