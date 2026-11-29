# Specifications

These documents together define the agreed behavior. Tutorials show usage;
these specifications own the contracts. Change the owning spec when behavior
changes, and link to it rather than duplicating requirements.

| Specification | Scope |
| --- | --- |
| [Concept and core](../../PROJECT.md) | Project principles, modules, scheduling, events, timers, queues, logging, commands, composition, and state machines. |
| [Utilities and services](services.md) | Reusable networking, console plumbing, CRC/version utilities, boot/update policy, watchdog health checks, and OTP storage/modules. |
| [Platforms](platforms.md) | Injected platform contract, host/fake adapters, file-backed hardware models, and build/programming conventions. |
| [STM32 integration](stm32.md) | STM32 board support, console integration, boot/OTA, OTP hardware, and qualification boundaries. |
| [IO descriptions](io.md) | Board IO description language, bindings, checks, stable identities, checker outputs, generated providers and the signal layer. |
| [Targets](targets.md) | Family, chip, board and fixture descriptions, feature requirements, build resolution, board builds and flash layouts. |
| [Applications](apps.md) | The shape of an app, its `target:` section, feature derivation, `tools/app.py`, and what Tasuki builds and exports for it. |

## Specifications and design documents

A specification states what is built; where it and a document in
[`docs/design/`](../design/) differ, the specification wins. The design
documents keep the rationale, the alternatives considered, phased plans and
open questions, for people working on Tasuki itself. Tutorials and guides
link only to specifications, never to design documents
([the documentation map](../README.md)).
