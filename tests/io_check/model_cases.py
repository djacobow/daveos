"""Shared helpers for the IO checker tests: build a model from an app
description over a fixed H563 board, or expect the check to fail."""
from pathlib import Path
import shutil
import sys
import textwrap

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io.bindings import discover, load_interfaces, repository_dirs  # noqa: E402
from tasuki_io.diagnostics import IoError  # noqa: E402
from tasuki_io.model import build  # noqa: E402
from tasuki_io.resolve import resolve  # noqa: E402

WORK = ROOT / "build" / "io_check_model"
INTERFACES = load_interfaces()
BINDINGS = discover(repository_dirs("stm32h5") + [ROOT / "platform/stm32/families/stm32h7",
                                                  ROOT / "tests/io_check/fixtures"], INTERFACES)

BOARD = """
    schema: tasuki-io/1
    devices:
      mcu: {compatible: st/stm32h563zi}
      i2c1: {compatible: st/stm32-i2c, instance: I2C1, scl: PB8, sda: PB9, rate: 80 kHz}
      spi1: {compatible: st/stm32-spi, instance: SPI1, sck: PA5, miso: PG9, mosi: PB5, optional: true}
    """


def model(app, assignment=None, **extra):
    directory = WORK / "case"
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    contents = {"board.io.yaml": BOARD, "app.io.yaml": "schema: tasuki-io/1\n"
                "include: [board.io.yaml]\n" + textwrap.dedent(app).lstrip("\n")}
    contents.update({name.replace("_dot_", "."): text for name, text in extra.items()})
    for name, text in contents.items():
        (directory / name).write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return build(resolve(directory / "app.io.yaml", assignment or {}), BINDINGS, INTERFACES)


def failure(app, assignment=None, **extra):
    try:
        model(app, assignment, **extra)
    except IoError as problem:
        return problem
    raise AssertionError("expected the check to fail")


DEVICES = """
    devices:
      adc0: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68}
      exp0: {compatible: nxp/nca9555, bus: i2c1 @ 0x20}
    """


def _join(devices, text):
    return textwrap.dedent(devices).lstrip("\n") + textwrap.dedent(text).lstrip("\n")


def signals(text, assignment=None, devices=DEVICES):
    return model(_join(devices, text), assignment)


def problem(text, devices=DEVICES, assignment=None):
    return str(failure(_join(devices, text), assignment))
