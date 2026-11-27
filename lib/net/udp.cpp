#include "udp.h"

#include <algorithm>
#include <cstring>

#include "lwip/ip_addr.h"
#include "lwip/netif.h"
#include "lwip/pbuf.h"
#include "lwip/udp.h"

namespace daveos::net {


  namespace {
    bool InterfaceReady() {
      const netif* interface = netif_default;
      return interface && netif_is_up(interface) &&
             netif_is_link_up(interface) &&
             !ip4_addr_isany_val(*netif_ip4_addr(interface));
    }
  }  // namespace

  UdpSocket::~UdpSocket() { Close(); }

  void UdpSocket::Close() {
    if (pcb_) {
      udp_remove(pcb_);
      pcb_ = nullptr;
    }
    head_ = count_ = 0;
  }

  void UdpSocket::tick() {
    if (!InterfaceReady()) {
      Close();
      return;
    }
    if (pcb_) {
      return;
    }
    udp_pcb* pcb = udp_new_ip_type(IPADDR_TYPE_V4);
    if (!pcb) {
      return;
    }
    ip_set_option(pcb, SOF_BROADCAST);
    if (udp_bind(pcb, IP4_ADDR_ANY, port_) != ERR_OK) {
      udp_remove(pcb);
      return;
    }
    udp_recv(
        pcb,
        [](void* self, udp_pcb* socket, pbuf* packet, const ip_addr_t* from,
           u16_t port) { Received(self, socket, packet, from, port); },
        this);
    pcb_ = pcb;
  }

  void UdpSocket::Received(void* self, udp_pcb*, pbuf* packet, const void* from,
                           std::uint16_t port) {
    auto& socket = *static_cast<UdpSocket*>(self);
    const auto* address = static_cast<const ip_addr_t*>(from);
    if (socket.count_ == kSlots || packet->tot_len > kPayload) {
      ++socket.dropped_;
      pbuf_free(packet);
      return;
    }
    auto& slot = socket.slots_[(socket.head_ + socket.count_) % kSlots];
    slot.size =
        pbuf_copy_partial(packet, slot.bytes.data(), packet->tot_len, 0);
    const std::uint32_t value = ip4_addr_get_u32(ip_2_ip4(address));
    std::memcpy(slot.from.address.data(), &value, 4);  // network byte order
    slot.from.port = port;
    ++socket.count_;
    pbuf_free(packet);
  }

  bool UdpSocket::send(const Endpoint& to,
                       std::span<const std::uint8_t> bytes) {
    if (!pcb_ || bytes.size() > 0xffff) {
      return false;
    }
    pbuf* packet =
        pbuf_alloc(PBUF_TRANSPORT, static_cast<u16_t>(bytes.size()), PBUF_RAM);
    if (!packet) {
      return false;
    }
    std::memcpy(packet->payload, bytes.data(), bytes.size());
    ip_addr_t address;
    IP_ADDR4(&address, to.address[0], to.address[1], to.address[2],
             to.address[3]);
    const err_t result = udp_sendto(pcb_, packet, &address, to.port);
    pbuf_free(packet);
    return result == ERR_OK;
  }

  std::size_t UdpSocket::receive(std::span<std::uint8_t> bytes,
                                 Endpoint& from) {
    if (count_ == 0) {
      return 0;
    }
    auto& slot = slots_[head_];
    head_ = (head_ + 1) % kSlots;
    --count_;
    if (slot.size > bytes.size()) {
      ++dropped_;
      return 0;
    }
    std::copy_n(slot.bytes.begin(), slot.size, bytes.begin());
    from = slot.from;
    return slot.size;
  }


}  // namespace daveos::net
