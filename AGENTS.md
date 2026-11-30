# AGENTS.md -- development guide for AI coding agents

## Project Overview

A lightweight cooperative scheduler for embedded targets written in c++20,
with a build system in meson and tools written in Python

## Source organization

* Reusable components live under `lib/`; keep headers and implementations together.
* Hardware/OS adapters and board support live under `platform/`.
* Bootloader executables live under `apps/bootloader/`; reusable boot policy lives
  under `lib/boot/`.
* Vendor submodules live under `third_party/`; keep our integration code outside them.
* Public library includes are relative to `lib/`, and platform includes to the
  repository root. Keep Meson dependency definitions with their owning components.

## Documentation

* `docs/README.md` maps the documents: tutorials (`docs/tutorial/`), guides
  (`docs/guides/`), specifications (`docs/spec/`, the "what") and design
  documents (`docs/design/`, the "why", for people working on Tasuki).
* Tutorials and guides link to specifications, never into `docs/design/`.
  Only design documents and TODO.md link into `docs/design/reviews/`, whose
  dated snapshots are not maintained and are not updated when files move.
* Top-level README.md, tutorials and guides can and should use informal,
  friendly language, whereas specification docs should be formal and clear.
* When a picture might help, make a diagram
* Specify a behavior once, in its specification; guides link to it. Cite the
  stable section or clause ID in tests and reviews of that behavior. Follow
  [the numbering convention](docs/spec/README.md#citing-and-maintaining-a-contract)
  when adding, moving or retiring a clause.
* When starting a user-visible change, identify the owning specification in
  [the spec map](docs/spec/README.md) and the test that demonstrates the
  behavior. Update the specification as you work and add a test if needed.
* Before finishing, search maintained docs and examples for the old command,
  value, or behavior. Update each affected passage.
* When fixing stale documentation, remove duplicated claims where a link
  suffices. Generate reference tables from their source data when practical.
  For examples of observable behavior, add a regression check against the
  implementation in `tests/docs/test_docs.py`.

## Before Pushing 

* update affected docs and comments in the code
* Always run all the tests, formatting, and lint and fix issues

## Commit messages

* Include a short validation summary in the commit body.
* Distinguish host tests, ARM builds, programming-plan checks, and actual hardware
  testing; state material hardware validation gaps. Do not rewrite published
  commits just to add validation summaries.

## State machines

* Represent state with an `enum class`.
* Begin each tick with a next-state variable initialized from current state
  (`State ns = cs`).
* Only the `switch (cs)` may change `ns`.
* After the switch, commit `cs = ns` only if the two differ. This must be the
  single runtime assignment to current state; declaration-time initialization
  is allowed.
* With the CRTP `core::StateMachine` helper, the base begins the tick with
  `ns = cs` and performs the single commit after the derived `Step(cs, ns, ...)`
  returns. The derived switch remains the only place that changes `ns`;
  entry/exit/tick hooks perform actions, not transitions.
* Declare state enums and machine classes at the narrowest practical scope.
* Other methods and interrupt callbacks submit requests or completion flags;
  they must not change current state directly.
* Use the shared helper for new state machines. Per-tick context and input may
  be passed as borrowed arguments; do not retain them beyond the tick.
* Status snapshots (such as link state) and persistent image eligibility are
  data, not tick-driven machines; do not add artificial transitions to them.

## Real OTP provisioning

* The connected DUT may already contain OTP data and locks. Start with a
  read-only scan; preserve unknown, damaged and provisioned blocks.
* Report the scan and proposed block before any irreversible write or lock.
* Once initial write/lock validation succeeds, automated hardware tests must
  only read real OTP. Further real writes require explicit user instruction.
* Use FileOtp or the bank-B emulator for repeated writes, failure injection,
  exhaustion, and destructive tests. Factory main-flash erase is not OTP erase.
