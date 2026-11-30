# Storage, file transfer and SSD1306 validation records

Collected from the usage guides on 2026-11-30. Measurements describe the hardware, firmware and test runs reported at the time.

## FAT storage

SD-file OTA passed an H755 A→B→A HIL run using a compatible older package.
Preparation preserved the complete main-flash hash. Both installed images
matched independent reconstruction of the card's package, and both trial
boots confirmed. Read-only mount enforcement, reservation cleanup after a
missing file or disable, and exclusion of TCP updates also passed. Installs
took 21.99 and 21.80 seconds with 692 concurrent console timers; the maximum
host-observed timer round-trip was 26.25 ms. No SD sectors or OTP were written.
H563 SD-file OTA validation is recorded below. Physical power cuts and card
removal during preparation/install remain unqualified.


Host tests create a file-backed FAT16 image with a fragmented file, long name and
subdirectory. They exercise reads, seeks, EOF, missing files, malformed media,
registry exhaustion, media leases and nested-access rejection. Scripted SPI
tests cover CRC failure and timeout cleanup before releasing buffers.

The optional H563 `test_read_only_filesystem` HIL case factory-programs main
flash, probes the card, mounts, lists, checks errors and watchdog health, then
unmounts/remounts. It never writes card sectors or real OTP. File contents on the
DUT depend on the supplied card; synthetic host tests provide repeatable
file-content coverage.

H563 hardware validation passed both SD HIL cases: five repeated inspections,
then read-only mount/list, missing-file handling, rejection of a probe while
mounted, unmount/remount, and healthy watchdog/no retained fault. The supplied
card's root directory was empty during that initial run. No card writes were
performed. The measured stack watermark after
filesystem operations was 2,936 bytes out of 485,080 available, with zero heap
requests; this is workload evidence, not a worst-case bound.

The host suite passed 32/32. ASan/UBSan passed its full 32-test suite and the
updated storage cases; logging-disabled storage tests and TSan storage/yield
tests passed too. Formatting and cppcheck passed. H563 A/B firmware was built
and tested; H755 was not programmed for this integration.

A subsequent read-only check on the user's populated card passed 69 file-read
requests across six files (2,908–21,154,218 bytes), including both subdirectories
and a long filename. Repeated/overlapping reads agreed across 512-byte sector
boundaries and 32 KiB cluster boundaries at offsets 32,768 and 65,536. A maximum
4,096-byte preview spanning a cluster boundary matched two separate 2,048-byte
reads. Every file passed short-read-at-EOF, exact-EOF, and past-EOF rejection
checks. Watchdog health and the retained-fault check passed afterward.

These checks establish read/seek consistency, not byte-for-byte comparison
against independently obtained originals or qualification of fragmented files
on hardware (fragmented-file coverage remains in the host tests). No card data
was written. Card-removal recovery and large-directory workloads remain open.

The opt-in write HIL case subsequently created
`tasuki-write-test-20260921-c.txt`, synced/closed it, refused a second creation
of the same name, remounted read-only and verified all 63 bytes. Read-only
mounting rejected creation as expected. Watchdog/fault checks passed; the stack
watermark was 3,488 bytes with zero heap requests. Two initial attempts left
empty `tasuki-write-test-20260921.txt` and `tasuki-write-test-20260921-b.txt`
files when the first busy-release byte was 0x03. The writer now clocks an
eight-byte ready window and checks its final byte; the partial-byte case is
covered by a scripted regression test. The empty files were left intact.

Host write tests cover remount/readback across clusters, preservation of an
existing file, create-only semantics, empty files, disk-full short writes,
write/sync failures, read-only enforcement and copied command arguments.
Scripted SPI tests reject command/data/status errors and a still-busy card.
Write HIL is opt-in through `TASUKI_HIL_SD_WRITE_PATH`; ordinary HIL runs do not
create files. The current opt-in case also removes its newly created file,
remounts and verifies absence. It never selects an existing file for deletion.
This is initial write validation, not power-loss qualification.

After creation, all 69 original-file checks passed again and the saved
pre-write content-sample hashes matched. Full ASan/UBSan passed 32/32; targeted
HAL/storage tests passed under TSan and with logging disabled. Formatting and
cppcheck passed. H563 A/B firmware was built/programmed for these checks;
H755 remains build-only for the bus changes.

Removal validation passed in ASan/UBSan and logging-disabled storage tests:
subdirectory/long-name removal, persistence across remount, preservation of
another file, rejection of directories/root/read-only/open-handle operations,
missing/invalid paths, sync-error propagation and borrowed command-path copying.
On H563 the opt-in cycle created and removed `tasuki-rm-test-20260921.txt`,
then remounted and confirmed `no_file`. Read-only and root-path rejection,
watchdog health and retained-fault checks also passed. Only that newly created
test file was removed; previous files remain. Formatting and lint passed.

Bounded busy polling passed the H563 opt-in create/readback/remove/remount
cycle. Against the preceding fixed-delay run on this card, logged command
completion times changed from 4,079 to 1,082 ms for creation and 2,543 to 546 ms
for removal. These are observed end-to-end runs, not general throughput bounds;
the then-current fixed-window read path remained a significant cost. The temporary test file
was removed. ASan/UBSan passed 32/32, targeted TSan HAL/storage tests passed,
both H563/H755 A/B builds passed, and formatting/lint passed. H755 was not
flashed for this change.

H755 SD bring-up uses PA5/PA6/PB5 and PD14 GPIO CS. Both read-only HIL cases
passed: five initializations and 60 CRC-checked sector reads at 250 kHz/1 MHz,
FAT32 identification, mount/list/error handling and remount. Stack painting
observed 3,480 of 44,072 bytes, with zero heap attempts and healthy watchdog/
fault checks. The image moves 44,544 bytes of fixed lwIP pools into AXI SRAM
to preserve DTCM stack headroom. This phase did not write card sectors or OTP;
The subsequent H755 write test is described below; card removal and higher
SPI rates remain unqualified.

H755 UART/USB/TCP command, CRC, large-packet ping, TCP reconnect and software
reset regression passed 4/4 after the memory-placement change. ASan/UBSan
passed 33/33; both H563/H755 A/B builds, the H755 standalone build, formatting
and cppcheck passed. The SD HIL cases are shared in `tests/hil/sd_cases.py`.
The card now resides on H755, so H563 received build coverage only in this
bring-up phase; its earlier SD hardware results above remain historical.

The H755 opt-in write HIL case subsequently passed: it created
`tasuki-h755-20260921-203034.txt`, synced/closed it, verified the exact contents
after remount, and removed that same file. It verified overwrite refusal,
read-only mount protections, root-directory removal rejection and absence
after a final remount. Create took about 1.09 s and removal 0.55 s in this run;
these are observed command durations, not throughput bounds. Stack painting
observed 4,064 of 44,072 bytes, with zero heap attempts, a running watchdog
and no retained failure. Only the test file was created/removed; OTP was not
written. This was one write cycle, not endurance or power-loss qualification.

The incremental-read / H755 DMA follow-up passed all three SD HIL cases:
five probes (60 CRC-checked sector reads), read-only filesystem checks, and a
new-file create/sync/close/remount/exact-readback/remove cycle. Only
`tasuki-dma-20260921-205112.txt` was created/removed. Creation took 93 ms and
removal 50 ms, versus approximately 1.09 s / 0.55 s before this change on the
same card. Most of this improvement removes unnecessary read clocks; it is
not a DMA-only throughput comparison.

With identical incremental reads at the same SPI rates, five probes produced
45,915 SPI IRQ entries without DMA and 4,103 combined SPI/DMA IRQ entries with
DMA (about 91% fewer). The DMA run moved 30,720 bytes in 60 chunks. Probe times
were essentially unchanged, around 188–189 ms each: wire time and task cadence
still dominate. Backend polls dropped from 45,665 to 3,853; these counts do not
measure CPU utilization. A build without `sd-dma` reproduced the interrupt-only
results. The default H755 build was restored to DMA afterward.

ASan/UBSan passed 33/33, targeted TSan HAL/storage/SD tests passed 3/3,
H563/H755 A/B firmware built, and format/lint passed. H563 was not reflashed in that phase; see the H563 follow-up below.
Interrupted-block/card-removal
recovery, injected DMA timeout/error cleanup, cache-enabled operation and higher SPI rates remain
unqualified. During DMA bring-up, a rejected transfer left this card mid-block;
repeated probes restored it, but immediate recovery after that failure is not
guaranteed. No OTP writes were performed.

The restored DMA build also passed H755 UART/USB/TCP commands, CRC,
1,400-byte ping, TCP reconnect and software-reset regression (4/4 HIL).

A read-only concurrency check then read 4 KiB from `enum_builder.h` ten times
while another TCP connection repeatedly requested 1 ms board timers. All 250
timer commands completed; maximum host-observed round trip was 8.4 ms,
including console/network delivery (not a scheduler deadline bound). Watchdog
and retained-fault checks passed. The filesystem was unmounted afterward.

### H563 DMA follow-up

H563 now uses GPDMA1 channels 1/2 for SPI1 RX/TX with private SRAM staging.
Read-only SD/filesystem HIL passed, including five probes and 60 CRC-checked
sector reads: 30,720 bytes in 60 DMA chunks, with 7,113 combined SPI/DMA IRQ
entries. Each probe took about 187 ms at the existing 1 MHz rate. These are
observed runs, not throughput guarantees or a direct comparison with H755.
Temporary-file create/readback/remove passed, as did rejection of the H755
package during `ota init`; the failed preparation released the filesystem.
Observed stack peaks were 3,568 bytes for reads and 4,016 for writes, from
490,224 bytes available, with zero heap attempts. Only the uniquely named
HIL test file was created and removed; real OTP was untouched.

H563 UART/USB/TCP commands, network/reconnect, reset/USB reconnect and version
checks passed 6/6. ASan/UBSan passed 33/33, portable Python passed 21 with 5
opt-in skips, H563/H755 A/B builds passed, and the H563 IRQ-only SD updater
build without networking also passed. Formatting and lint passed.

H563 SD-file OTA also passed A→B→A from `/app_h563.ota`: unchanged full-flash
snapshots during preparation, byte-exact installed images, competing TCP
request rejection, cleanup after failed/abandoned preparation, and both
explicit resets followed by successful trial boots and health confirmation.
Installs took 37.31/37.34 seconds; 1,184 concurrent TCP timer commands completed
with a maximum 24.49 ms host-observed round-trip. Stack painting after the
first install showed 3,912 of 490,224 bytes used and zero heap attempts.
The board was left running confirmed A, with the filesystem unmounted.

Two preliminary runs stopped before installation: CMD0 read only 0xff after
card handling (reseating the wiring restored five complete inspections),
and the test's single 2 MiB flash read exceeded its host-side timeout. The
shared HIL case now reads flash in bounded 256 KiB pieces while retaining the
complete comparison. No update-related SD or OTP writes were made. Physical
power cuts, card removal and injected DMA abort/error recovery remain outside
this validation.

Pre-push regression passed host 32/32, ASan/UBSan 33/33, TSan 32/32, fake
26/26, logging-disabled 34/34, and portable Python 21 passed with 5 opt-in
skips. Both SD A/B firmware builds and programming plans, formatting and lint
passed. These software checks supplement the hardware runs above; the user
also manually completed the H563 SD update workflow successfully.

### H563 injected DMA timeout and explicit recovery

The opt-in read-only timeout HIL passed with SPI1 DMA enabled. GDB changed the
TX DMA request to inactive SPI2 during a CMD17 payload read. The transfer
reported `timeout`; register inspection found both channel control registers
zero, SPI DMA requests and interrupts disabled, and GPIO CS high. SD readiness
remained false and mounting was rejected. IRQ, poll, DMA-chunk and byte counters
were unchanged over the subsequent idle interval: no automatic retry occurred.

`sd reset` succeeded but did not restore card readiness. The single explicit
`sd probe` then failed at CMD0 with `response_mismatch`; this card requires a
physical power cycle after this interrupted read. Watchdog health and retained
fault checks passed. This validates cleanup and failure containment, not
power-cycle-free card recovery. The test performs no SD or OTP writes.

ASan/UBSan passed 33/33, targeted TSan HAL/storage passed 2/2, both H563/H755
A/B builds passed, and formatting/lint passed. H755 timeout injection, DMA
hardware-error injection, cache-enabled operation and physical card removal
remain unqualified.

### H755 timeout follow-up

After moving the same card to PA5/PA6/PB5/PD14, H755 passed the read-only
SD/filesystem baseline (2/2), including repeated CRC-checked reads, mount/list,
unmount/remount and watchdog checks. The shared opt-in timeout case then passed
(1/1), redirecting DMA1 stream 2 through inactive SPI2's DMAMUX request.
Both stream EN bits were clear after timeout; SPI DMA requests/interrupts were
disabled and CS was high. IRQ/poll/chunk/byte counters stayed unchanged while
idle. Mounting remained rejected until card initialization.

Explicit `sd reset` succeeded, but the one subsequent card probe failed at
CMD0 with `response_mismatch`, just as on H563. Physical SD power cycling is
required after this injection. Watchdog and retained-fault checks passed;
no SD or OTP writes were performed. The H755 A/B build, formatting and lint
passed. Cache-enabled DMA, hardware-error injection and physical card-removal
qualification remain open. The initial stale OpenOCD session could not examine
the target; restarting it restored access before the successful runs.

## TCP file transfers

Host tests use real FatFs over a file-backed FAT16 image, including fragmented
frames, binary/empty files, create-only and mount-mode checks, lease conflicts,
bad offsets/lengths/paths, checksum/timeout/disconnect cleanup, and injected
write/sync failure with unsuccessful cleanup. Python client tests cover bounded
streaming and fragmented replies, rejection, CRC errors, disconnects, and
uploading an already-positioned input stream.

H563 hardware passed upload and byte-exact downloads of a 290,114-byte OTA
package on rw and ro mounts, followed by successful SD OTA preparation (no
installation). It also passed duplicate-path protection, second-client/lease
rejection, disconnect, checksum and 30-second idle-timeout cleanup. Directory creation, paged listing on rw/ro mounts, file removal, empty-directory
removal, and nonempty-directory/read-only rejection also passed. Test files and
directories were removed and the volume unmounted. Stack painting observed 4,360 bytes and
zero heap attempts. ASan/UBSan passed 43/43, fake/no-logging 37/37, and both A/B
ARM builds passed. H755 was not flashed; power interruption and card removal
during transfer remain unqualified.

## SSD1306 display

Host tests cover initialization/page ordering, clear-before-enable, framebuffer
layout, ASCII/bounds checks, buffer retention, rejected requests, failure at
initialization/address/data/enable stages, and explicit retry after failure.
Physical ACKs do not verify orientation or image quality; those require visual
confirmation. Read transactions, repeated START, and intentional stuck-bus or
clock-stretching tests are outside this display fixture's coverage.

ASan/UBSan passed 44/44 and fake/no-logging passed 38/38; both H563/H755 A/B
firmware builds passed. H755 hardware ACKed 0x3c and completed initialization
and text/pattern/clear writes. The final HIL check synchronizes on command
echoes before completion and checks exact transfer counters, avoiding stale
completion logs broadcast from another console. H563 was not flashed for this
change. On 2026-09-23 the user visually confirmed the OLED displays
"Tasuki H755". Test-pattern pixels and screen-edge coverage have not yet been
visually checked.

The automatic status-view H755 HIL run passed factory startup, pause, all 258
manual display writes, and live-mode resumption: counters held at 340 while
paused, then rose to 404 after four complete 1 Hz frames, with no new errors
or timeouts. Watchdog/fault checks passed. The display was left in automatic
mode. Host tests cover silent NACK both during initialization and after a
successful initialization, no background retries, lease release, bounded row
formatting, and the 1 Hz task descriptor. Physical panel removal was not tested.
H563 builds include both ADC and display to check shared-bus composition; H563
was not flashed. The earlier visual confirmation was for static text; this
new status layout has not yet been visually inspected.
