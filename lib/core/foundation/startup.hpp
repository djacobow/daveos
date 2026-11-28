#pragma once

#include <utility>

namespace daveos::core {


  // A static object built when static constructors run, in zeroed storage,
  // instead of stored as an initialized image:
  //
  //   core::Static<gen::Io> io{platform};
  //
  // A composed object whose members have constexpr constructors is otherwise
  // constant-initialized: all of it, mostly zeros (buffers, counters), lands
  // in .data, costing that much flash and a copy at every boot. An aggregate
  // stays there even with a non-constant member, which is set at runtime on
  // top of the image. This wrapper's constructor is not constexpr, so the
  // whole object is dynamically initialized: it lives in .bss and only its
  // non-zero members are written. It is the T itself (a derived class, not a
  // reference to one), so its address and its members' addresses stay
  // constants that other static objects may hold. T is brace-initialized from
  // the arguments. Code that runs before static constructors, or another
  // file's static initialization, must not read it.
  template <typename T>
  struct Static : T {
    template <typename... Args>
    explicit Static(Args&&... args) : T{std::forward<Args>(args)...} {}
  };


}  // namespace daveos::core
