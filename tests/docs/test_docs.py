"""Check maintained Markdown links, document organization and examples (docs/README.md)."""
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
DESIGN = ROOT / 'docs/design'
REVIEWS = DESIGN / 'reviews'
SKIPPED = {'.git', 'build', 'third_party', 'subprojects', 'local', 'node_modules'}
LINK = re.compile(r'\]\(([^)\s]+)\)')
FENCE = re.compile(r'^(```|~~~)')


def documents():
    for directory, dirs, names in os.walk(ROOT):
        here = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and here / d != ROOT / 'docs/reviews')
        for name in sorted(names):
            if name.endswith('.md'):
                yield here / name


def maintained(path):
    return not path.is_relative_to(REVIEWS)


def slug(heading):
    text = re.sub(r'`|\*\*?|\[([^\]]*)\]\([^)]*\)', r'\1', heading.strip().lower())
    return re.sub(r'[^\w\- ]', '', text).replace(' ', '-')


def anchors(path):
    found, counts, fenced = set(), {}, False
    for line in path.read_text().splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and line.startswith('#'):
            base = slug(line.lstrip('#'))
            count = counts.get(base, 0)
            counts[base] = count + 1
            found.add(base if count == 0 else f'{base}-{count}')
    return found


def links(path):
    fenced = False
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        for target in LINK.findall(re.sub(r'`[^`]*`', '', line)):
            if not re.match(r'[a-z]+:', target):
                yield number, target


def resolved(path, target):
    file, _, anchor = target.partition('#')
    return (path if not file else (path.parent / file).resolve()), anchor


CASES = [path for path in documents() if maintained(path)]


@pytest.mark.parametrize('path', CASES, ids=[str(p.relative_to(ROOT)) for p in CASES])
def test_links_resolve(path):
    broken = []
    for number, target in links(path):
        file, anchor = resolved(path, target)
        if not file.exists():
            broken.append(f'{number}: {target} (no such file)')
        elif anchor and file.suffix == '.md' and anchor not in anchors(file):
            broken.append(f'{number}: {target} (no such heading)')
    assert not broken, '\n'.join(broken)


@pytest.mark.parametrize('path', CASES, ids=[str(p.relative_to(ROOT)) for p in CASES])
def test_readers_documents_stay_out_of_design(path):
    """Tutorials, guides and specifications explain what Tasuki does; why it
    does it is in docs/design/, linked only from the specifications' headers
    (for contributors), the docs map and the design documents themselves."""
    rel = path.relative_to(ROOT)
    in_design = path.is_relative_to(DESIGN)
    may_link_design = in_design or rel.parts[:2] == ('docs', 'spec') or rel in {
        Path('docs/README.md'), Path('TODO.md'), Path('AGENTS.md')}
    may_link_reviews = in_design or rel == Path('TODO.md')
    wrong = []
    for number, target in links(path):
        file, _ = resolved(path, target)
        if file.is_relative_to(REVIEWS) and not may_link_reviews:
            wrong.append(f'{number}: {target} (a dated review)')
        elif file.is_relative_to(DESIGN) and not may_link_design:
            wrong.append(f'{number}: {target} (a design document)')
    assert not wrong, '\n'.join(wrong)


def test_tutorial_one_is_examples_hello():
    """Tutorial 1's program is examples/hello/hello.cpp, character for
    character, so the code a newcomer reads is the code that is built and
    run (tests/apps)."""
    tutorial = (ROOT / 'docs/tutorial/01-hello.md').read_text()
    shown = re.search(r'```cpp\n(.*?)```', tutorial, re.S).group(1)
    assert shown == (ROOT / 'examples/hello/hello.cpp').read_text()


def test_features_guide_shows_resolved_features_and_sources():
    guide = (ROOT / 'docs/guides/features.md').read_text()
    example = re.search(r'^```text\nFeatures for ([^:\n]+):\n(.*?)^```$', guide, re.M | re.S)
    assert example, 'Expected a setup feature report in docs/guides/features.md'
    variant, rows = example.groups()
    output = subprocess.check_output(
        [sys.executable, '-B', ROOT / 'tools/target.py', 'meson', '--platform', 'stm32',
         '--app', ROOT / 'examples' / variant], text=True)
    expected = [line.split()[1:] for line in output.splitlines() if line.startswith('feature_source ')]
    assert [line.split() for line in rows.splitlines() if line.strip()] == expected


def test_features_guide_lists_console_variants():
    guide = (ROOT / 'docs/guides/features.md').read_text()
    table = re.search(r'^\| Variant \|[^\n]*\n(?:\|[^\n]*\n)+', guide, re.M)
    assert table, 'Expected the console variant table in docs/guides/features.md'
    generated = subprocess.check_output(
        [sys.executable, '-B', ROOT / 'tools/docs/console_variants.py'], text=True)
    assert table.group() == generated, 'Regenerate the table with python3 tools/docs/console_variants.py'
