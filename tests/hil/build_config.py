"""The resolved configuration Meson records beside the console firmware."""
import json
from pathlib import Path

import pytest

# HIL boards (ST Nucleo names, as -Dboard) and their chip families.
FAMILIES = {'nucleo-h563zi': 'stm32h5', 'nucleo-h755zi-q': 'stm32h7',
            'nucleo-h503rb': 'stm32h5', 'nucleo-h533re': 'stm32h5',
            'nucleo-g0b1re': 'stm32g0'}
# Boards tested only through one console (and, on the H5s, the SSD1306
# bench): no network, bootloader or GDB checks (tests/hil/small_cases.py).
SMALL_BOARDS = {'nucleo-h503rb', 'nucleo-h533re', 'nucleo-g0b1re'}
# A small board's console transport, the HIL configuration key naming its
# device: USB CDC unless listed. The G0 has no user USB connector.
SMALL_CONSOLE = {'nucleo-g0b1re': 'uart'}
DEFAULT_BOARD = 'nucleo-h563zi'


def board_name(config):
    """The HIL configuration's board, defaulting to the NUCLEO-H563ZI."""
    return config.get('board', DEFAULT_BOARD)


def family(config):
    return FAMILIES[board_name(config)]


def small(config):
    """True for a board tested through one console only."""
    return board_name(config) in SMALL_BOARDS


def console_transport(config):
    """A small board's console: 'usb' (CDC) or 'uart' (ST-LINK VCP)."""
    return SMALL_CONSOLE.get(board_name(config), 'usb')


def config_file(build):
    """build-config.json at the top of the app build (docs/spec/apps.md): the
    one path the harness knows; every other artifact's path is recorded in
    it."""
    return Path(build).resolve() / 'build-config.json'


def artifact(build, name):
    """An artifact's path by name (firmware, hex, bin, map, slot_b,
    slot_b_bin, package, factory, bootloader, boot_layout, version,
    boot_version, second_core), from build-config.json."""
    found = load(build).get('artifacts', {})
    if name not in found:
        pytest.fail(f'build has no {name} artifact (artifacts: {", ".join(sorted(found))})')
    return Path(found[name])


def options(build):
    """Tasuki's Meson options for the build, without the `tasuki:` prefix."""
    path = Path(build).resolve() / 'meson-info/intro-buildoptions.json'
    return {item['name'].removeprefix('tasuki:'): item['value']
            for item in json.loads(path.read_text())}


def load(build):
    """Board, bootloader, logging and the resolved (expanded) feature list."""
    path = config_file(build)
    if not path.is_file():
        pytest.fail(f'{path} is missing; configure the console example with tools/app.py setup '
                    '(docs/guides/testing.md)')
    return json.loads(path.read_text())


def features(build):
    return set(load(build)['features'])


def require(build, *names, reason=''):
    """Skip the calling test unless every named feature was built."""
    missing = [name for name in names if name not in features(build)]
    if missing:
        pytest.skip(f'requires features {",".join(missing)}' + (f'; {reason}' if reason else ''))


# Facts the local bench lacks right now (the HIL TOML's `absent`, such as
# "sd-card" while the card is in another board's reader): physical state
# that changes, so it stays in local configuration (docs/guides/testing.md).
ABSENT: set[str] = set()


def fixture_has(build):
    """Facts of the build's test fixture (-Dfixture, targets/fixtures/),
    without those the local configuration marks absent."""
    return set(load(build).get('fixture_has', [])) - ABSENT


def require_fixture(build, *facts, reason=''):
    """Skip the calling test unless the build's fixture has every named fact."""
    missing = [fact for fact in facts if fact not in fixture_has(build)]
    if missing:
        fixture = load(build).get('fixture') or 'none'
        absent = [fact for fact in missing if fact in ABSENT]
        pytest.skip(f'requires a fixture with {",".join(missing)} (build fixture: {fixture}'
                    + (f'; absent locally: {",".join(absent)}' if absent else '') + ')'
                    + (f'; {reason}' if reason else ''))
