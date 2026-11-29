"""The host example apps, built as the standalone projects they are.

Each example under examples/ is configured with tools/app.py into its own
build directory, compiled, and run (counter also runs its own Meson test),
exactly as a user builds an app (docs/spec/apps.md).
"""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def build(name, work):
    directory = work / name
    subprocess.run([sys.executable, '-B', str(ROOT / 'tools/app.py'), 'setup', str(directory),
                    '--app', str(ROOT / 'examples' / name)], check=True)
    subprocess.run(['meson', 'compile', '-C', str(directory)], check=True)
    return directory / name  # the app's copy at the top of its build directory


@pytest.fixture
def work(request):
    path = request.config.getoption('--app-work')
    return Path(path).resolve() if path else ROOT / 'build/apps-pytest'


def test_hello(work):
    program = build('hello', work)
    output = subprocess.run([str(program)], check=True, capture_output=True,
                            text=True, timeout=10).stdout
    assert 'Hello, Tasuki!' in output
    # build-config.json is copied to the top too, naming the original.
    manifest = json.loads((work / 'hello/build-config.json').read_text())
    assert manifest['app'] == 'hello'
    assert Path(manifest['artifacts']['firmware']).name == 'hello'


def test_system(work):
    subprocess.run([str(build('system', work))], check=True, timeout=10)


def test_console(work):
    result = subprocess.run([str(build('console', work))], input='console exit\n',
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0 and 'Exiting' in result.stdout


def test_counter_and_its_own_test(work):
    output = subprocess.run([str(build('counter', work))], check=True, capture_output=True,
                            text=True, timeout=10).stdout
    assert 'Three ticks completed' in output
    subprocess.run(['meson', 'test', '-C', str(work / 'counter')], check=True)
