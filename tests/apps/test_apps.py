"""The host example apps, built as the standalone projects they are.

Each example under examples/ is configured with tools/app.py into its own
build directory, compiled, and run (counter also runs its own Meson test),
exactly as a user builds an app (docs/spec/apps.md).
"""
import json
import os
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


def test_new_project_timing_exercise(tmp_path):
    """Build the pinned downstream project and follow the Counter tutorial offline."""
    app = tmp_path / 'my-counter'
    new = [sys.executable, str(ROOT / 'tools/app.py'), 'new', str(app)]
    subprocess.run(new, check=True)
    pin = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    assert f'revision = {pin}\n' in (app / 'subprojects/tasuki.wrap').read_text()

    checkout = app / 'subprojects/tasuki'
    assert not checkout.is_symlink()
    assert subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', 'HEAD'],
                                   text=True).strip() == pin
    # Reproduce a collaborator's fresh checkout containing only the wrap.
    checkout.rename(tmp_path / 'initial-checkout')
    # Meson downloads from a local mirror of the advertised URL, also when
    # testing an unpublished commit in CI.
    env = dict(os.environ, GIT_CONFIG_COUNT='1',
               GIT_CONFIG_KEY_0=f'url.{ROOT.as_uri()}.insteadOf',
               GIT_CONFIG_VALUE_0='https://github.com/djacobow/tasuki.git')
    subprocess.run(['meson', 'subprojects', 'download', 'tasuki'], cwd=app, env=env, check=True)
    subprocess.run([sys.executable, 'subprojects/tasuki/tools/app.py', 'setup', 'build'],
                   cwd=app, check=True)
    subprocess.run(['meson', 'compile', '-C', 'build'], cwd=app, check=True)
    assert 'Three ticks completed' in subprocess.check_output(
        [app / 'build/my-counter'], text=True)
    test = ['meson', 'test', '-C', 'build', '--print-errorlogs']
    subprocess.run(test, cwd=app, check=True)

    module = app / 'counter.hpp'
    module.write_text(module.read_text().replace('milliseconds{1}', 'milliseconds{5}'))
    assert subprocess.run(test, cwd=app).returncode != 0
    assertion = app / 'counter_test.cpp'
    assertion.write_text(assertion.read_text().replace('now() == 3000', 'now() == 15000'))
    subprocess.run(test, cwd=app, check=True)
    # Starting again must preserve the user's work.
    assert subprocess.run(new).returncode != 0
    assert 'milliseconds{5}' in module.read_text()


def test_new_warns_about_an_unpublished_pin(tmp_path):
    """app.py new pins the public URL; a commit on no remote branch cannot be fetched there."""
    sys.path.insert(0, str(ROOT / 'tools'))
    import app  # tools/app.py

    def git(repo, *args):
        return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t',
                               *args], check=True, capture_output=True, text=True).stdout.strip()

    remote, clone = tmp_path / 'remote.git', tmp_path / 'clone'
    subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
    subprocess.run(['git', 'clone', '-q', str(remote), str(clone)], check=True, capture_output=True)
    git(clone, 'commit', '-q', '--allow-empty', '-m', 'pushed')
    git(clone, 'push', '-q', 'origin', 'HEAD:main')
    git(clone, 'fetch', '-q')
    assert app.published(git(clone, 'rev-parse', 'HEAD'), clone)
    git(clone, 'commit', '-q', '--allow-empty', '-m', 'local only')
    assert not app.published(git(clone, 'rev-parse', 'HEAD'), clone)
