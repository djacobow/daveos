# STM32 reliability integration

These implementation sequences record the original plan. The [STM32 specification](../spec/stm32.md) owns the current behavior and qualification status.

## OTP implementation sequence

1. Add record encoding, Store, injected driver, diagnostics and unit tests.
   Cover empty storage, all slot boundaries, unknown/invalid/repeated records,
   read-only scans, unlocked valid records, full storage, exact deduplication,
   string validation, cache/view behavior, and all error paths.
2. Add FileOtp and reopen-based fault tests. Interrupt each halfword/commit/lock
   boundary; verify previous-value recovery or a valid unlocked new value,
   consumed slots, no data reprogramming, and lock-only retry. Test genuine ECC
   failure separately from expected virgin reads and fatal backend failures.
3. Add the module/commands and Meson composition. Test stage1 independence,
   stage2 consumers, count/confirmation errors, exact whitespace/case behavior,
   serial/status output, and logging-disabled operation.
4. Add the flash emulator and exercise it against FileFlash first. Test every
   claim/body/commit/lock boundary, physical write-once rules, retry exhaustion,
   layout overlap checks, resets/reopens, no erase-on-full and controller busy.
5. Add H563 HIL cases starting from the factory image: serial read/set/duplicate/
   mismatch, reset retention, A/B OTA retention, exhaustion, lock retries via
   test injection, and factory clearing. Verify adjacent placeholder bytes,
   metadata and both application slots are untouched by OTP operations. Preserve
   existing console, boot, OTA and watchdog coverage.
6. Integrate the real H563 backend with guarded ECC/MPU/controller handling.
   Exercise classification and register-operation seams in host tests, then
   validate non-programming hardware access before any deliberate OTP write.
   Real fuse/lock qualification and physical power-cut evidence remain distinct
   from emulator success; do not claim them from a passing file/flash suite.

No new tick-driven state machine is needed for these synchronous operations.
If implementation introduces one, use core::StateMachine and the AGENTS.md
single-transition structure. Keep named constants for geometry, formats and
operation timeouts at the top of their relevant files. Run the full supported
host/fake/sanitizer, ARM, formatting/lint and selected HIL checks before pushing.

## H755 A/B implementation sequence

1. Extend host/file-backed flash and journal tests for the H755 geometry and
   executing-bank constraint before adding hardware writes. Support 32-byte
   programming, with the commit marker in a separately programmed final unit.
   Keep H563's existing 16-byte programming and persisted journal format
   compatible; version any distinct H755 record format explicitly in both
   firmware and factory tools. Test interrupted checkpoint/erase/commit,
   exhaustion, reboot recovery, and both executing banks.
2. Add the injected H755 flash backend, cache maintenance and flash-error/ECC
   handling. Enforce region ownership, reject runtime erases in the executing
   bank, and keep bootloader/M4 sectors outside application write permissions.
   Preserve the current CRC, watchdog and retained-fault integrations.
3. Generate both slot linkers, layout descriptors and package metadata from the
   agreed layout. Build the M7 bootloader with the 32 KiB size check and create
   a factory image containing bootloader, fixed M4, initial journal records and
   confirmed application A. Preserve the standalone build. Use existing H563
   boot eligibility, installation ordering, trial/confirmation and CRC rules.
4. Validate factory boot, watchdog-protected handoff, M4 startup and execution
   from both M7 slots before enabling network OTA. Check vector relocation,
   UART/USB/TCP, timers, health and retained faults in both slots.
5. Wire the existing cooperative TCP OTA protocol and uploader to the H755
   layout/backend. Validate paired-image reconstruction, writes/readback CRC,
   confirmation, failed-trial/corrupt-image fallback, and repeated A/B installs
   while console and health tasks keep running. Exercise journal reclamation
   and safe exhaustion explicitly; measure stalls against the 100 ms budget.
6. Extend board-selected HIL to factory-provision H755 A/B images and retain
   standalone coverage. Run host/sanitizer/fake tests, H563 and H755 builds,
   formatting/lint, programming plans and H755 hardware qualification. Keep
   physical power-cut testing separately deferred and do not program real OTP.

The implementation follows these stages. See TODO.md for completed validation
and remaining qualification; this sequence is not a claim of full qualification.
