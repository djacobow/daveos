# Tasuki: concept and core facilities

Part of the [specifications](docs/spec/README.md), which lists them all and how
they relate to the design documents.

## Contents

- [Purpose](#purpose)
- [Language and Tools](#language-and-tools)
- [Namespaces](#namespaces)
- [Design](#design)
- [Tasuki timers](#tasuki-timers)
- [Queues](#queues)
- [Events](#events)
- [Logging](#logging)
- [Command System](#command-system)
- [Application convenience APIs](#application-convenience-apis)
- [Application composition and periodic tasks](#application-composition-and-periodic-tasks)
- [State-machine structure](#state-machine-structure)
- [Style](#style)
- [Source organization](#source-organization)
- [Implementation review checklist](#implementation-review-checklist)

## Purpose

Build a simple, non-preemptive task scheduler suitable for embedded projects.

The shared embedded console runs on NUCLEO-H563ZI and NUCLEO-H755ZI-Q, with
LED/button commands, UART and USB CDC console ports, and optional lwIP Ethernet/TCP.
Host and fake-time examples exercise the same scheduler independently of hardware.
Longer-term applications may include multiple UARTs, CAN buses, and additional
network listeners beyond the current single-client TCP console.

## Language and Tools

* Implement in C++20.
* No exceptions.
* No dynamic memory allocation in the core or embedded code, except allocation
  from fixed preallocated pools inside optional networking; no runtime heap.
* The basic host platform should avoid allocation where practical, but may allocate
  when necessary. Test infrastructure may allocate freely.
* Standard library facilities are allowed subject to these allocation rules.
* Use `constexpr` where possible.
* Prefer CRTP and static dispatch to virtual methods for modules and platforms.

## Namespaces

| Namespace | Contents |
| --- | --- |
| `tasuki::core` | Scheduler, module interface, task descriptors, events, timers, queues, optional logging, command descriptors and dispatch, name matching, status enums, and the platform contract. |
| `tasuki::hal` | Portable SPI/I2C HAL shared status and helpers; see the [HAL specification](docs/spec/platforms.md#spi-and-i2c-hal). |
| `tasuki::hal::spi` / `tasuki::hal::i2c` | Portable bus interfaces, transaction actions, and configuration contracts. |
| `tasuki::platform::host` | Real-time host platform and simulated interrupts. |
| `tasuki::platform::stm32h5` | STM32H5 platform implementation. |
| `tasuki::platform::stm32h7` | STM32H7 platform implementation (H755 M7). |
| `tasuki::platform::fake` | Fake clock, timer, and sleep implementation. |
| `tasuki::console` | Shared line collection, display, buffered output, CRTP console module, and the byte-stream `Console`/`PortSet`. |
| `tasuki::storage` / `tasuki::storage::sd` | Optional FatFs volume (read-only by default), filesystem module, and the SPI SD initializer, transport and card session; see [storage](docs/guides/storage.md). |
| `tasuki::watchdog` | Watchdog controller, trial-image confirmation and the `HealthModule` scheduler module; see [services](docs/spec/services.md#watchdog-and-application-health). |
| `tasuki::net` | Optional standalone lwIP service, TCP server and byte stream, UDP datagrams, and thin module adapter. |
| `tasuki::net::stm32` | Shared H5/H7 Ethernet driver and board network configuration. |
| `tasuki::io` | IO runtime module for generated provider aggregates, byte streams (`io::stream`) and signals; see [IO descriptions](docs/spec/io.md). |

The core platform contract belongs in `tasuki::core`; concrete implementations
belong under `tasuki::platform`. Application modules and event payload types use
application-owned namespaces.

## Design

Tasuki has a hardware-independent core with platform support injected at
construction. The core depends only on permitted C++ standard library facilities.
Platform implementations may depend on an OS or other libraries. The injected
[platform contract](docs/spec/platforms.md#platform-interface) defines the boundary.

The core provides a scheduler with one or more modules, an optional logging
service, and an independent command dispatcher. Applications may use logging,
commands, both, or neither.

### Execution model

Module callbacks run to completion; the scheduler does not preempt them.
Long-running tasks should split work across callbacks using state machines.
A task call chain may instead call `scheduler().yield()` to run at most one
other due normal task on the same stack, then return. This is nested execution, not
preemption or independently suspended tasks. See [task yielding](docs/guides/yield.md)
for context checks, nesting limits, return values and dependency restrictions.

Interrupt handlers may post events and schedule tasks. These operations hand work
off to the scheduler; they do not execute module callbacks in interrupt context.
Scheduled callbacks and event callbacks execute in the scheduler's execution context.
Shared scheduler state is protected by short platform-provided critical sections.

### Module

A module is a class with zero or more schedulable member functions. Modules may
provide commands, handle events, or participate in initialization without declaring
any tasks. The default task and command descriptor arrays are empty.

A module also has:

* A nonempty `static constexpr const char* name()` accessor: the default name for
  the type's instances. An instance may be given its own name at construction.
* A `can_sleep()` callback that indicates whether the module permits system sleep.
* Optional typed event handlers declared by `events()`, or a custom
  `on_event(const Event&)` visitor.
* An `init(InitStage stage)` callback used at startup.
* A reference or pointer to the module-facing scheduler interface.

Each module may override `tasks()` to expose a constexpr array of task descriptors
and `commands()` to expose command descriptors (see [Command System](#command-system)).
Each task descriptor pairs a human-readable string name with its schedulable member
function and declares its class, normal or background (see
[Dispatch ordering](#dispatch-ordering)). The array defines the task callbacks and their names; its size provides
the task count without a separate count accessor. Statistics tables identify tasks
by module name and task name.
Module instance names must be nonempty and unique ignoring ASCII case within a
scheduler, checked at `init()` (see [Command System](#command-system) for default
and instance names). Task names must be unique within their module; different
modules may use the same task names.

### Module initialization

The public module API defines `enum class InitStage` with values `stage1` and
`stage2`. During successful startup, each module's `init(InitStage stage)` callback
is called once per stage. All modules complete `stage1` before any receives `stage2`.

* `stage1`: independent initialization, including preparing handles that other
  modules may need.
* `stage2`: initialization that requires handles from other modules.

Module initialization callbacks return the common scheduler status enum, including
success and a general initialization-failed value. Modules log application-specific
failure details separately. Initialization stops at the first failure; remaining
initialization callbacks are not invoked.

The application wires references and handles between modules. The scheduler does
not provide module lookup or dependency resolution.

### Scheduler

The scheduler registers its modules and receives the platform at construction.
The application may also attach its logger by reference. Use
`make_scheduler<Event, Events, Timers>(platform, modules)` without a logger, or
pass the logger as the third argument. Event and timer capacities default to
32 and 16; log capacities belong to the logger.
The application constructs and owns the module instances, passing their pointers
in a typed `ModuleList`, for example `ModuleList{&fooMod, &barMod, &bazMod}`.
The list preserves each module's concrete type so module counts and task descriptor
array sizes can be derived at compile time. It holds pointers rather than owning
the modules; module instances must remain alive for the scheduler's lifetime.

Modules use the CRTP base `Module<Derived, Event>`. Platforms similarly use a
CRTP base and are statically bound to the concrete scheduler.

The scheduler provides `SchedulerInterface<Event>`, a small module-facing
interface parameterized only by the application's event variant. It exposes
scheduling and cancellation, event posting,
timers, and logging without exposing the concrete scheduler's module-list types or
storage capacities. Modules depend on this interface rather than the full scheduler
template specialization, so they can be reused across scheduler configurations.
This interface is an allocation-free reference with a function-pointer operation
table, not a virtual base. Heterogeneous task and subscriber callbacks likewise
use stored function pointers where indirect dispatch is required.

Constructors store references and static metadata without accessing prerequisites
or initializing other objects. During `init()`, after validation and before any
`stage1` callback, the scheduler binds this interface into every module. Module
constructors must not access it. All modules complete `stage1` before any module
enters `stage2`; independent setup belongs in stage1, and setup that uses another
module's initialized state belongs in stage2.

Its operations are:

* `init()`: perform both module initialization stages.
* `run()`: initialize if needed, then dispatch work until stopped or startup fails.
* `schedule(...)`: set a callback's delay/interval and one-shot/repeat mode.
* `cancel(...)`: remove the schedule for a module instance and member function.
* `stop()`: request exit from `run()` where stopping is supported.

### Scheduler lifecycle

The application may call scheduler `init()` explicitly. The scheduler tracks
initialization state, and `run()` calls `init()` automatically only if initialization
has not yet been attempted. Both initialization stages finish before scheduled tasks or
events are dispatched. Modules may schedule tasks and post events during
initialization; dispatch waits until initialization completes.
Calling scheduler `init()` again after initialization completes returns an error
without invoking module initialization callbacks or changing scheduler state.
If a module initialization callback fails, scheduler `init()` flushes buffered
logs to subscribers before returning that error. This failure-path flush runs
without dispatching scheduled tasks or events, even if they are already due.
If initialization fails during `run()`, `run()` returns the error without starting
normal task or event dispatch.
Initialization failure is terminal for that scheduler instance. Subsequent `init()`
or `run()` calls return an error without retrying initialization or dispatching work.
Discard pending task schedules and queued events on initialization failure; none
of that work is dispatched. Buffered logs still follow the failure-path flush rule.
`initialization_failure()` retains the first status, module name, and stage even
without logging; a null module denotes registration validation, where stage is
irrelevant. With logging enabled, the scheduler attempts to enqueue an error
summary before flushing; delivery still depends on functioning subscribers and
buffer/filter limits. The STM32 application retains platform/run status and the
failure snapshot for debugger inspection before halting. Lifecycle init/run and
new checked convenience operations are `[[nodiscard]]`.

The host supports stopping so tests can return from `run()`. A stop request does
not interrupt an executing callback; an in-progress event broadcast completes
before `run()` returns. Embedded targets may treat `stop()` as a no-op and run
indefinitely.

Calling `stop()` before `run()` returns `not_running` without changing state or
preventing a subsequent run.
`run()` is single-use per scheduler instance on every platform. A stopped scheduler
cannot be restarted: another `run()` call returns an error without restarting
dispatch or initialization.

On host shutdown, disarm the platform timer and discard pending Tasuki timers,
including the scheduler's reserved timer. Complete any timer callback already in
progress and prevent further timer callbacks before returning from `run()`.
Flush buffered logs to subscribers after timer shutdown and before `run()` returns,
without dispatching further tasks or events.
Control returns to the application with Tasuki execution stopped; this does not
undo application state changes made while it ran.

### Task scheduling

A schedule is identified by the module instance and member function. Scheduling
that same function on the same module again replaces its existing schedule,
including its timing and one-shot/repeat setting. It does not create an independent
schedule. Different functions on a module, or the same function on different module
instances, have independent schedules.

Before normal dispatch starts, scheduling requests retain their requested delays.
This includes requests from interrupt handlers during initialization.
When `run()` starts normal dispatch after successful initialization, those delays
are measured from that common start time. Initialization time and any wait between
explicit `init()` and `run()` do not create task lateness or overdue iterations.

Once normal dispatch has started, scheduling delays are measured from when
`schedule()` is called, including calls from task callbacks and interrupt handlers.
A zero delay is valid for a one-shot and makes the task immediately eligible for
scheduler dispatch; it does not invoke
the callback inline. Repeating schedules require a strictly positive interval;
requests with a zero repeat interval are rejected.
Repeating schedules use that same interval for the first execution delay and all
subsequent iterations. There is no separate initial-delay parameter.

Cancellation removes pending iterations of that schedule. A callback already
executing still runs to completion.
Cancelling a task with no active schedule returns an error without changing state.
Task cancellation from interrupt handlers is deliberately outside the initial API
scope because it is not needed for the initial applications. This does not restrict
the agreed interrupt support for task scheduling and replacement.

A task may reschedule or cancel itself during its callback. That explicit action
takes precedence over automatic repetition; callback completion must not restore
the previous schedule or overwrite the replacement.

If a normal task repeatedly takes too long, the scheduler continues running it on a
best-effort basis to keep up while recording the timing problems.
A missed deadline means that the iteration runs late; it is not skipped or combined
with another iteration. Repeating normal tasks retain their scheduled cadence: each next
due time advances from the previous scheduled due time by the repeat interval,
not from the actual completion time. Every overdue iteration remains due until run.
There is no catch-up cap or additional fairness policy. For example, ten overdue
iterations remain ten executions unless their schedule is explicitly replaced or
cancelled. Other tasks and events interleave according to their due times; they do
not wait for the entire backlog if their due times precede remaining iterations.
Sustained overload may keep later-due work waiting and prevent background tasks
and log delivery from running at all.

### Dispatch ordering

After a task callback returns or an event broadcast completes, the scheduler
selects the earliest due item across normal tasks and events. This also applies
when multiple task iterations are overdue.

Event delivery uses the event's posting time as its due time. Events and normal
task iterations follow the same earliest-due-time-first ordering.
Ordering is unspecified for equal due times, whether between tasks, between
events, or between a task and an event.
Once an event is selected, it is delivered to all recipient modules before the
scheduler selects another task iteration or event. Events posted during delivery
are queued for later dispatch.
The initial implementation visits recipients in module registration order, but
reception order is not guaranteed by the API. Modules must not depend on it.

A task descriptor declares its class, normal by default. A background task
becomes eligible at its scheduled time. Each time no normal task or event is
due, dispatch one eligible background source in round-robin order. Tasks get
one place each in registration order and a logger gets one place for its FIFO.
Resume after the last source served, including when eligible times are equal.
Recheck normal work after each turn. Subscriber delivery happens outside the
scheduler guard. Nested yield dispatches only eligible normal tasks.

A repeating background task becomes eligible one interval after its **actual
start**. The first eligibility uses the usual initial delay. Missed intervals
do not accumulate. Explicit replacements and cancellations win. Future
background deadlines participate in sleep like other deadlines. Under sustained
normal load a background task or log record can wait indefinitely.

### Jobs

A job (`core::Job`, `core/schedule/job.hpp`) is resumable task-context work that
does one bounded step per spare turn until it reports `done`: a long listing
printed as the log drains, for example. It needs no task slot. The job, its
context and state belong to whoever starts it (a module or the command
dispatcher); nothing is allocated, and it must outlive its activity.

- `scheduler().start(job)` makes it active and returns: `busy` while it is
  already active, `not_running` after stop, `invalid_context` from an interrupt.
  `cancel(job)` ends it (`not_found` if inactive); a step already running
  finishes. `job.active()` reports the state.
- The active jobs together take one place in the background rotation, round
  robin among them, and never run in nested `yield()`. A step runs with its
  job's module and name as logging context.
- Each step receives `JobTurn::log_room()`, how many records it can log without
  the queue dropping any, less a quarter of the queue kept free for other
  logging, such as a command's reply while a listing prints (unlimited without
  a buffering logger). It returns
  `done`, `more`, or `log_full`: more to do once the queue has room, with no turn
  until then. A step that reports `more` keeps the scheduler from idling.
- Cancelling and restarting a job during its own step restarts it; that step's
  result no longer applies. Stop and initialization failure discard every job.

### Task timing statistics

For each task (module instance and schedulable callback), track execution count,
late-start count, total and maximum wait (from the due time to the actual start,
which for a normal task is its start lateness), and minimum and maximum execution
duration. Retain total execution duration so average execution duration can be
provided from the total and execution count.

For normal tasks, every measured start time later than the scheduled due time
counts as late; there is no tolerance. Execution duration is measured from callback entry to
return using the platform's microsecond clock.

Provide an API to obtain a snapshot of per-task statistics and diagnostic
counters, and an explicit operation to reset them. Also provide a helper that logs
a readable table from a snapshot, identifying tasks by module and task name and
showing execution counts, late-start counts, maximum and average wait, and
minimum, maximum, and average execution duration, with background tasks marked
`(bg)`. With the built-in logger attached, the table adds a log row (delivered,
maximum wait, total delivery time and drops) labelled as counted since the
logger's own reset. Include event and timer overflow counters. Logging counters
(dropped and truncated messages) belong to the logger and have their own
snapshot/reset API. Background waits leave late-start counters at zero. A live
snapshot includes `now`, class, `scheduled`, `executing`, `last_start` and
`next_eligible`. `kForever` denotes no previous start or no current absolute
deadline (including before run). Resetting diagnostics preserves scheduling state
and the last start. For a pending task, compare the snapshot time with its
eligibility to measure starvation even before its first callback. The built-in
logger's counters also include delivered records, maximum wait from the record's
timestamp (its write call) to delivery, and total delivery time across
subscribers. These use the logger's own reset, including when delivery occurs
during shutdown.

### Error reporting

Define a common `enum class` for errors the scheduler can report or encounter.
Use explicit status returns rather than exceptions, with a success value for
operations that complete normally. Distinguish error conditions such as repeated
initialization, module initialization failure, invalid repeat interval, event
queue overflow, timer overflow, and `not_running`. The shared type is
`tasuki::core::Status`, declared with `Time` in `lib/core/foundation/types.hpp`;
commands use it too. Foundation headers (`types.hpp`, `duration.hpp`) depend on no
platform, scheduler or logging code, so state machines and injected drivers can use
them alone. `tests/consumers/` checks that boundary.
For scheduler operations, `not_running` reports unavailable execution, including
pre-run `stop()` and valid timer requests during init, or work submitted after
shutdown or terminal initialization failure.
An unbound command source or unconnected `CommandBinding` also uses `not_running`
to report unavailable dispatch. These are explicit failures, not silently
accepted operations.
Error counters retain aggregate diagnostics where specified; they do not replace
the operation's explicit failure result.

### Idle and sleep

When no normal task, event or background task is eligible and no logs await
delivery, the scheduler may sleep if the platform provides sleep support and every
module's `can_sleep()` returns true. The requested sleep duration is limited by the
earlier of the next scheduled task of either class (a background task's next
eligibility) and the next pending timer. If the platform actually remains asleep past a
timer's due time despite that bounded request, behavior is undefined; timer delivery
and recovery are not guaranteed. This covers a platform sleep overrun, not normal
timer dispatch. Plan sleep to end no later than the next timer due time rather
than relying on that timer to wake the part.
Interrupts can wake the scheduler early so it can re-evaluate pending work.
If sleep is unavailable or any module disallows it, the scheduler waits without
sleeping, remaining responsive to newly posted events and scheduling requests.
For a timed wait while awake, it uses a timer callback to signal when work is due.
Wait notification mechanics are internal to the platform; no separate public
`wait()`/`wake()` API is required. Awake waits respond to timer expiry and incoming
interrupts, while sleep follows the platform's timed and interrupt-wakeup contract.

If no tasks of either class or timers are pending, no events are pending, and no
logs await delivery, the scheduler sleeps indefinitely until a waking interrupt arrives,
provided the same sleep conditions are met. Otherwise, it continues waiting
without sleeping.

### Storage and capacity

Module registration storage and task schedule storage are sized at compile time from the
registered modules and their schedulable callbacks. Each module instance has one
schedule slot per schedulable callback, so scheduling a declared callback does not
exhaust task storage. Task counts are derived from the module task descriptor arrays.

Event queue capacity is a scheduler template parameter defaulting to 32 events.
The scheduler contains a fixed-size backing array sized by that parameter, with
no dynamic allocation.

If an event post exceeds available capacity, it returns an explicit failure to the
caller and increments an overflow counter. Already accepted events are preserved.
This applies to posts from both module callbacks and interrupt handlers. If the
interrupt handoff design introduces a bounded scheduling-request buffer, exhaustion
must likewise fail explicitly and be recorded.

## Tasuki timers

Tasuki provides multiple simultaneous logical timers over the single platform
timer. Each logical timer takes a delay and callback. The timer layer tracks
pending due times and arms the platform timer for the earliest one. When the
platform timer fires, the layer processes due timers, finds the next due time,
and rearms the platform timer. Adding an earlier timer must update that arm.

The public `TimerCallback` is a non-owning, allocation-free value accepting a
plain `void (*)()` function (including a noncapturing lambda), or an object and
compile-time selected `void` member callback with no arguments. Plain functions
retain function-pointer identity. Bound callbacks use object-plus-member identity;
binding through base/derived references is normalized to the declaring class.
Different objects can independently use the same member callback. The object must
outlive pending work and any already-executing callback. No owned callable or
arbitrary argument payload is introduced. Callback storage is three pointers.
`TimerCallback::bind<&Type::Function>(object)` creates an explicit bound callback;
the scheduler interface and module provide typed timer/cancellation helpers.

Tasuki timer requests require a strictly positive delay. A zero-delay request
returns an error without creating a timer or modifying an existing timer.

Timer requests with valid delay arguments made before the scheduler starts normal
dispatch return `not_running` and otherwise do nothing, including requests during initialization.
They do not reserve a slot, arm the platform timer, or carry forward into execution.
Applications needing timers
during initialization must arrange them outside the Tasuki timer API.
This intentionally differs from task scheduling: tasks may be registered for later
dispatch during startup, while Tasuki interrupt-time timers are a running-scheduler
facility and do not provide initialization-time timing services.

Requesting a timer for a callback that already has a pending timer replaces that
timer's due time rather than creating another timer. Applications needing separate
timers for the same underlying behavior on one object use distinct wrapper
functions; separate objects already have distinct callback identities.

Provide `cancel_timer(callback)` to remove the pending timer identified by that
callback and release its slot. Update the platform timer's arm if the earliest
pending timer changes. Cancellation does not interrupt a callback already executing.
If no pending timer matches the callback, cancellation returns an error without
changing timer state.
Timer cancellation is allowed from interrupt handlers, including another timer
callback, so interrupt-time timer activity can cancel pending timers directly.
This is separate from task cancellation, which remains outside the interrupt API.

A timer callback may rearm itself by requesting another timer. The expired timer's
slot is released before invoking its callback, making that slot available for
rearming even when all other application timer slots are occupied.

Scheduler timed waits share this single platform timer through the timer layer.
Tasuki timer callbacks execute in interrupt context (simulated interrupt context
on the host). A timer callback that needs task-context execution schedules a task
for later dispatch by the scheduler.
Application timer capacity is a template parameter defaulting to 16. Timer storage
is fixed, with one additional slot reserved for the scheduler's timed wait so
application timers cannot consume it. Pending timer due times limit scheduler
sleep duration as specified in the idle rules.
When all application timer slots are occupied, a request requiring an additional
slot returns an explicit failure and increments a timer-overflow counter.
Replacing an existing callback's pending timer reuses its slot. Existing timers are
preserved, and the scheduler's reserved slot remains unavailable to applications.

## Queues

Provide a templated queue class and a thread-safe templated queue class.
Provide `push()`, `pop()`, `peek()`, `clear()`, `size()`, `capacity()`, `empty()`,
and `full()`. `peek()` copies the front item without removing it and reports
failure when empty. `clear()` removes all queued items. Keep the API concise and
convenient, with explicit failure results where an operation can fail.

The thread-safe queue uses the platform mutex when it provides interrupt-safe,
nonblocking `try_lock()` and `unlock()` operations. If no suitable mutex is
available, it falls back to platform critical sections.
The queue must support nonblocking push and pop from interrupt handlers, returning
explicit failure when full (push), empty (pop), or unable to acquire the required
protection immediately. Failed operations leave the queue unchanged.
Each queue uses the same synchronization mechanism for interrupt and
non-interrupt callers. Interrupt operations fail immediately if the mutex is busy.
Operations accessing mutable queue state use the queue's synchronization mechanism.
Size and state queries are snapshots, not guarantees that a subsequent push or pop
will succeed.

## Events

Any module can post an application-defined `std::variant` event. Each alternative
is a payload type; empty structs represent notifications without data. Applications
without events use `core::NoEvent`, an alias for `std::variant<std::monostate>`.
It is the default for `Module<Derived>`, `make_scheduler(...)`, and
`make_application(...)`; event-using modules and factories still specify their variant. The variant type is a
scheduler and module template parameter. Enum-only event types are no longer
supported.

`post(const Event&, void* sender = nullptr)` copies the variant into a fixed queue
slot. `post(payload, sender)` accepts an exact alternative type and constructs the
variant for the caller; unrelated implicit conversions are rejected. Alternatives
must be unique, trivially copyable, nonthrowing default/copy constructible and copy
assignable; the variant must also be trivially copyable. Payloads should own small,
allocation-free data. Pointers or views do not transfer ownership: their referenced
storage must independently remain valid through delivery. Each queue slot reserves
space for the largest alternative plus variant and delivery metadata.

Modules may return a constexpr tuple from `events()` containing
`TASUKI_EVENT(Module, Handler)` descriptors. Each handler has the signature
`void Handler(const Payload&)`; const and noexcept members are also supported.
The payload is inferred from the member function. Registration rejects mismatched
module owners, payloads absent from the variant, duplicate handlers for a payload,
invalid signatures, and empty handler names at compile time. Unregistered
alternatives are ignored. Logs use the receiving module name and C++ handler name.
Alternatively, a module may define `on_event(const Event&)` and use `std::visit`
itself; its log context is `module.on_event`. A module cannot combine that override
with nonempty `events()` registration. Callback references are valid only during
the callback and must not be retained.

Posting remains interrupt-safe and can identify a sender module. Known senders
are excluded from delivery; unidentified posts go to every module. Sender identity
is internal metadata. Reception order across modules is unspecified. Delivery of
one event completes before the next event is dispatched, including when a handler
posts another event or requests stop. Queue overflow returns `full` and records
the failure without changing accepted events. Existing task/event timing and
initialization rules are unchanged.

## Logging

Logging is accessible to all modules through an optional service.

### Ownership and optional builds

Logging is an application-owned optional service, independent of commands and
outside `ModuleList`. Construct the logger before the scheduler and pass it by
reference when attaching it; it and its subscribers must outlive the scheduler.
`make_logger<Records, MessageBytes>(platform, subscribers)` deduces the platform
and subscriber types. The logger and scheduler must use the same platform.
Different platform types are rejected at compile time; different instances of the same type make scheduler `init()` return
`Status::invalid_argument` before any module initialization callback. This failure
is terminal and follows the normal initialization-failure cleanup and log flush.
There is no platform check when logging is compiled out.
The scheduler owns no logging buffers, subscriber storage, filtering state, or
logging counters. Logger construction makes logging available before module
initialization. Calls through `scheduler().log(...)` remain forwarding conveniences.

A build-wide Meson boolean `logging`, enabled by default, controls logging support.
With logging disabled, severity macros return `Status::ok` without evaluating
any arguments, and logging buffers, formatting, and scheduler logging hooks are
omitted. Direct log calls become successful no-ops but still evaluate arguments
according to normal C++ function-call rules. With logging enabled but no logger
attached, log calls also return `Status::ok` and discard output. Commands and
logging support all four combinations independently.

The logger owns its severity threshold (`minimum()`), diagnostic snapshot
(`counters()`), and counter reset (`reset()`).
Scheduler snapshots and resets cover only task, event, and timer statistics;
the scheduler's table helper uses the optional logging API. A scheduler without
an attached logger has no log-draining work. An attached logger is a background
source: it delivers one record in its turn, after which the scheduler checks due
normal tasks/events again. Its turn comes only when the oldest record is ready:
every subscriber with a ready check (`Subscriber::ready`) can take it whole now.
A record nobody is ready for stays queued, so a full queue is the one place
records are dropped; ready checks run outside the scheduler guard. A record
queued during a pass prevents sleep; records held for a subscriber wait like
any other work, and the subscriber notifies the platform when room appears
(the console's ports do, on transfer completion). See
[byte streams](docs/spec/io.md#byte-streams) for the console's rule. Successful enqueue, including from interrupt
context, notifies the platform so idle delivery cannot be stranded by a race with
sleep entry. Initialization failure and shutdown flush remaining records.

### Record and delivery contract

- Initially use printf-style formatting during the logging call, capturing argument
  values into fixed message storage before returning, including in interrupt context.
  Formatting must obey the allocation and interrupt-safety requirements.
- Logging is implicitly line-oriented: format strings need no trailing newline.
  Output subscribers append the newline automatically when emitting each record.
- A MISRA-friendly alternative formatting interface is a future enhancement,
  outside the initial implementation scope.
- Levels: `debug`, `info`, `warning`, `error`, and `fatal`.
- a configurable minimum severity filters out lower-severity messages before
  they enter the log buffer; it defaults to `info` and can be changed at runtime
- `fatal` is only a logging severity in the initial version; it does not
  automatically halt, reset, or stop the scheduler
- Without subscribers, messages are discarded. A host subscriber could print to
  standard output; an embedded subscriber could write to a UART.
- Subscribers are supplied in a list at logger construction time and are available for
  initialization diagnostics. Fixed subscriber storage is sized at compile time
  from that list; no separate subscriber-capacity setting is needed.
- logging is buffered and may be called from module callbacks and interrupt
  handlers; logging calls enqueue records without invoking subscribers
- subscribers receive buffered records later in the scheduler's execution
  context, outside interrupt handlers
- Each subscriber-facing record includes timestamp, severity, message text,
  module name, and task name. Attribution must be captured when the log call
  occurs and retained for deferred delivery. Calls outside a module task use
  descriptive context labels such as `core.init` or `core.interrupt`. Interrupt logs
  must identify interrupt context rather than inherit the interrupted task's name.
- During normal operation, dispatch logs in the background rotation when no normal tasks or events are due,
  checking for due work between records. Initialization failure and normal host
  shutdown flush buffered logs before returning, as specified in the lifecycle rules.
- buffered records must retain the message data needed for later delivery
  without dynamic allocation
- log buffer capacity and per-record message storage size are template parameters,
  defaulting to 32 records and 128 bytes of message storage per record. The storage
  includes the null terminator, allowing 127 bytes of text by default. The newline
  appended by the output subscriber does not consume message storage.
- each record captures the platform's monotonic microsecond timestamp when the
  logging call occurs; subscribers receive that original timestamp for later output
- when the log buffer is full, reject the new message and increment a dropped-log
  counter, preserving records already queued. Records waiting for a subscriber's
  room count toward the buffer; shutdown and failure-path flushes deliver them
  regardless of readiness
- messages exceeding the per-record storage size are truncated, preserving the
  beginning of the message, and increment a truncated-message counter

## Command System

### Typed argument adapters

Add typed handler registration in the command layer, independent of scheduler
internals. Keep raw `CommandArguments` handlers available for unusual syntax.
The dispatcher remains the single tokenizer; adapters consume its argument views
without allocating or splitting the line again.

Infer parameter types and required/optional counts from member-function pointers
using C++20 templates. Validate the complete argument list before invoking the
handler, which returns `Status`. Reject extra arguments, missing required
arguments, conversion failures, and values outside declared bounds. Trailing
`std::optional<T>` parameters accept omitted arguments as `std::nullopt`; invalid
supplied values are errors. Handlers choose defaults with `value_or()`; C++
default parameter values are not inferred.

Provide parsers for integers, floating-point values, and booleans. Numeric
conversion consumes the entire argument and rejects overflow. Integer and float
metadata can specify optional inclusive minimum/maximum bounds for integers up
to 32 bits and `float` through
`arg("name").min(value)`, `.max(value)`, or `.range(minimum, maximum)`.
Reject NaN and infinity. Strict boolean parsing accepts `true` and `false`.
Opt-in `.friendly()` accepts the pairs `true/false`, `1/0`, `on/off`, `yes/no`,
`enable/disable`, `high/low`, and `set/clear`; unknown values are errors.

Keep parsing and compile-time validation in a directly usable
`command<&Board::Timer>("timer", "Start a timer", metadata...)` factory.
Use a thin macro as the normal registration shorthand, capturing the C++ handler
name for logging while keeping the public command name explicit:

```cpp
Status Timer(std::uint32_t microseconds);
// Inside the module's constexpr commands() array:
TASUKI_COMMAND(Board, Timer, "timer", "Start a timer",
               arg("microseconds").range(1u, 60'000'000u))
```

The macro order is module type, handler identifier, public name, help, then
argument declarations. Do not use macros to declare handler functions or
their parameters. Factory results share a descriptor type within each module,
allowing different handler signatures in one array. Validate metadata count,
type-compatible bounds/policies, and trailing optional parameters at compile
time. Argument names support useful diagnostics and generated help showing
`<required>` and `[optional]` parameters. Preserve actual module/C++ handler
logging context. Direct factory calls label the handler with the command name;
the macro captures the C++ identifier explicitly. No compiler text is parsed.

Integer syntax is decimal, with optional `0x`/`0X` hexadecimal and `0b`/`0B`
binary prefixes. Leading zeros remain decimal. A single leading sign is allowed;
unsigned types reject minus signs. Floats (`float` and `double`) accept decimal
and scientific notation, including one leading sign; reject nonfinite results,
underflow/overflow, hexadecimal forms, whitespace, and trailing text. Conversion
uses `std::from_chars` and is locale independent. Bounds are validated and
converted to the parameter type at compile time; bounded `int64_t`, `uint64_t`,
and `double` parameters are compile errors (including optional forms), while
unbounded parsing of those types remains supported. The diagnostic recommends
a 32-bit integer or float, or checking bounds inside the handler. Integer bounds must be integral
and representable. Friendly boolean aliases are ASCII case-insensitive; strict
booleans are exactly lowercase `true` and `false`. Borrowed `std::string_view`
parameters are also supported, including optional text.

Compile-time declarations support up to six typed parameters, separately from the
dispatcher's configurable token limit (8 by default, including module and command).
At compile time, each module's declarations are compacted into one shared static
table: descriptors reference contiguous metadata sized for the actual parameters.
Zero-argument commands consume no argument entries. Each argument stores mutually exclusive numeric/choice policies in a
`std::variant`; range bounds occupy 32-bit integer/float storage. Help and dispatch share this
table; neither copies full declaration arrays onto the dispatch stack. No handler runs after an adapter
failure. Count and non-enum conversion failures return `invalid_argument`; enum
choice failures use the matching statuses below. Log the parameter name/type or expected
count and status through the ordinary optional logger, without a second generic
error line for a failure already diagnosed by the adapter. Help lists required/optional names
and types below each command. Raw handlers retain their own validation.
The application handlers use typed parameters: board LED takes a bounded 1–3
index and a `LedAction` enum (`on`, `off`, or `toggle`), and network
status/host exit take no arguments. Host echo deliberately remains a raw handler
because it accepts an arbitrary number of tokens within the dispatcher limit.
The default token buffer changed from 16 to 8; this also reduces the default
raw-handler limit to six data arguments. A raw command with ten arguments needs
a token capacity of at least 12, otherwise it fails before handler invocation.
The typed six-parameter limit is independent of the configurable token buffer,
which also holds the module/command names. The board timer accepts 1 through
UINT32_MAX microseconds (about 71 minutes).

Test the public adapters across signed/unsigned 8/16/32/64-bit integers, float,
double, strict/friendly booleans, and unconverted string views, both required and
optional. Cover numeric limits, all 8-bit values, malformed tokens, inclusive
bounds and adjacent floating-point values, all boolean aliases/case variants,
quoted/escaped/empty text, omitted versus explicitly empty strings, chains of
optional parameters, and entirely optional handlers. Rejected input must not
invoke the handler or retain partially parsed values. Compile checks cover
invalid signatures, policies, bounds, ordering, and metadata capacity. Test the
actual board commands against fake GPIO and retain host console smoke coverage.

### Enum choices

Enum command parameters (including trailing `std::optional<Enum>`) use the
ADL-visible `enum_choices(Enum{})` table generated by `TASUKI_ENUM`.
`core::arg("action")` needs no additional metadata for such enums. The enum helper
continues to generate `enum_name()` and now also exposes a constexpr
`std::array<core::EnumChoice<Enum>, N>` of names and actual values. Preserve sparse,
negative, and full-width unsigned values; never infer values from array indices.

For custom labels or a subset, declare a static constexpr array of
`core::EnumChoice{"label", Enum::value}` and use
`core::arg("action").choices<table>()`. The table must outlive the descriptor;
its compile-time reference retains the enum type. Explicit tables replace the
inferred table. Distinct labels may alias the same enum value. Reject empty
tables, null/empty labels, case-insensitive duplicate labels, mismatched enum
types, choices on non-enum parameters, and numeric/boolean policies on enum
parameters at compile time. Plain enums require an explicit table or a constexpr
ADL `enum_choices` overload. An optional enum without an argument is nullopt;
an explicitly empty token is an unknown choice, not an omitted argument.

Use the same ASCII case-insensitive lazy_match as command routing: an exact match
wins even if it is also a prefix of another label; otherwise accept exactly one
matching prefix. Return `ambiguous_match` for multiple prefixes and `not_found`
for no match, including an empty token. Never invoke the handler on a failed
choice match. Uniqueness is by label, even when several labels alias one value.
Quoted labels can contain spaces; normal tokenization still happens only once.
Help lists the available labels; diagnostics identify the argument and distinguish
unknown from ambiguous choices. Board LED commands exercise the inferred enum
path; `board led 1 t` toggles, while `board led 1 o` is ambiguous.
Test required/optional enums, exact-prefix precedence, casing, ambiguity, missing
matches, custom/quoted labels, aliases, sparse/full-width values, help/context,
compile-time invalid declarations, and allocation-free dispatch.

H563 hardware validation passed 114 command checks across UART, USB, and TCP:
choice help, exact/prefix/case/quoted matching, ambiguous and unknown choices,
argument counts, numeric bounds/overflow, and decimal/hex/binary timer delays.
Rejected LED commands produced no LED-handler log; fake-board tests separately
verify no GPIO writes. Large-packet Ethernet ping, TCP reconnect, and software
reset recovery also passed. LED acknowledgements were checked without visual
confirmation. H755 now has current UART/USB/TCP command smoke coverage; the
full 114-case parser hardware campaign above remains H563-specific.

### Dispatcher

Provide an allocation-free dispatcher in `tasuki::core`, separate from scheduler
internals. The application passes the same `ModuleList` used by its scheduler and
its `SchedulerInterface<Event>&`. `dispatch(std::string_view)` returns `Status`.
Calls before normal dispatch starts or after shutdown return `not_running`; calls
from interrupt context return `invalid_argument`.
Applications assemble complete lines and dispatch them from normal scheduler
callbacks after successful initialization. Interrupt input must be buffered by
the application. All input shares one command stream; all output uses logging.

Modules expose constexpr command descriptor arrays containing command names,
short help strings, member-function callbacks, and C++ handler names. The
`TASUKI_COMMAND(ModuleType, function, command, description, ...)` macro captures
the callback and C++ function name from one identifier. Handlers return `Status`
and receive either validated typed parameters or `CommandArguments` containing
only arguments after the module prefix and command. Raw argument views and typed
string views last until the handler returns.
Default task and command arrays are empty; command-only modules need no dummy
task. Modules without commands do not appear in routing or help.

Each module type exposes a default name through static constexpr `name()`. A type
that can be registered more than once forwards an instance name to the protected
base constructor; module identity is the instance, not the type. Instance names
are read only from `init()` onward, because file-scope modules may not yet be
constructed when the scheduler is. Distinct types must have distinct default names
(compile time); instance names must be unique (scheduler `init()`, before any
hook, `duplicate_name`). Command routes default to the instance name; a static
`command_prefix()` override fixes one route for every instance of a type. Route
validity and uniqueness are checked when sources are bound, and by `Application`
before module initialization. Compile-time validation still rejects duplicate
commands within a module, invalid callback metadata, and a fixed route of `help`.
Comparisons are ASCII case-insensitive.
Command names and prefixes contain only ASCII letters, digits, underscores, and
hyphens; display names may contain spaces if the command prefix is overridden.

The dispatcher owns fixed storage, with template defaults of 256 input bytes
and 8 tokens including prefix and command. Overflow rejects the entire line
without truncation or handler invocation. Tokenization happens exactly once.
ASCII whitespace separates arguments. Double quotes must surround whole
arguments; empty quoted arguments are preserved. Mixed quoted/unquoted forms,
unmatched quotes, and embedded NUL bytes are parse errors. Backslash escapes
only a double quote or another backslash, inside or outside quotes; other
backslashes remain literal. Input views need no terminating NUL. Blank lines
succeed without action. Nested dispatch on the same instance returns
`Status::busy` without changing active arguments; application code serializes
input rather than calling the dispatcher concurrently.

At both routing levels an exact case-insensitive match wins, otherwise a unique
prefix wins. Unknown names return `not_found`. Ambiguous matches, malformed input,
oversized lines, and argument overflow return `ambiguous_match`, `parse_error`,
`line_too_long`, and `too_many_arguments`, respectively. Argument
case is preserved. `help` prints the complete tree, while `<module>` and
`<module> help` print that module's commands. Extra arguments to these help forms
are errors. Help includes short command descriptions.

A help listing is a [job](#jobs): the command logs its first line (for `help`)
and returns `ok`, and the listing follows in spare time, as many lines per turn
as the log queue has room for, so it never overflows the queue. One listing runs
at a time; another help command meanwhile returns `busy`. Stopping the scheduler
discards an unfinished listing.

Help and errors use existing buffered logging under `core.command`. Handler logs
use the target module and its C++ handler function name; the previous logging
context is restored afterward. Normal filtering, truncation, and overflow apply. Logging failure does
not replace the command result. Without logging, handlers still execute and return
their statuses; help and diagnostics produce no output. There are no per-input
reply callbacks or sessions.

Add an interactive host console example with buffered stdin input and a
`console exit` command for orderly shutdown and log flushing. EOF has no command
meaning and must not stop the scheduler or cause a busy loop. The H563 and H755
examples share the USART3 byte stream (`stm32::UartStream`), which enables the
peripheral FIFO in stage1 and buffers received bytes in a 1024-byte ring. The
console collects lines (up to 256 command bytes each), dispatching one per 1 ms
invocation. A full ring drops and counts bytes; this is bounded burst
buffering, not flow control for unlimited sustained input.

Both examples provide an application-owned USB CDC ACM console on CN13 (Type-C
on H563, Micro-AB on H755), using a shared pinned ST USB Device Library submodule. UART and USB retain separate
partial lines and echo while sharing command dispatch and log output. UART,
USB and TCP are byte-stream ports of one console module
(`console::Console<Event, Platform, N>`, module name `terminal`), which
registers one `CommandSource` with the dispatcher through
`bind_sources(CommandSourceList{...})` during initialization and one logger
subscriber. The `uart`, `usb` and `tcp` build features select its ports on
both boards, independently of logging.
Sources submit complete lines from scheduler callbacks; all registered sources
share one tokenizer and dispatcher. Unregistered sources return `not_running`.
The dispatcher must outlive submissions; an empty source list is supported.
The board module only provides hardware commands. USB uses
fixed ping-pong output buffers with interrupt-driven transfers (PMA on H563,
FIFO on H755); disconnected
output is discarded and full buffers drop whole frames. DTR deassertion, USB
reset, and disconnect discard queued USB output and unfinished input. H563 has
no VBUS disconnect interrupt: suspend clears these buffers while retaining DTR
for normal resume. H563 attachment in both USB-C orientations, enumeration,
commands, physical reconnection, and reset recovery have passed hardware checks;
sustained backpressure and host suspend/resume stress remain to validate.

Test parsing, matching, boundaries, help, context restoration, nested calls, command-only modules, compile-time validation, and
allocation-free core operations on the fake platform, alongside existing host,
sanitizer, ARM compile, formatting, and lint checks.

Example log subscribers display elapsed time as `ddd:hh:mm:ss.mmm`, severity,
and a left-aligned `module.function` field so message text lines up. The default
context width is 22 characters, with display-only ellipsis for longer names.
Days use at least three digits; raw records retain microsecond timestamps and
complete context names.

Status diagnostics use enumerator names rather than numbers. A namespace-scope
X-macro builder generates an `enum class` with an explicit underlying type, a
`constexpr enum_name()` overload, and an `enum_choices()` name/value table from
one list. Names are borrowed static strings;
unknown values return `"unknown"`. Explicit values are supported without requiring
contiguous numbering; duplicate-value aliases are outside this helper's scope.

The UART console echoes appended characters once in task context, clears the
typed line on Return, and logs the submitted command before dispatch. UART interrupts do not
transmit or log synchronously. Backspace/Delete support basic line editing, and
log output preserves unfinished input by erasing and redrawing it. Terminal-local
echo should be disabled; wrapped-line editing is outside the initial scope.

## Application convenience APIs

`TASUKI_TASK(Type, Function)` names a task using its C++ function identifier.
Existing explicitly named task descriptors remain supported. A module can call
`schedule<&Type::Function>(delay, mode)` and `cancel<&Type::Function>()`; the
scheduler interface additionally takes the target module. These typed forms
validate task registration at compile time and are the only way to name a task.
Module lifecycle/event/sleep hooks have explicit signature diagnostics at their
CRTP boundaries.

Public scheduling and timer delays accept only integral `std::chrono::duration`
values; a bare integer does not compile. `core::Microseconds` (unsigned, `Time`
count) passes a value already measured in `Time` without narrowing. Raw `Time`
remains internal to the scheduler and at hardware/wire boundaries. Reject
negative counts, non-integral microseconds,
and results at or above `kForever`, without changing pending work. Conversion is
exact and avoids intermediate overflow; floating-point duration representations
are not supported. Duration conversion errors are returned before lifecycle
checks. Existing rules remain: zero-delay one-shots are valid, while
zero repeat intervals and zero-delay interrupt timers are invalid. Existing
absolute-deadline saturation near the end of the clock range is unchanged.

Bound member timers can be requested/cancelled through
`timer<&Type::Function>(object, delay)` / `cancel_timer<&Type::Function>(object)`.
Module helpers supply `*this` automatically. These callbacks retain interrupt
context and existing replacement, capacity, cancellation, and lifecycle semantics.
Identity relies on distinct address-taken functions, including the invocation
specializations for bound members. Unsafe linker folding such as `--icf=all`
is unsupported; the supplied builds do not enable it. Identical callback bodies
must still have independent identities under supported compiler/linker options.

Optional `core::CommandBinding<Event, Sources>` copies source pointers during
passive construction. `make_command_binding<Event>(CommandSourceList{...})`
deduces their count. Register it as a module and call `connect(dispatcher)` before
init/run; it binds sources in stage2. A missing connection returns `not_running`
and fails initialization. Its module name is `commands`; applications using it
must reserve that name. Direct application wiring remains supported.

The `examples/counter` app supplies one application module, a real-time host
binary, and a fake-time test, as a standalone Meson project that hands its
sources to Tasuki (docs/spec/apps.md). Export `tasuki-core`, `tasuki-console`, the selected adapter
(`tasuki-host`/`tasuki-fake`/`tasuki-stm32h5`/`tasuki-stm32h7`), and optional
`tasuki-network`. The host configuration also exports the fake adapter. Consumers
can disable framework examples/tests and pin the wrap revision independently.

## Application composition and periodic tasks

The convenience layer keeps explicit scheduler/logger/dispatcher APIs available
for custom composition. Scheduling and timer delays are chrono durations.

### Application composition

The factory accepts four combinations:

```cpp
auto app = core::make_application<Event>(platform, modules);
auto app = core::make_application<Event>(platform, modules, logger);
auto app = core::make_application<Event>(platform, modules, sources);
auto app = core::make_application<Event>(platform, modules, logger, sources);
```

Here `modules` is a ModuleList, `sources` is a CommandSourceList, and `logger`
is an application-owned Logger. Each line is an alternative. Application owns
its scheduler and, only when commands are selected, its dispatcher. It borrows
the platform, modules, logger, and sources. Capacities remain compile-time
settings; defaults match the existing components. No heap, virtual dispatch,
hidden registered module, reserved module name, or explicit connect() call.

Construction stores references and static metadata without touching module
instances or hardware. All borrowed objects must finish construction before
init/run and outlive the Application. Application is non-copyable/non-movable
because its members refer to each other; the factory returns a prvalue using
C++17 guaranteed copy elision. File-scope instances remain supported. Include `core/schedule/application.hpp`.
The application factory takes a named structural configuration as its second
template argument: `make_application<Event, Capacities{.events = 64}>(...)`.
Capacity-only calls may use `make_application<Capacities{.events = 64}>(...)`,
defaulting to NoEvent; an optional Event type may follow the capacity. This is
a constrained forwarding form of the same factories, preserving service and
logger validation.
`Capacities` defaults to `events=32`, `timers=16`, `line=256`, `arguments=8`,
and `yield_depth=4`.
Command capacities apply when command sources are attached. The lower-level
`make_scheduler` retains its event/timer numeric capacity arguments. Application
and scheduler logger overloads require the named `LoggerFor<L, P>` concept,
checking the complete logger/platform contract rather than just `counters()`.

app.init() runs scheduler initialization, then binds command
sources only after successful completion of both stages. app.run() calls init()
if needed before dispatch. Repeated init/run and failure behavior follow the
existing scheduler rules, with initialization_failure() forwarded. Expose
scheduler() for advanced use, but document that lifecycle entry is through
Application. Logging and commands remain independently optional, including
commands with no logger. No third module initialization stage is introduced.

The helper binds sources after all stage2 hooks, before dispatch, rather than
during a registered module's stage2. Commands may not be submitted during initialization through the helper. Explicit low-level
CommandBinding remains available for applications requiring its stage2 wiring.

### Declarative periodic tasks

TaskDescriptor has an optional period (zero means no automatic scheduling).
Declare a periodic task with:

```cpp
static constexpr auto tasks() {
  return std::array{TASUKI_PERIODIC(Worker, Poll, 10ms)};
}
```

The helper accepts an integral chrono duration, validates exact positive
microseconds at compile time, and registers the callback/name once. The first
iteration is due one period after normal dispatch starts, then follows the
existing repeat cadence and overdue-iteration rules. Immediate-first execution
and dynamic periods continue to use explicit schedule().

Declare background tasks with `TASUKI_BACKGROUND(Worker, Chunk)`, scheduled only
explicitly, or `TASUKI_BACKGROUND_PERIODIC(Worker, Chunk, 10ms)`. A periodic
background task is first eligible one period after normal dispatch starts, then
one period after each actual start (see [Dispatch ordering](#dispatch-ordering)).
Its class does not change how `schedule()` and `cancel()` are called.

Install these default schedules once after registration validation and module
binding, before any stage1 hook. Thus any explicit schedule/cancel during either
stage overrides the default, including cancellation from another module's init.
Successful explicit scheduling/cancellation before init also overrides defaults.
Initialization failure discards these schedules with other pending work.
Construction does not start clocks, schedule hardware, or call module methods.

Tests cover all four composition combinations, passive
construction, two-stage ordering, failure/repeated lifecycle calls, source
binding, file-scope use, and allocation-free operation. Periodic tests cover cadence/start epoch, explicit overrides/cancellation, init failure,
compile-time invalid durations, and unchanged explicit task descriptors.

## State-machine structure

All new state machines follow AGENTS.md: enum-class state, `ns = cs` at the
start of each tick, next-state changes only inside `switch (cs)`, and one
conditional current-state assignment after the switch. Other methods and
interrupt handlers submit requests/results, never directly change state.
The allocation-free `core::StateMachine<Derived, State, Initial, Count>` helper
owns this tick lifecycle and the single current-state assignment; the derived
`Step(State cs, State& ns, ...)` owns the transition switch. States are contiguous
enum-class values starting at zero. Declare enums and machine classes at the
narrowest practical scope. The OTA engine keeps `Engine::State` public for
observers and its machine class private. The journal, OTA writer/package
reader/protocol, watchdog controller/confirmation gate, host FileFlash, and
scheduler lifecycle use the same helper. Scheduler lifecycle ticks represent
requests at lifecycle boundaries and retain the existing platform locking;
they are not dispatch-loop iterations. Network status snapshots and persistent
image eligibility are data rather than tick-driven machines.

Optional `OnEnter(State, ...)`, `OnExit(State, ...)`, and `OnTick(State, ...)`
hooks receive the same per-tick arguments as `Step`. `tick(args...)` borrows these
arguments as lvalues for the duration of the call without storing or moving them;
callbacks must not retain references to temporary arguments. Hooks return void
and must not throw, as must `Step`. Initial entry is deferred until the first
tick. Each tick increments the current state's dwell and cumulative ticks before
`OnTick` and `Step`. A transition calls exit, commits the new state, resets dwell
to zero, and calls entry. The new state's first tick is the next invocation;
staying in the same state does not trigger exit/entry.

Read-only value getters expose `state()`, `dwell_count()`, `statistics(state)`
(ticks and entries), and `statistics()` (an array indexed by enum value).
Counters saturate at UINT64_MAX and are never implicitly reset. Unknown state
queries return zero statistics. `tick()` returns `ok`, `busy` on recursive entry,
or `invalid_argument` for an out-of-range next state (that tick remains counted,
with no transition). There is no synchronization: owners serialize access and
synchronize externally submitted flags. See the custom-components guide for an
example.

## Style

* Emphasize simplicity and concision in design and implementation.
* Be DRY (Don't Repeat Yourself): keep each piece of logic or knowledge in one place.
* Use Google C++ style with the repository's clang-format overrides: blank lines
  between function/class definitions, braces on control-flow bodies, and indented
  namespace contents.
* Use short namespace aliases and qualified names instead of `using namespace`.
* Follow the fixed-width integer and file-naming rules under Source organization.
* Allow short variable names if their physical scope, from first to last textual
  appearance, is less than 15 lines.
* Do not repeat the class name in member names.

## Source organization

Colocate headers and implementations by component: shared console helpers live
under `lib/console/`, core facilities live under
`lib/core/{foundation,schedule,command,event,logging,queue,platform,enum,state_machine}/`, and adapters under
`platform/{host,fake,stm32h5,stm32h7}/`, with shared adapter details in
`platform/detail/`. Optional networking lives in `lib/net/` (`tasuki::net`), with
shared STM32 Ethernet support in `platform/stm32/ethernet/`
(`tasuki::net::stm32`). Reusable libraries live under `lib/`, executable
bootloaders under `apps/bootloader/`, and vendor submodules under `third_party/`.
Platform adapters, examples and tests remain separate top-level groups.
Meson exposes both `lib/` and the repository root as include roots: library
includes retain spellings such as `"core/schedule/scheduler.hpp"`, and platform
includes retain `"platform/host/platform.h"`.
Core/platform namespaces remain `tasuki::core` and `tasuki::platform::*`. No separate include
and source trees are needed. Headers defining templates use `.hpp`, other
headers use `.h`, and C++ translation units use `.cpp`. Vendor and generated
file naming is retained. Meson definitions live with their components/targets.

Use fixed-width integers from `<cstdint>` for stored numeric values and explicit
enum underlying types. Use `PRI*` macros from `<inttypes.h>` for printf-style formatting of those values, rather than
casting to `long` or `long long`. Retain API-required types such as `int` for
`main`, printf width/precision, and C/POSIX return values, and `std::size_t` for
sizes and indices.

Do not rely on embedded libc to format 64-bit integers. Statistics retain their
full-width stored values but use a bounded 32-bit decimal display, appending
`+` above UINT32_MAX. Format any future 64-bit hexadecimal output as separate
32-bit upper and lower halves, with the lower half padded to eight digits.

Use small named concepts for repeated type contracts. `ModuleFor<M, Event>`
checks event-type compatibility at scheduling, cancellation, registration, and
command-dispatch boundaries after the concrete module is complete. Keep
value/metadata validation in constexpr checks. Prefer concrete parameter types
when no template deduction is needed, and name repeated policy predicates.

## Implementation review checklist

These checks follow from the agreed behavior; they do not introduce additional APIs.

* Verify stage ordering, automatic initialization, terminal failure, repeated-init
  errors, and failure-path log delivery.
* Verify earliest-first dispatch, retained overdue iterations, replacement,
  cancellation, self-rescheduling, zero-delay validation, and per-task statistics.
* Verify copied variant payloads, typed handler registration and rejection of
  invalid declarations, ignored alternatives, visitor fallback, handler log context,
  and allocation-free delivery, including concurrent interrupt posting. Verify
  sender exclusion, complete broadcasts, fixed capacity, and overflow reporting
  without depending on unspecified equal-time or recipient ordering.
* Verify timestamped logs, severity filtering, truncation, overflow, and dispatch
  behind due tasks/events.
* Verify queue failures preserve contents and all callers use consistent protection.
* Exercise concurrent host interrupts, restored critical-section state, and wakeup
  arriving between the idle check and sleep entry so work cannot be stranded.
* Verify fake-time tests and real-time host tests through the same core interface.
* Verify timer replacement, cancellation, self-rearming, positive-delay validation,
  pre-run errors, capacity limits, and the reserved scheduler slot.
* Verify sleep is bounded by pending task and timer due times, and shutdown ends
  timer activity and flushes logs before returning.
* Verify compile-time module/command metadata validation, case-insensitive exact
  and unique-prefix matching, quoting, input limits, help, and handler statuses.
* Verify handler logging context and argument views survive nested-dispatch
  rejection, and that command-only modules require no task slots.
* Exercise all four combinations of commands and logging. Disabled macros must
  skip argument evaluation; disabled logger instances must have no buffer storage.
* Verify logger counters reset independently of scheduler statistics, interrupt
  enqueue notifies idle dispatch, records queued during a pass prevent sleep, and
  records a subscriber is not ready for stay queued (dropping only at a full
  queue) without stopping the scheduler from waiting.
* Verify jobs: steps in spare time after due normal work, `busy` restarts, log
  room and `log_full` waits without drops, round-robin turns, cancel and restart
  from a step, yield exclusion, and discard at stop; and help as a job.
* Verify background tasks: eligibility before their time, start-based repeats,
  replacement and cancellation (including from interrupts), round-robin turns with
  equal times and a log backlog, normal work rechecked after each turn, sleep
  deadlines, nested yield skipping them, watchdog exclusion, and live statistics.
* Verify console EOF does not stop the scheduler; `console exit` does.
* Verify exact chrono conversion, invalid-delay preservation, compile-time task
  selection, bound-timer identity/cancellation, and retained initialization errors.
* Verify the optional command-binding module and separate consumer starter build.

Public headers define concrete C++ signatures and status values. Changes to those
interfaces must keep this specification and the application examples consistent.
