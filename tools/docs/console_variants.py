"""Print the console variant table for docs/guides/features.md."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

from tasuki_io.targets import app_request  # noqa: E402


def main():
    print('| Variant | Requested features | A/B bootloader |')
    print('| --- | --- | --- |')
    for path in sorted((ROOT / 'examples/stm32_console').glob('*.io.yaml')):
        if path.name == 'app.io.yaml':
            continue
        request = app_request(path)
        features = ', '.join(f'`{name}`' for name in request.features)
        bootloader = 'Yes' if request.bootloader else 'No'
        print(f'| `{path.name}` | {features or "None"} | {bootloader} |')


if __name__ == '__main__':
    main()
