# Cooperative task yielding

Use `scheduler().yield()` when a scheduled task must wait for an operation
and another task can use the time. For example, the [FatFs worker](storage.md)
can let a timer task run while an SD transfer completes.

```mermaid
sequenceDiagram
    participant A as Storage task
    participant S as Scheduler
    participant B as Timer task
    A->>S: yield()
    S->>B: Run due callback
    B-->>S: Return
    S-->>A: Resume storage task
```

## Context and results

Check the [yield result and depth limit](../../PROJECT.md#core-006).
When you see `invalid_context`, trace the caller back to the callback that
started it. A command can run inside a scheduled console task and still be
in command-handler context.

## Resource ownership and waiting

Never wait in a nested callback for a resource held by a suspended ancestor:
the ancestor cannot resume to release it. For example, a filesystem service
may hold exclusive ownership while its disk adapter yields; another task's
filesystem request must return `busy` or queue work for later. There is no
automatic lock-cycle detection. The same rule applies to dependency cycles
between tasks without explicit locks.

A wait loop must handle yield results and the operation's own timeout. Even
when stop is requested, the caller must keep borrowed buffers alive until its
asynchronous operation completes or has safely stopped accessing them. The
scheduler waits for all nested callbacks to return before quiescing timers
and discarding pending work. Yield does not drain events/logs, so long waits
can accumulate those queues.

With a fake platform, a test must explicitly advance time or inject completion
while such a loop runs; repeated empty yields do not advance to a timer. A
real-time platform's interrupt-driven transfer/timer can complete independently.

## Statistics

Read self and nested durations together to see where a long callback spent its
time. Give watchdog progress checks enough time for the whole operation.
The [scheduler contract](../../PROJECT.md#core-006) defines
when an iteration counts as complete.

## Waiting for buffer release

`lib/core/schedule/wait.hpp` provides `core::wait_for_release(ready, pump, now, timeout)`.
The callables are borrowed and allocation-free; `now()` returns monotonic
microseconds and the timeout is an exactly representable chrono duration.
For example, after an asynchronous operation has accepted borrowed buffers:

```cpp
auto waited = core::wait_for_release(
    [&] { return completion.ready(); },
    [&] { return scheduler().yield(); },
    [&] { return platform.now(); }, 250ms);
// Buffers are now released, even if waited reports timeout or not_running.
// Inspect completion.result() separately for the actual operation outcome.
```

Keep the buffers alive until the call returns. The [buffer-release contract](../../PROJECT.md#core-007)
explains what happens after a deadline or a stop request. In fake-time tests,
advance time or inject completion in the pump so the operation can finish.
