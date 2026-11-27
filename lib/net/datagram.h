#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace daveos::net {


  // An IPv4 UDP endpoint. 255.255.255.255 is the local broadcast.
  struct Endpoint {
    std::array<std::uint8_t, 4> address{};
    std::uint16_t port = 0;

    friend constexpr bool operator==(const Endpoint&,
                                     const Endpoint&) = default;
  };

  inline constexpr std::array<std::uint8_t, 4> kBroadcast{255, 255, 255, 255};

  // One bound datagram socket as a copyable, non-owning handle (design:
  // net::Datagram). This header has no lwIP dependency: providers (the lwIP
  // UDP sockets, a host loopback) implement the operations.
  //
  // Admission: task context only, the same context as the network service's
  //   poll(); nothing here is callable from interrupts.
  // ready(): bound and the link has an address; send() before that fails.
  // send(): copies the payload before returning, never waits, and returns
  //   false when the datagram cannot be queued (no buffer, no link).
  // receive(): copies the oldest queued datagram into `bytes` and returns its
  //   size, or 0 when none is queued. A datagram larger than `bytes` is
  //   dropped and reported as 0. Receive queues are bounded; overflow drops.
  // Lifetime: the provider outlives every handle.
  class Datagram {
   public:
    struct Operations {
      bool (*ready)(void*, std::size_t);
      bool (*send)(void*, std::size_t, const Endpoint&,
                   std::span<const std::uint8_t>);
      std::size_t (*receive)(void*, std::size_t, std::span<std::uint8_t>,
                             Endpoint&);
      std::uint16_t (*local_port)(void*, std::size_t);
    };

    constexpr Datagram() = default;

    constexpr Datagram(void* owner, std::size_t index,
                       const Operations* operations)
        : owner_(owner), index_(index), operations_(operations) {}

    bool ready() const {
      return operations_ && operations_->ready(owner_, index_);
    }

    bool send(const Endpoint& to, std::span<const std::uint8_t> bytes) const {
      return operations_ && operations_->send(owner_, index_, to, bytes);
    }

    std::size_t receive(std::span<std::uint8_t> bytes, Endpoint& from) const {
      return operations_ ? operations_->receive(owner_, index_, bytes, from)
                         : 0;
    }

    std::uint16_t local_port() const {
      return operations_ ? operations_->local_port(owner_, index_) : 0;
    }

    explicit constexpr operator bool() const { return operations_ != nullptr; }

   private:
    void* owner_ = nullptr;
    std::size_t index_ = 0;
    const Operations* operations_ = nullptr;
  };


}  // namespace daveos::net
