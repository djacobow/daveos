#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>

#include "core/foundation/types.hpp"
#include "hal/status.h"

namespace daveos::io::analog {


  // One finished conversion (or readback): the raw code and when it was
  // captured (monotonic microseconds). Conversion to volts uses the
  // channel's metadata (bits, signedness, full scale), which the signal
  // layer holds.
  struct Sample {
    hal::Status status = hal::Status::not_initialized;
    std::int32_t code = 0;
    core::Time captured_at = 0;
  };

  // A sampled analog input channel (design: analog::In), such as an
  // MCP3425's single channel.
  //
  // Admission: task context only. request() starts one conversion and
  //   returns ok, or busy while the channel's converter is in use.
  // Completion: result() is empty until the requested conversion finishes,
  //   then holds it until the next accepted request().
  // Lifetime: a copyable, non-owning handle; the provider outlives it.
  class In {
   public:
    struct Operations {
      hal::Status (*request)(void*, std::size_t);
      std::optional<Sample> (*result)(void*, std::size_t);
    };

    constexpr In() = default;

    constexpr In(void* owner, std::size_t index, const Operations* operations)
        : owner_(owner), index_(index), operations_(operations) {}

    hal::Status request() const {
      return operations_ ? operations_->request(owner_, index_)
                         : hal::Status::not_initialized;
    }

    std::optional<Sample> result() const {
      return operations_ ? operations_->result(owner_, index_) : std::nullopt;
    }

    explicit constexpr operator bool() const { return operations_ != nullptr; }

   private:
    void* owner_ = nullptr;
    std::size_t index_ = 0;
    const Operations* operations_ = nullptr;
  };

  // A deferred analog output channel (design: analog::Out), such as one of an
  // MCP4728's four DAC channels.
  //
  // Admission: task context only. write(code) records the requested code
  //   (0 to the channel's maximum, from its bits) and returns at once; the
  //   provider's tick sends it. pending() is true until hardware holds it.
  // Readback: readback() is the code last read back from the device, with
  //   its capture time, or empty before the first read.
  // Recovery: after a provider failure, the provider re-applies the last
  //   commanded code; it never picks one of its own. A channel never written
  //   stays at the device's power-on value.
  // Lifetime: a copyable, non-owning handle; the provider outlives it.
  class Out {
   public:
    struct Operations {
      hal::Status (*write)(void*, std::size_t, std::uint32_t);
      bool (*pending)(void*, std::size_t);
      std::optional<Sample> (*readback)(void*, std::size_t);
    };

    constexpr Out() = default;

    constexpr Out(void* owner, std::size_t index, const Operations* operations)
        : owner_(owner), index_(index), operations_(operations) {}

    hal::Status write(std::uint32_t code) const {
      return operations_ ? operations_->write(owner_, index_, code)
                         : hal::Status::not_initialized;
    }

    bool pending() const {
      return operations_ && operations_->pending(owner_, index_);
    }

    std::optional<Sample> readback() const {
      return operations_ ? operations_->readback(owner_, index_) : std::nullopt;
    }

    explicit constexpr operator bool() const { return operations_ != nullptr; }

   private:
    void* owner_ = nullptr;
    std::size_t index_ = 0;
    const Operations* operations_ = nullptr;
  };


}  // namespace daveos::io::analog
