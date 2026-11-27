#pragma once

// clang-format off
/* daveos-io-binding/1
# The lwIP stack over the Ethernet MAC: UDP sockets (net::UdpSockets below),
# one per attached consumer, bound to its port, and the `ip` port that TCP
# listeners (daveos/lwip-tcp) are created on. Needs the `net` feature; the
# network service module polls lwIP, and sockets bind once the interface has
# an address.
compatible: daveos/lwip
description: The lwIP Ethernet stack - UDP sockets and the base for TCP listeners.
driver:
  type: daveos::net::UdpSockets<$datagram.size>
  header: net/udp.h
  init: "{{$datagram.table}}"
properties:
  instance: {type: instance, required: true, description: The Ethernet MAC.}
provides:
  datagram:
    interface: datagram
    capabilities: {max_payload: 1472 bytes, broadcast: true}
  # Keep listeners equal to MEMP_NUM_TCP_PCB_LISTEN (lib/net/port/lwipopts.h);
  # tcp_server.cpp asserts it.
  ip: {interface: ip, capabilities: {listeners: 4}}
*/
// clang-format on

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

#include "datagram.h"

struct udp_pcb;
struct pbuf;

namespace daveos::net {


  // One lwIP UDP socket bound to a fixed port, with a bounded receive queue.
  // Task context only (the network service's poll context): lwIP delivers
  // datagrams from inside Service::poll(), and tick() binds the socket once
  // the default interface is up with an address, and closes it when the link
  // goes away. No heap: queued datagrams live in fixed slots; lwIP's own
  // pools carry transmissions.
  class UdpSocket {
   public:
    static constexpr std::size_t kSlots = 2, kPayload = 1280;

    UdpSocket() = default;
    ~UdpSocket();
    UdpSocket(const UdpSocket&) = delete;
    UdpSocket& operator=(const UdpSocket&) = delete;

    // Before the first tick only.
    void configure(std::uint16_t port) { port_ = port; }

    void tick();

    bool ready() const { return pcb_ != nullptr; }

    bool send(const Endpoint& to, std::span<const std::uint8_t> bytes);
    std::size_t receive(std::span<std::uint8_t> bytes, Endpoint& from);

    std::uint16_t port() const { return port_; }

    std::uint32_t dropped() const { return dropped_; }

   private:
    struct Slot {
      Endpoint from;
      std::size_t size = 0;
      std::array<std::uint8_t, kPayload> bytes{};
    };

    static void Received(void* self, udp_pcb*, pbuf* packet, const void* from,
                         std::uint16_t port);
    void Close();

    std::uint16_t port_ = 0;
    udp_pcb* pcb_ = nullptr;
    std::array<Slot, kSlots> slots_{};
    std::size_t head_ = 0, count_ = 0;
    std::uint32_t dropped_ = 0;
  };

  // N sockets as a generated provider of net::Datagram handles.
  template <std::size_t N>
  class UdpSockets {
   public:
    explicit UdpSockets(std::array<std::uint16_t, N> ports) {
      for (std::size_t i = 0; i < N; ++i) {
        sockets_[i].configure(ports[i]);
      }
    }

    template <std::size_t Index>
    static Datagram device(UdpSockets& owner) {
      static_assert(Index < N);
      return {&owner, Index, &kOperations};
    }

    void tick(std::uint64_t) {
      for (auto& socket : sockets_) {
        socket.tick();
      }
    }

   private:
    static UdpSocket& At(void* owner, std::size_t i) {
      return static_cast<UdpSockets*>(owner)->sockets_[i];
    }

    static constexpr Datagram::Operations kOperations{
        [](void* owner, std::size_t i) { return At(owner, i).ready(); },
        [](void* owner, std::size_t i, const Endpoint& to,
           std::span<const std::uint8_t> bytes) {
          return At(owner, i).send(to, bytes);
        },
        [](void* owner, std::size_t i, std::span<std::uint8_t> bytes,
           Endpoint& from) { return At(owner, i).receive(bytes, from); },
        [](void* owner, std::size_t i) { return At(owner, i).port(); }};

    std::array<UdpSocket, N> sockets_{};
  };


}  // namespace daveos::net
