# Background tasks

**Implemented 2026-11-30.** The [core API guide](../guides/core-api.md)
and specifications describe the public interface. This document records why
the scheduler gives background work a separate dispatch class. The first
users are buffered log delivery and the machine check.

## The problem

Before this change, each pass of `Scheduler::run()` in
`lib/core/schedule/scheduler.hpp` chose work in this order:

1. the earliest-due event or task;
2. when nothing is due, one queued log record;
3. when the log queue is empty too, ask every module whether it may sleep,
   then idle until the next task or timer deadline.

A normal task can fill idle time by rescheduling itself with zero delay. That has three costs:

- **It competes as normal work.** A chunk that is due "now" is chosen by due
  time against tasks with real deadlines.
- **It starves logging.** Logs go out only when nothing is due, and a task that
  always reschedules itself is always due.
- **It skews the statistics.** Its lateness and late starts mean nothing, but
  they are counted as if they did.

## The decision

### Two classes, set when a task is declared

A task is **normal** (the default) or **background**. The class belongs to the
task, not to a `schedule()` call, so it is part of the task's declaration:

```cpp
static constexpr auto tasks() {
  return std::array{TASUKI_TASK(Check, Step),
                    TASUKI_BACKGROUND(Check, Chunk)};
}
```

The descriptor records the class.
Scheduling a background task is unchanged: `schedule()`, `cancel()`, repeats,
and calls from interrupts.

### A scheduled time means "not before"

Both classes use the task slot's due time the same way: the time from which
the task may run. The scheduler never runs a task before it. What differs is
what happens after:

- A **normal** task runs as soon as it is eligible, the most overdue first.
- A **background** task runs only when it is eligible *and* nothing normal is
  due. After its time it may run at once, much later, or never.

A repeating background task uses its actual start as the origin for its next
interval. A 10 ms task first due at 10 ms that starts at 47 ms is next
eligible at 57 ms. Missed opportunities never accumulate. Explicit cancellation
or replacement during the callback takes precedence over the repeat.
Normal periodic tasks keep their existing catch-up behavior.

### Choosing work

Each top-level pass runs the earliest due normal task or event first.
Otherwise it visits eligible background sources in round-robin order.
Each background task has one place in registration order and the attached
logger has one place for its FIFO. A turn runs one callback or delivers
one record to subscribers, then normal tasks and events are checked again.
A source that becomes ready at the same timestamp as its peers gets a turn
even if the clock stands still. This requires only an availability check
from custom loggers.

When no source is ready, the CPU may sleep until the earliest future task
or timer deadline, including the eligibility time of a background task.
Ready work prevents sleep.

### Logging is a built-in background source

Writing logs out is background work, so logging moves from its own step into
the class. It stays inside the scheduler, not a task slot:

- `stop()` still flushes the queue before returning.
- Under sustained load, records are dropped and counted once the queue fills,
  as they effectively are today.
- Nothing changes for code that logs.

### No guarantee that background work runs

Sustained normal work can consume every dispatch. The application chooses
how long it can tolerate idle work waiting. The watchdog excludes background
tasks from its missed-period checks. The machine check still reports latched
faults to health. A trial image can confirm before the checker first runs
unless the application requires diagnostic coverage as a condition of confirmation.

Each background callback must bound its own work. Interrupts can still run,
and a callback can yield to an eligible normal task. Nested dispatch skips
background tasks, events and log delivery. A foreground caller waiting
through `yield()` must therefore have a foreground path to completion.

## Statistics

The task table marks background entries and labels execution duration and
dispatch delay separately. For background tasks, the maximum and mean wait
are measured from eligibility to actual start. The logger reports records
delivered, maximum queue wait, time spent delivering and drops when those
metrics are available.

A live snapshot supplies the sample time, task class, scheduling and
execution state, next eligibility and last actual start. A supervisor can
detect a task still waiting for its first turn, distinguish cancellation
from starvation and measure the current wait independently of completed-run
statistics. The machine check's counters separately show which tests advanced.

## Jobs

Long console listings (`help`, `io tree`) wrote every line from one command
callback. A listing longer than the 32-record log queue lost its tail, however
fast the console. An RTOS-based firmware we drew on solves this with a "sliced job": a slice
function plus context, a busy check, and a pump that calls the slice once per
pass of the RTOS task that started it, each slice stopping after a 20 ms budget
and draining the console synchronously after every row.

Tasuki keeps the shape (a job object owned by its caller, a step function,
`busy` on a second start) and drops what depended on RTOS tasks or blocking:

- The scheduler runs jobs itself, as one more background source, so there is
  no pump subscription, same-task check or run-it-all-now fallback, and a job
  needs no task slot (the command dispatcher, which is not a module, has one).
- A step's budget is log room, not time. It logs at most what the queue can
  take and reports `log_full`, so it never overflows the queue or waits for
  the console; the logger's own background turns drain it in between.
- There is no deferred/immediate build switch; jobs always run later.

"Job" and "step" replace "sliced job" and "slice": the unit is a resumable
piece of work, not a time slice.

## Alternatives considered

- **N priority levels.** Strict priority among normal tasks would undo what
  earliest-due-first gives them: a low-priority task's lateness could grow
  without bound while higher ones stay busy. Two classes solve the actual
  problem; a third can be added if a case appears.
- **A module `idle()` hook**, called when nothing is due. Simpler, but it cannot
  be scheduled, cancelled, named or measured, and every module with a hook
  would run on every idle pass.
- **Doing it in the application**, by asking the scheduler whether anything is
  due. Racy, and it duplicates the scheduler's choice.
- **Aging** (promoting a starved background task to normal after a declared
  wait). It guarantees a minimum rate, but it puts a policy in the scheduler
  that the application can apply better: the application knows what "too long"
  means for its check and what to do about it.

## The work

- Introduce the scheduling class, fair dispatch, diagnostics and watchdog rule.
- Cover delayed starts, cancellation/replacement, normal work posted during
  a background callback, round-robin ties, sleep deadlines, nested yield,
  shutdown flush, watchdog supervision and live statistics with fake-time tests.
- Move the machine check to a repeating background task with a 10 ms minimum
  start-to-start period. Storage and OTA stay in their current scheduling
  class. Storage initially schedules `Poll` immediately and spaces its
  continuations by 1 ms. Review dependency and timeout behavior separately
  before moving either service.

- **Before changing the table:** check the HIL tests for anything that matches
  the statistics output.
