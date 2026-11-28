"""NUCLEO-H503RB and NUCLEO-H533RE: the USB console and the bench's SSD1306.

These boards are tested only through their USB CDC console (board.usb): no
UART, network, bootloader or GDB. Each test starts from a mass erase and the
console image (board.factory). Health faults are provoked through OpenOCD
(halt, plant an instruction in RAM, resume there) and read back over USB
after the reset. The SSD1306 checks are I2C transport counts; what the panel
shows still needs a person to look.
"""
import binascii
import re
import shutil
import subprocess
import time

from board import ROOT

import usb_cases


def check_commands(board):
    usb = board.usb
    board.query(usb, 'help', 'list all commands')
    board.query(usb, 'board version', 'Application ')
    board.query(usb, 'board timer 200000', 'Timer fired', timeout=5)
    board.query(usb, 'board led 1 toggle', 'LED 1')
    board.query(usb, 'board button', 'Button')
    rx, dropped = usb_cases.port1_counters(board, usb)
    assert rx > 0 and dropped == 0


def check_signals(board):
    """B1 reads low while not pressed (active high); LD2 follows writes."""
    usb = board.usb
    board.query(usb, 'io signals', r'button id \d+ in level ')
    board.query(usb, 'io read button', r'button: low, \d+ us old \(last attempt ok\)')
    for state in ('true', 'false', 'true', 'false'):
        board.query(usb, f'io write led1 {state}', re.escape(f'> io write led1 {state}'))
        time.sleep(0.25)  # two readback periods
        board.query(usb, 'io read led1', rf'led1 readback: {state}, \d+ us old')


def check_burst(board):
    usb_cases.check_burst(board, board.usb)


def check_health(board):
    """The watchdog runs, nothing is retained, and hardware CRC agrees."""
    usb = board.usb
    board.query(usb, 'health status', 'Watchdog running')
    board.query(usb, 'health fault', 'No retained failure')
    for text in ['', '123456789', 'x' * 117]:
        expected = binascii.crc32(text.encode())
        board.query(usb, f'health crc "{text}"', f'CRC32 {expected:08x} .*agree')


# RAM for a planted instruction: inside the 2 KiB fault/exception-stack
# reserve at the start of SRAM, which nothing uses until a fault.
PLANT = 0x20000400


def _heartbeat(board):
    """Address of the health module's heartbeat task: an ordinary task, so a
    stop there has interrupts enabled (as tests/hil/board.py's GDB
    experiments use it on the H563 and H755)."""
    nm = shutil.which('arm-none-eabi-nm') or str(
        ROOT / 'tools/external/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi/bin/arm-none-eabi-nm')
    symbols = subprocess.run([nm, '-C', str(board.firmware / 'stm32-console.elf')],
                             capture_output=True, text=True, check=True).stdout
    for line in symbols.splitlines():
        if 'HealthModule<' in line and line.endswith('::Heartbeat()'):
            return int(line.split()[0], 16)
    raise AssertionError('no health heartbeat symbol in the firmware')


def _run_planted(board, halfword, bkpt_required=True):
    """Stop at the heartbeat (interrupts enabled there; a halt at an arbitrary
    point usually lands in the idle sleep, with PRIMASK set), plant one
    instruction in RAM and run it as thread code. Then let the fault path
    finish: with a debugger attached the capture code stops at `bkpt` after
    saving the record (as tests/hil/board.py fault_experiment expects), so
    step over it and resume into the reset. A watchdog capture can lose that
    race (the IWDG may expire between the early warning's save and its
    `bkpt`), so there the reset alone is accepted: the record is saved first."""
    board.usb.close()
    board.usb = None
    heartbeat = _heartbeat(board)
    board.control(f'halt; bp {heartbeat:#x} 2 hw; resume')
    board.control('wait_halt 5000')
    board.control(f'rbp {heartbeat:#x}')
    primask = board.control('reg primask')
    assert primask.strip().endswith('0x00'), primask
    board.control(f'mwh {PLANT:#x} {halfword:#x}; reg pc {PLANT:#x}; resume')
    try:
        board.control('wait_halt 15000')
    except RuntimeError:
        if bkpt_required:
            raise
        return
    pc = int(re.search(r'0x[0-9a-fA-F]+', board.control('reg pc'))[0], 16)
    instruction = int(board.control(f'read_memory {pc:#x} 16 1').split()[-1], 0)
    assert instruction == 0xbe00, f'halted at {pc:#x} on {instruction:#06x}, not the capture bkpt'
    board.control(f'reg pc {pc + 2:#x}; resume')


def check_fault_capture(board):
    """A fault (UDF in a task: a usage fault, whose handler DaveOS enables) is
    captured and retained across the reset it causes."""
    _run_planted(board, 0xde00)  # udf #0
    usb = board.usb_ready()
    board.query(usb, 'health fault', 'Retained failure: usage_fault')
    board.query(usb, 'health clear', 'cleared')
    board.query(usb, 'health fault', 'No retained failure')


def check_watchdog_capture(board):
    """A hang with interrupts enabled stops the watchdog feed; its early-warning
    interrupt captures the frame before the reset."""
    _run_planted(board, 0xe7fe, bkpt_required=False)  # b . (spin; branches to itself)
    usb = board.usb_ready()
    board.query(usb, 'health fault', 'iwdg_early_warning')
    board.query(usb, 'health clear', 'cleared')


def check_reset_and_reconnect(board):
    board.usb.send(raw=b'board reset\r')
    time.sleep(0.5)
    board.usb_ready()
    board.query(board.usb, 'board timer 10000', 'Timer fired')


def check_display(board, label):
    usb = board.usb

    def counters():
        match = board.query(usb, 'io stats',
                            r'i2c1: reads=0 writes=(\d+) completed=(\d+) failed=(\d+) timeouts=(\d+)')
        return tuple(int(match[i]) for i in range(1, 5))

    # The status view starts at boot: one initialization plus 1 Hz frames.
    # These boards are ready within a second of reset, so wait for them.
    deadline = time.monotonic() + 5
    while counters()[0] < 34:
        assert time.monotonic() < deadline, counters()
        time.sleep(0.5)
    board.query(usb, 'display live off', 'Live display off')
    time.sleep(.25)  # let an accepted page sequence finish
    board.query(usb, 'io scan i2c1', r'I2C1.*scan|I2C1.*ACK', timeout=10)
    usb.watch_for(r'30 .*\*', timeout=5)  # 0x3c answers
    usb.watch_for(r'I2C scan complete', timeout=5)
    before = counters()

    def update(command):
        board.query(usb, command, re.escape('> ' + command))
        match = usb.watch_for(r'SSD1306 update complete|status busy|SSD1306: .*', timeout=5)
        assert match[0] == 'SSD1306 update complete'

    update('display init')
    for _ in range(5):
        update('display pattern')
        update('display clear')
        update(f'display text "DaveOS {label}"')
    after = counters()
    assert after[0] - before[0] == 258  # as on the H755: same driver and panel
    assert after[2:] == (111, 0)  # only the 111 unoccupied scan addresses NACK
    time.sleep(1.2)  # manual commands paused live updates
    assert counters() == after
    board.query(usb, 'display live on', 'Live display on')
    time.sleep(3.25)
    board.query(usb, 'display live off', 'Live display off')
    time.sleep(.25)
    resumed = counters()
    assert resumed[0] - after[0] in (48, 64)  # three or four 1 Hz frames
    assert resumed[2:] == after[2:]
    board.query(usb, 'display live on', 'Live display on')
