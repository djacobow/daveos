#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>

#include "core/enum/enum.h"
#include "core/foundation/types.hpp"
#include "hal/status.h"

namespace tasuki::io::gpio {


#define TASUKI_IO_LEVEL_VALUES(X) \
  X(low)                          \
  X(high)
  TASUKI_ENUM(Level, std::uint8_t, TASUKI_IO_LEVEL_VALUES)
#undef TASUKI_IO_LEVEL_VALUES

#define TASUKI_IO_DIRECTION_VALUES(X) \
  X(input)                            \
  X(output)
  TASUKI_ENUM(Direction, std::uint8_t, TASUKI_IO_DIRECTION_VALUES)
#undef TASUKI_IO_DIRECTION_VALUES

  // The last successful sample of a line. `age` is measured from capture to
  // the read() call, not from when anyone looked at it.
  struct Reading {
    Level level;
    core::Time age;  // microseconds
  };

  // A read: the most recent attempt's outcome plus the last good sample.
  // `last` is empty until the first successful sample (design decision D7),
  // so a never-read line has no level and no age.
  struct Sample {
    hal::Status status = hal::Status::not_initialized;
    std::optional<Reading> last;
  };

#define TASUKI_IO_MODE_VALUES(X) \
  X(input)                       \
  X(pull_up)                     \
  X(pull_down)                   \
  X(output)                      \
  X(open_drain)
  TASUKI_ENUM(Mode, std::uint8_t, TASUKI_IO_MODE_VALUES)
#undef TASUKI_IO_MODE_VALUES

  // An immediate line (design: gpio::Line), such as an MCU pin.
  //
  // set() and get() are single register accesses: callable from task or
  //   interrupt context, never waiting, safe against other lines on the same
  //   port. get() reads the pin, not the output latch, with no filtering.
  // configure() is task context only, while no transfer uses the line. To
  //   make a line an output without a glitch, set() its level first: the
  //   level is latched while the line is still an input.
  // A line belongs to exactly one consumer (IO checker check 7).
  // Lifetime: a copyable, non-owning handle.
  class Line {
   public:
    struct Operations {
      void (*set)(Level);
      Level (*get)();
      hal::Status (*configure)(Mode);
    };

    constexpr Line() = default;

    explicit constexpr Line(const Operations* operations)
        : operations_(operations) {}

    void set(Level level) const {
      if (operations_) {
        operations_->set(level);
      }
    }

    Level get() const { return operations_ ? operations_->get() : Level::low; }

    hal::Status configure(Mode mode) const {
      return operations_ ? operations_->configure(mode)
                         : hal::Status::not_initialized;
    }

    explicit constexpr operator bool() const { return operations_ != nullptr; }

   private:
    const Operations* operations_ = nullptr;
  };

  // A deferred line (design: gpio::Pin), such as an I2C expander pin. Each
  // access may be a bus transaction, so writes and direction changes are
  // requests that the provider's tick flushes; pending() reports requests
  // not yet confirmed by hardware.
  //
  // Admission: task context only. write() and set_direction() record the
  //   request and return at once (ok, or invalid_argument/not_initialized).
  //   Switching to output requires the level to drive: there is no default.
  // Ordering: the provider commits the output level before enabling the
  //   driver, and disables the driver before releasing a line to input.
  // Recovery: after a provider failure, the provider re-applies the last
  //   commanded direction and level; it never picks a value of its own.
  // Lifetime: a copyable, non-owning handle; the provider outlives it.
  class Pin {
   public:
    struct Operations {
      hal::Status (*write)(void*, std::size_t, Level);
      hal::Status (*set_direction)(void*, std::size_t, Direction,
                                   std::optional<Level>);
      Sample (*read)(void*, std::size_t);
      std::optional<Direction> (*direction)(void*, std::size_t);
      bool (*pending)(void*, std::size_t);
    };

    constexpr Pin() = default;

    constexpr Pin(void* owner, std::size_t index, const Operations* operations)
        : owner_(owner), index_(index), operations_(operations) {}

    hal::Status write(Level level) const {
      return operations_ ? operations_->write(owner_, index_, level)
                         : hal::Status::not_initialized;
    }

    hal::Status set_direction(Direction direction,
                              std::optional<Level> level = std::nullopt) const {
      return operations_
                 ? operations_->set_direction(owner_, index_, direction, level)
                 : hal::Status::not_initialized;
    }

    Sample read() const {
      return operations_ ? operations_->read(owner_, index_) : Sample{};
    }

    // Confirmed direction, or empty before the provider has configured it.
    std::optional<Direction> direction() const {
      return operations_ ? operations_->direction(owner_, index_)
                         : std::nullopt;
    }

    bool pending() const {
      return operations_ && operations_->pending(owner_, index_);
    }

    explicit constexpr operator bool() const { return operations_ != nullptr; }

   private:
    void* owner_ = nullptr;
    std::size_t index_ = 0;
    const Operations* operations_ = nullptr;
  };


}  // namespace tasuki::io::gpio
