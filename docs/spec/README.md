# Specifications

These documents together define the agreed behavior. Tutorials show usage;
these specifications own the contracts. Change the owning spec when behavior
changes, and link to it rather than duplicating requirements.

| Prefix | Specification | Scope |
| --- | --- | --- |
| `CORE` | [Concept and core](../../PROJECT.md) | Project principles, modules, scheduling, events, timers, queues, logging, commands, composition, and state machines. |
| `SVC` | [Utilities and services](services.md) | Reusable networking, console plumbing, CRC/version utilities, boot/update policy, watchdog health checks, and OTP storage/modules. |
| `PLAT` | [Platforms](platforms.md) | Injected platform contract, host/fake adapters, file-backed hardware models, and build/programming conventions. |
| `STM32` | [STM32 integration](stm32.md) | STM32 board support, console integration, boot/OTA, OTP hardware, and qualification boundaries. |
| `IO` | [IO descriptions](io.md) | Board IO description language, bindings, checks, stable identities, checker outputs, generated providers and the signal layer. |
| `TGT` | [Targets](targets.md) | Family, chip, board and fixture descriptions, feature requirements, build resolution, board builds and flash layouts. |
| `APP` | [Applications](apps.md) | The shape of an app, its `target:` section, feature derivation, `tools/app.py`, and what Tasuki builds and exports for it. |

## Citing and maintaining a contract

Every numbered section has a name and a permanent identifier. A clause identifies
a rule, a related group of conditions and outcomes, or a single reference-table
entry. Examples belong to the clause or section that introduces them.
Navigation and historical design records are outside this numbering scheme.
An ID locates a statement. The wording of that statement distinguishes a
requirement, an implementation limit and a hardware qualification result.

For example, [APP-006](apps.md#app-006) covers feature resolution.
[APP-006-05](apps.md#app-006-05) specifies transitive dependencies.
The [resolver test](../../tests/targets/test_targets.py) exercises this clause
with `tcp` and `fatfs`. Cite the clause ID in a test or review when discussing
that specific behavior. Use the section ID when referencing the whole feature.

Keep IDs with their meaning when editing titles, wording or order. Assign a new
section the next unused number in its specification and a new clause the next
unused suffix in its section. Independent rules should have separate clauses.
When a rule is retired, retain its ID at the old destination with a retirement
note and a link to any successor. Never recycle an ID. Keep published heading
anchors as aliases when a title changes.

## Specifications and design documents

A specification states what is built; where it and a document in
[`docs/design/`](../design/) differ, the specification wins. The design
documents keep the rationale, the alternatives considered, phased plans and
open questions, for people working on Tasuki itself. Tutorials and guides
link only to specifications, never to design documents
([the documentation map](../README.md)).
