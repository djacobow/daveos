"""An app with its own board (docs/spec/apps.md#an-apps-own-board).

The app is blinky with a board directory of its own, `boards/acme-h533`: a
copy of the NUCLEO-H533RE's, renamed, with its system file calling
tasuki_set_vector_table() as an app's board must. It is configured with
tools/app.py, built, and its programming plan printed, as a product with its
own board would be. Skipped without the ARM toolchain.
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
VECTOR_TABLE = 'SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;'
PATCHED = '{ extern void tasuki_set_vector_table(void); tasuki_set_vector_table(); }'

pytestmark = pytest.mark.skipif(shutil.which('arm-none-eabi-gcc') is None,
                                reason='needs the ARM toolchain on PATH')


# An A/B layout for the board (docs/spec/targets.md#flash-layouts).
POLICY = 'bootloader:\n  reservation: 32 KiB\n  product: 0x533\n'


def make_app(work, name='acme-h533', patched=True, block=True, bootloader=False):
    """Blinky with its own board, in work/own-board."""
    app = work / 'own-board'
    if app.exists():
        shutil.rmtree(app)
    (app / 'subprojects').mkdir(parents=True)
    for file in ('appmain.cpp', 'app.io.yaml', 'meson.build'):
        shutil.copy(ROOT / 'examples/blinky' / file, app / file)
    (app / 'subprojects/tasuki').symlink_to(ROOT)
    board = app / 'boards' / name
    shutil.copytree(ROOT / 'platform/stm32/boards/nucleo-h533re', board,
                    ignore=shutil.ignore_patterns('*.ioc'))
    yaml = board / 'board.yaml'
    text = yaml.read_text().replace('board: nucleo-h533re', f'board: {name}')
    if bootloader:
        assert 'bootloader: false\n' in text
        text = text.replace('bootloader: false\n', POLICY)
    yaml.write_text(text)
    if patched:
        system = board / 'Core/Src/system_stm32h5xx.c'
        system.write_text(system.read_text().replace(VECTOR_TABLE, PATCHED))
    description = app / 'app.io.yaml'
    lines = description.read_text().splitlines()
    description.write_text('\n'.join(f'target: {{board: boards/{name}}}'
                                     if line.startswith('target:') else line
                                     for line in lines) + '\n')
    if not block:
        meson = app / 'meson.build'
        text = meson.read_text()
        start = text.index("# An app's own board")
        end = text.index('endif\n', start) + len('endif\n')
        meson.write_text(text[:start] + text[end:])
    return app


def setup(app, build, *extra):
    return subprocess.run([sys.executable, '-B', str(ROOT / 'tools/app.py'), 'setup', str(build),
                           '--app', str(app), *extra], capture_output=True, text=True)


@pytest.fixture
def work(request):
    path = request.config.getoption('--app-work')
    return Path(path).resolve() if path else ROOT / 'build/apps-pytest'


def test_builds_and_plans(work):
    app = make_app(work)
    build = work / 'own-board-build'
    result = setup(app, build)
    assert result.returncode == 0, result.stdout + result.stderr
    subprocess.run(['meson', 'compile', '-C', str(build)], check=True, capture_output=True)
    manifest = json.loads((build / 'build-config.json').read_text())
    assert manifest['board'] == 'acme-h533'
    assert (build / 'blinky.elf').is_file()
    plan = subprocess.run(['meson', 'compile', '-C', str(build), 'flash-plan'],
                          check=True, capture_output=True, text=True).stdout
    assert str(Path(manifest['artifacts']['firmware'])) in plan
    assert 'target/stm32h5x.cfg' in plan


def test_builds_with_the_bootloader(work):
    """The H5 family bootloader, built from the app board's startup and
    system files, and the factory image."""
    app = make_app(work, bootloader=True)
    build = work / 'own-board-boot'
    result = setup(app, build, '--bootloader')
    assert result.returncode == 0, result.stdout + result.stderr
    subprocess.run(['meson', 'compile', '-C', str(build)], check=True, capture_output=True)
    manifest = json.loads((build / 'build-config.json').read_text())
    assert manifest['bootloader'] is True
    for name in ('factory', 'bootloader', 'slot_b', 'package'):
        assert Path(manifest['artifacts'][name]).is_file(), name
    layout = json.loads(Path(manifest['artifacts']['boot_layout']).read_text())
    assert layout['slots'][0] < 0x08040000 <= layout['slots'][1] < 0x08080000
    plan = subprocess.run(['meson', 'compile', '-C', str(build), 'flash-plan'],
                          check=True, capture_output=True, text=True).stdout
    assert 'factory.hex' in plan


def test_needs_the_board_block(work):
    app = make_app(work, block=False)
    result = setup(app, work / 'own-board-noblock')
    assert result.returncode != 0
    assert 'add the board block' in result.stdout + result.stderr


def test_needs_the_patched_system_file(work):
    app = make_app(work, patched=False)
    result = setup(app, work / 'own-board-unpatched')
    assert result.returncode != 0
    assert 'must call tasuki_set_vector_table()' in result.stdout + result.stderr


def test_name_of_a_tasuki_board(work):
    app = make_app(work, name='nucleo-h533re')
    result = setup(app, work / 'own-board-clash')
    assert result.returncode != 0
    assert 'name of a Tasuki board' in result.stdout + result.stderr
