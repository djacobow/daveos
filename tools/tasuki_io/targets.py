"""Target descriptions: chip families, chips, boards and build features.

Descriptions live in targets/ (docs/spec/targets.md), except a board's,
which lives in its board directory beside the board's code, and use the IO
layer's strict YAML subset and units:

    targets/families/<family>.yaml                tasuki-family/1
    targets/chips/<chip>.yaml                     tasuki-chip/1
    platform/<vendor>/boards/<board>/board.yaml   tasuki-board/1
    targets/fixtures/<fixture>.yaml               tasuki-fixture/1
    targets/features.yaml                         tasuki-features/1

A board directory holds the board's code (CubeMX project, linker script,
glue), its description (board.yaml) and its IO (board.io.yaml).

`load()` reads and cross-checks all of them; `resolve()` turns a build request
(platform, board, requested features, bootloader) into the resolved feature
list and the values Meson needs, or raises IoError with every problem.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
import re

from .diagnostics import IoError, Location, error
from .types import PropertySpec, boolean, check, known_keys, mapping, scalar, sequence
from .units import Quantity
from .yaml_strict import Mapping, Node, Scalar, load_file, to_python

ROOT = Path(__file__).resolve().parents[2]
TARGETS = ROOT / "targets"
PLATFORM = ROOT / "platform"   # board descriptions: <vendor>/boards/<board>/board.yaml
_NAME = re.compile(r"[a-z][a-z0-9-]*$")
_PIN = re.compile(r"P[A-Z]\d{1,2}$")
_IDENT = re.compile(r"[A-Z][A-Z0-9_]*$")
# GCC -mcpu and -mfpu spellings, by the names descriptions use.
CPUS = ("cortex-m0plus", "cortex-m4", "cortex-m7", "cortex-m33")
FPUS = ("none", "fpv4-sp-d16", "fpv5-sp-d16", "fpv5-d16")


@dataclass
class Family:
    name: str
    platform: str
    vendor: str
    programmer: str
    location: Location


@dataclass
class Core:
    cpu: str
    fpu: str
    max_clock: Quantity

    def flags(self) -> list[str]:
        """GCC flags selecting this core (-mcpu, and -mfpu when it has one)."""
        flags = [f"-mcpu={self.cpu}"]
        if self.fpu != "none":
            flags.append(f"-mfpu={self.fpu}")
        return flags

    def float_abi(self) -> str:
        return "soft" if self.fpu == "none" else "hard"


@dataclass
class Region:
    name: str
    base: int
    size: int


@dataclass
class Flash:
    base: int
    size: int
    banks: int
    sector: int
    program_unit: int
    operation_timeout_us: int       # bound on one erase or program operation


@dataclass
class Chip:
    name: str
    family: str
    cores: dict[str, Core]
    cmsis_define: str
    flash: Flash
    ram: list[Region]
    peripherals: list[str]
    location: Location


@dataclass
class BootPolicy:
    """A board's A/B layout policy; the geometry comes from its chip."""
    reservation: int                 # bootloader code-size limit
    product: int
    otp_emulator: int = 0            # bank-B OTP emulator size, 0 for none
    second_core: str | None = None   # a second core's image at bank B's start


@dataclass
class BuildPart:
    """Board code for the build, paths relative to the board directory."""
    hal: list[str] = field(default_factory=list)       # family HAL components
    sources: list[str] = field(default_factory=list)
    includes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)


@dataclass
class BoardBuild:
    """How Tasuki builds a board (docs/spec/targets.md, "Board builds")."""
    base: BuildPart
    linker_script: str
    system_source: str | None            # CubeMX system file, vector-table patched
    features: dict[str, BuildPart]       # added when the feature is selected
    startup: str = ""                    # the startup file (the bootloader's too)


@dataclass
class Led:
    name: str
    pin: str
    active_high: bool


@dataclass
class Board:
    name: str
    chip: str
    directory: str           # the board directory, relative to ROOT when inside it
    io: str                  # its board.io.yaml
    leds: list[Led]
    button: Led
    console: dict[str, dict[str, str]]
    unsupported: dict[str, str]      # features this board refuses, with the reason
    bootloader: BootPolicy | None
    build: BoardBuild
    location: Location

    @property
    def in_tasuki(self) -> bool:
        """A Tasuki board (platform/*/boards/), not an app's own."""
        return not Path(self.directory).is_absolute()


@dataclass
class Feature:
    name: str
    stm32: bool = False
    features: list[str] = field(default_factory=list)
    peripherals: list[str] = field(default_factory=list)
    stm32_features: list[str] = field(default_factory=list)
    requires_any: list[list[str]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    bootloader: bool = False
    boards: list[str] | None = None
    implied_by: list[str] = field(default_factory=list)   # binding compatibles


@dataclass
class Fixture:
    name: str
    board: str
    io: Path | None          # IO description added to the build's, if any
    has: list[str]           # facts no binding expresses (a cable, a card in a reader)
    location: Location
    peer: str | None = None  # the other board of a two-board bench
    devices: dict[str, dict] = field(default_factory=dict)   # from its IO file

    @property
    def facts(self) -> list[str]:
        """What tests and components key on: `has`, plus each described
        device's model (`solomon/ssd1306` gives `ssd1306`), or
        `remote-<model>` for a device reached through a remote bus."""
        remote_buses = {name for name, body in self.devices.items()
                        if isinstance(body, dict) and body.get("compatible") == "tasuki/remote-bus"}
        found = list(self.has)
        for name, body in self.devices.items():
            if not isinstance(body, dict) or "/" not in str(body.get("compatible", "")):
                continue
            model = str(body["compatible"]).split("/", 1)[1]
            bus = body.get("bus")
            bus_name = (re.split(r"[\s@.]", bus.strip(), maxsplit=1)[0]
                        if isinstance(bus, str) else None)
            fact = f"remote-{model}" if bus_name in remote_buses else model
            if fact not in found:
                found.append(fact)
        return found


@dataclass
class Targets:
    families: dict[str, Family]
    chips: dict[str, Chip]
    boards: dict[str, Board]
    features: dict[str, Feature]      # in resolved order
    fixtures: dict[str, Fixture] = field(default_factory=dict)
    inputs: list[Path] = field(default_factory=list)   # every description read


@dataclass
class Resolved:
    platform: str                     # host, fake, or the chip family (stm32h5...)
    features: list[str]
    sources: dict[str, str] = field(default_factory=dict)   # why each feature is in
    board: Board | None = None
    chip: Chip | None = None
    family: Family | None = None
    fixture: Fixture | None = None


# ----- small typed readers ---------------------------------------------------
def _need(node: Mapping, key: str, what: str) -> Node:
    value = node.get(key)
    if value is None:
        raise error(node.location, f"{what} needs '{key}'")
    return value


def _text(node: Node) -> str:
    return scalar(node).value


def _name(node: Node, what: str) -> str:
    text = _text(node)
    if not _NAME.match(text):
        raise error(node.location, f"invalid {what} '{text}' (lower case, digits and '-')")
    return text


def _typed(node: Node, kind: str):
    return check(PropertySpec("value", kind, node.location), node, None)


def _integer(node: Node) -> int:
    text = _text(node)
    try:
        return int(text, 0)
    except ValueError:
        raise error(node.location, f"expected an integer, got '{text}'") from None


def _bytes(node: Node) -> int:
    value = _typed(node, "information")
    if value.value.denominator != 1:
        raise error(node.location, "expected a whole number of bytes")
    return int(value.value)


def _symbols(node: Node, pattern: re.Pattern, what: str) -> list[str]:
    result = []
    for item in sequence(node, f"list of {what}").items:
        text = _text(item)
        if not pattern.match(text):
            raise error(item.location, f"invalid {what} '{text}'")
        if text in result:
            raise error(item.location, f"duplicate {what} '{text}'")
        result.append(text)
    return result


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _document(path: Path, schema: str, key: str, named_by_directory: bool = False) -> Mapping:
    root = mapping(load_file(path, _display(path)), "description")
    fmt = root.get("schema")
    if fmt is None or _text(fmt) != schema:
        raise error(root.location, f"needs 'schema: {schema}'")
    name = _need(root, key, schema)
    expected, what = (path.parent.name, "directory") if named_by_directory else (path.stem, "file")
    if _text(name) != expected:
        raise error(name.location, f"{key} '{_text(name)}' must match the {what} name '{expected}'")
    return root


# ----- descriptions ----------------------------------------------------------
def _family(path: Path) -> Family:
    root = _document(path, "tasuki-family/1", "family")
    known_keys(root, ("schema", "family", "platform", "vendor", "programmer"), "family")
    return Family(path.stem, _text(_need(root, "platform", "family")),
                  _text(_need(root, "vendor", "family")),
                  _text(_need(root, "programmer", "family")), root.location)


def _core(node: Node) -> Core:
    body = mapping(node, "core")
    known_keys(body, ("cpu", "fpu", "max_clock"), "core")
    cpu, fpu = _text(_need(body, "cpu", "core")), _text(_need(body, "fpu", "core"))
    if cpu not in CPUS:
        raise error(body.get("cpu").location, f"unknown cpu '{cpu}' (one of: {', '.join(CPUS)})")
    if fpu not in FPUS:
        raise error(body.get("fpu").location, f"unknown fpu '{fpu}' (one of: {', '.join(FPUS)})")
    return Core(cpu, fpu, _typed(_need(body, "max_clock", "core"), "frequency"))


def _chip(path: Path) -> Chip:
    root = _document(path, "tasuki-chip/1", "chip")
    known_keys(root, ("schema", "chip", "family", "cores", "cmsis", "memory", "peripherals",
                      "pins", "io"), "chip")
    io = root.get("io")
    if io is not None:
        compatible = mapping(io, "chip io section").get("compatible")
        if compatible is None or _text(compatible) != f"st/{path.stem}":
            raise error(io.location, f"io.compatible must be 'st/{path.stem}'")
    cores = {key.value: _core(value)
             for key, value in mapping(_need(root, "cores", "chip"), "cores").entries}
    if "main" not in cores:
        raise error(root.get("cores").location, "cores needs 'main' (the application core)")
    cmsis = mapping(_need(root, "cmsis", "chip"), "cmsis")
    known_keys(cmsis, ("define",), "cmsis")
    memory = mapping(_need(root, "memory", "chip"), "memory")
    known_keys(memory, ("flash", "ram"), "memory")
    flash_node = mapping(_need(memory, "flash", "memory"), "flash")
    known_keys(flash_node, ("base", "size", "banks", "sector", "program_unit",
                            "operation_timeout"), "flash")
    timeout = _typed(_need(flash_node, "operation_timeout", "flash"), "time")
    flash = Flash(_integer(_need(flash_node, "base", "flash")),
                  _bytes(_need(flash_node, "size", "flash")),
                  _integer(_need(flash_node, "banks", "flash")),
                  _bytes(_need(flash_node, "sector", "flash")),
                  _bytes(_need(flash_node, "program_unit", "flash")),
                  int(timeout.value * 1_000_000))
    if flash.banks not in (1, 2) or flash.size % (flash.banks * flash.sector):
        raise error(flash_node.location, "flash size must be whole sectors in 1 or 2 banks")
    ram = []
    for item in sequence(_need(memory, "ram", "memory"), "list of RAM regions").items:
        region = mapping(item, "RAM region")
        known_keys(region, ("name", "base", "size"), "RAM region")
        ram.append(Region(_text(_need(region, "name", "RAM region")),
                          _integer(_need(region, "base", "RAM region")),
                          _bytes(_need(region, "size", "RAM region"))))
    return Chip(path.stem, _name(_need(root, "family", "chip"), "family"), cores,
                _text(_need(cmsis, "define", "cmsis")), flash, ram,
                _symbols(_need(root, "peripherals", "chip"), _IDENT, "peripheral"),
                root.location)


def _led(node: Node, what: str) -> Led:
    body = mapping(node, what)
    known_keys(body, ("name", "pin", "active"), what)
    pin = _text(_need(body, "pin", what))
    if not _PIN.match(pin):
        raise error(body.get("pin").location, f"invalid pin '{pin}'")
    active = _text(_need(body, "active", what))
    if active not in ("high", "low"):
        raise error(body.get("active").location, "active must be high or low")
    return Led(_text(_need(body, "name", what)), pin, active == "high")


def _boot_policy(node: Node) -> BootPolicy | None:
    if isinstance(node, Scalar):
        if boolean(node):
            raise error(node.location, "bootloader: true needs a policy mapping "
                        "(reservation, product, ...); use false for none")
        return None
    body = mapping(node, "bootloader policy")
    known_keys(body, ("reservation", "product", "otp_emulator", "second_core"),
               "bootloader policy")
    policy = BootPolicy(_bytes(_need(body, "reservation", "bootloader policy")),
                        _integer(_need(body, "product", "bootloader policy")))
    if "otp_emulator" in body:
        policy.otp_emulator = _bytes(body.get("otp_emulator"))
    if "second_core" in body:
        policy.second_core = _text(body.get("second_core"))
    return policy


def _board(path: Path) -> Board:
    root = _document(path, "tasuki-board/1", "board", named_by_directory=True)
    known_keys(root, ("schema", "board", "chip", "leds", "button", "console",
                      "features", "bootloader", "build"), "board")
    directory = path.parent
    if not (directory / "board.io.yaml").is_file():
        raise error(root.location, f"board directory '{_display(directory)}' has no board.io.yaml")
    if directory.is_relative_to(PLATFORM):  # a Tasuki board; an app's stays absolute
        directory = directory.relative_to(ROOT)
    console = {}
    for key, value in mapping(root.get("console") or Mapping(root.location), "console").entries:
        body = mapping(value, f"console port '{key.value}'")
        known_keys(body, ("instance", "tx", "rx"), f"console port '{key.value}'")
        console[key.value] = {name.value: _text(item) for name, item in body.entries}
    features = mapping(root.get("features") or Mapping(root.location), "board features")
    if "default" in features:
        raise error(features.key("default").location,
                    "board features.default was removed: an app lists its own features "
                    "(docs/spec/apps.md#feature-resolution)")
    known_keys(features, ("unsupported",), "board features")
    unsupported = {key.value: _text(value) for key, value in
                   mapping(features.get("unsupported") or Mapping(features.location),
                           "unsupported features").entries}
    build = _board_build(_need(root, "build", "board"), path.parent)
    return Board(path.parent.name, _name(_need(root, "chip", "board"), "chip"),
                 str(directory), str(directory / "board.io.yaml"),
                 [_led(item, "LED") for item in sequence(_need(root, "leds", "board")).items],
                 _led(_need(root, "button", "board"), "button"), console, unsupported,
                 _boot_policy(_need(root, "bootloader", "board")), build, root.location)


def _build_part(node: Node, what: str, directory: Path, extra=()) -> BuildPart:
    body = mapping(node, what)
    known_keys(body, ("hal", "sources", "includes", "defines") + tuple(extra), what)

    def items(key: str) -> list[str]:
        if key not in body:
            return []
        return [_text(item) for item in sequence(body.get(key), f"{what} {key}").items]

    part = BuildPart(items("hal"), items("sources"), items("includes"), items("defines"))
    for key, kind in (("sources", "is_file"), ("includes", "is_dir")):
        for relative in getattr(part, key):
            if not getattr(directory / relative, kind)():
                raise error(body.get(key).location, f"{what}: '{relative}' does not exist in "
                            f"{_display(directory)}")
    return part


def _board_build(node: Node, directory: Path) -> BoardBuild:
    body = mapping(node, "board build")
    base = _build_part(body, "board build", directory,
                       ("linker_script", "system_source", "startup", "features"))
    linker = _text(_need(body, "linker_script", "board build"))
    system = _text(body.get("system_source")) if "system_source" in body else None
    startup = _text(_need(body, "startup", "board build"))
    for relative, key in ((linker, "linker_script"), (system, "system_source"),
                          (startup, "startup")):
        if relative is not None and not (directory / relative).is_file():
            raise error(body.get(key).location, f"board build: '{relative}' does not exist in "
                        f"{_display(directory)}")
    features = {key.value: _build_part(value, f"board build feature '{key.value}'", directory)
                for key, value in mapping(body.get("features") or Mapping(body.location),
                                          "board build features").entries}
    return BoardBuild(base, linker, system, features, startup)


def _fixture(path: Path) -> Fixture:
    root = _document(path, "tasuki-fixture/1", "fixture")
    known_keys(root, ("schema", "fixture", "board", "peer", "io", "has"), "fixture")
    io = None
    if "io" in root:
        io = path.parent / _text(root.get("io"))
        if not io.is_file():
            raise error(root.get("io").location, f"io '{_text(root.get('io'))}' does not exist")
    has = ([_name(item, "fixture fact") for item in sequence(root.get("has")).items]
           if "has" in root else [])
    return Fixture(path.stem, _name(_need(root, "board", "fixture"), "board"), io, has,
                   root.location,
                   _name(root.get("peer"), "board") if "peer" in root else None,
                   _devices(io))


def _features(path: Path) -> tuple[dict[str, Feature], list[str]]:
    root = mapping(load_file(path, _display(path)), "features file")
    if "default_host" in root:
        raise error(root.key("default_host").location,
                    "default_host was removed: a build lists its own features")
    known_keys(root, ("schema", "features"), "features file")
    if _text(_need(root, "schema", "features file")) != "tasuki-features/1":
        raise error(root.location, "needs 'schema: tasuki-features/1'")

    def names(node: Node | None) -> list[str]:
        return [] if node is None else [_name(item, "feature") for item in sequence(node).items]

    result: dict[str, Feature] = {}
    for key, value in mapping(_need(root, "features", "features file"), "features").entries:
        body = mapping(value, f"feature '{key.value}'")
        known_keys(body, ("stm32", "requires", "stm32_requires", "requires_any", "conflicts",
                          "bootloader", "boards", "implied_by"), f"feature '{key.value}'")
        feature = Feature(_name(key, "feature"))
        feature.stm32 = boolean(body.get("stm32")) if "stm32" in body else False
        feature.bootloader = boolean(body.get("bootloader")) if "bootloader" in body else False
        for field_name, target, allowed in (("requires", "features", ("features", "peripherals")),
                                            ("stm32_requires", "stm32_features", ("features",))):
            if field_name in body:
                req = mapping(body.get(field_name), field_name)
                known_keys(req, allowed, field_name)
                if field_name == "requires":
                    feature.features = names(req.get("features"))
                    if "peripherals" in req:
                        feature.peripherals = _symbols(req.get("peripherals"), _IDENT,
                                                       "peripheral")
                else:
                    feature.stm32_features = names(req.get("features"))
        if "requires_any" in body:
            feature.requires_any = [names(item)
                                    for item in sequence(body.get("requires_any")).items]
        feature.conflicts = names(body.get("conflicts"))
        if "boards" in body:
            feature.boards = names(body.get("boards"))
        if "implied_by" in body:
            feature.implied_by = [_text(item) for item in sequence(body.get("implied_by")).items]
        result[feature.name] = feature
    for feature in result.values():
        for other in (feature.features + feature.stm32_features + feature.conflicts
                      + [f for group in feature.requires_any for f in group]):
            if other not in result:
                raise error(root.location, f"feature '{feature.name}' names unknown feature "
                            f"'{other}'")
    return result


def is_board_path(value: str) -> bool:
    """A board given as a directory (an app's own board), not a name: Tasuki
    board names never contain '/'."""
    return "/" in value


def board_name(value: str) -> str:
    """The board a `board` value names: a name, or a directory's name."""
    return Path(value.rstrip("/")).name if is_board_path(value) else value


def load_for(*values: str | Path | None) -> Targets:
    """load(), adding each value that is a board directory (an app's own
    board; relative paths from the current directory)."""
    return load(boards=[Path(value).resolve() for value in values
                        if value and is_board_path(str(value))])


def load(root: Path = TARGETS, platform: Path = PLATFORM,
         boards: Iterable[Path] = ()) -> Targets:
    """Read and cross-check every description under `root`, the board
    descriptions under `platform` (<vendor>/boards/<board>/board.yaml), and
    each board directory in `boards` (an app's own boards)."""
    problems: list = []
    board_files = sorted(platform.glob("*/boards/*/board.yaml"))
    tasuki_boards = {path.parent.name for path in board_files}
    for directory in dict.fromkeys(Path(item) for item in boards):
        if not (directory / "board.yaml").is_file():
            problems.append(error(None, f"board directory '{_display(directory)}' has no "
                                  "board.yaml").diagnostics[0])
        elif directory.name in tasuki_boards:
            problems.append(error(None, f"board directory '{_display(directory)}' has the name "
                                  f"of a Tasuki board, '{directory.name}': name it "
                                  "differently").diagnostics[0])
        else:
            board_files.append(directory / "board.yaml")

    def each(directory: str, reader):
        found = {}
        for path in sorted((root / directory).glob("*.yaml")):
            try:
                found[path.stem] = reader(path)
            except IoError as problem:
                problems.extend(problem.diagnostics)
        return found

    families = each("families", _family)
    chips = each("chips", _chip)
    boards = {}
    for path in board_files:
        try:
            boards[path.parent.name] = _board(path)
        except IoError as problem:
            problems.extend(problem.diagnostics)
    fixtures = {}
    for path in sorted((root / "fixtures").glob("*.yaml")):
        if path.name.endswith(".io.yaml"):
            continue  # a fixture's IO additions, read by the IO checker
        try:
            fixtures[path.stem] = _fixture(path)
        except IoError as problem:
            problems.extend(problem.diagnostics)
    failed = {path.stem for path in (root / "chips").glob("*.yaml")} - set(chips)
    try:
        features = _features(root / "features.yaml")
    except IoError as problem:
        problems.extend(problem.diagnostics)
        features = {}
    for board in boards.values():
        if board.chip in chips and board.bootloader is not None:
            try:
                boot_layout(chips[board.chip], board.bootloader)
            except ValueError as problem:
                problems.append(error(board.location, f"board '{board.name}': "
                                      f"{problem}").diagnostics[0])
            if (board.bootloader.second_core is not None
                    and board.bootloader.second_core not in chips[board.chip].cores):
                problems.append(error(board.location, f"board '{board.name}': chip has no "
                                      f"core '{board.bootloader.second_core}'").diagnostics[0])
    for chip in chips.values():
        if chip.family not in families:
            problems.append(error(chip.location, f"chip '{chip.name}' names unknown family "
                                  f"'{chip.family}'").diagnostics[0])
    for board in boards.values():
        if board.chip not in chips and board.chip not in failed:
            problems.append(error(board.location, f"board '{board.name}' names unknown chip "
                                  f"'{board.chip}'").diagnostics[0])
        for name in list(board.unsupported) + list(board.build.features):
            if features and name not in features:
                problems.append(error(board.location, f"board '{board.name}' names unknown "
                                      f"feature '{name}'").diagnostics[0])
    for fixture in fixtures.values():
        for what, name in (("board", fixture.board), ("peer", fixture.peer)):
            if name is not None and name not in boards:
                problems.append(error(fixture.location, f"fixture '{fixture.name}' names unknown "
                                      f"{what} '{name}'").diagnostics[0])
    for feature in features.values():
        for name in feature.boards or []:
            if name not in boards:
                problems.append(error(None, f"feature '{feature.name}' names unknown board "
                                      f"'{name}'").diagnostics[0])
    if problems:
        raise IoError(problems)
    inputs = sorted(path for directory in ("families", "chips", "fixtures")
                    for path in (root / directory).glob("*.yaml")) + board_files + [
                        root / "features.yaml"] + [
                        Path(board.directory) / "board.io.yaml" for board in boards.values()
                        if not board.in_tasuki]
    return Targets(families, chips, boards, features, fixtures, inputs)


# ----- resolution ------------------------------------------------------------
def resolve(targets: Targets, platform: str, board_name: str | None, requested: list[str],
            bootloader: bool, fixture_name: str | None = None,
            sources: dict[str, str] | None = None) -> Resolved:
    """Resolve a build request; raises IoError listing every problem.

    `requested` is the whole list (nothing is added by default); `sources`
    says where each requested feature came from, for reports. Each selected
    feature's required features are added, recorded as "required by ...".
    """
    problems: list[str] = []
    stm32 = platform == "stm32"
    board = chip = family = fixture = None
    if stm32:
        if board_name not in targets.boards:
            raise IoError([error(None, f"unknown board '{board_name}' (one of: "
                                 f"{', '.join(sorted(targets.boards))})").diagnostics[0]])
        board = targets.boards[board_name]
        chip = targets.chips[board.chip]
        family = targets.families[chip.family]
        if bootloader and board.bootloader is None:
            problems.append(f"{board.name} has no bootloader or A/B layout yet; "
                            "use -Dbootloader=false")
    elif platform not in ("host", "fake"):
        raise IoError([error(None, f"unknown platform '{platform}'").diagnostics[0]])
    if fixture_name:
        if fixture_name not in targets.fixtures:
            problems.append(f"unknown fixture '{fixture_name}' (one of: "
                            f"{', '.join(sorted(targets.fixtures))})")
        else:
            fixture = targets.fixtures[fixture_name]
            if not stm32:
                problems.append(f"fixture {fixture.name} needs an STM32 build")
            elif fixture.board != board.name:
                problems.append(f"fixture {fixture.name} is on {fixture.board}, not {board.name}")
    why = dict(sources or {})
    wanted: list[str] = []
    for name in requested:
        if name == "default":
            problems.append("`default` was removed: name the features "
                            "(docs/spec/targets.md#resolution)")
        elif name not in targets.features:
            problems.append(f"unknown feature '{name}'")
        elif name not in wanted:
            wanted.append(name)
            why.setdefault(name, "requested")
    # A feature brings the features it requires (tcp needs net).
    pending = list(wanted)
    while pending:
        name = pending.pop(0)
        rule = targets.features[name]
        for other in rule.features + (rule.stm32_features if stm32 else []):
            if other not in wanted:
                wanted.append(other)
                why[other] = f"required by {name}"
                pending.append(other)
    features = [name for name in targets.features if name in wanted]
    for name in features:
        rule = targets.features[name]
        if rule.stm32 and not stm32:
            problems.append(f"Feature {name} requires an STM32 build (-Dplatform=stm32)")
        if board is not None:
            if rule.boards is not None and board.name not in rule.boards:
                problems.append(f"Feature {name} is not supported on {board.name} "
                                f"(supported: {', '.join(rule.boards)})")
            if name in board.unsupported:
                problems.append(f"Feature {name} is not supported on {board.name}: "
                                f"{board.unsupported[name]}")
            for peripheral in rule.peripherals:
                if peripheral not in chip.peripherals:
                    problems.append(f"Feature {name} needs {peripheral}; {chip.name} has none")
        if rule.requires_any and not any(all(f in features for f in group)
                                         for group in rule.requires_any):
            options = " or ".join("+".join(group) for group in rule.requires_any)
            problems.append(f"Feature {name} needs one of: {options}")
        for other in rule.conflicts:
            if other in features:
                problems.append(f"Features {name} and {other} are mutually exclusive")
        if rule.bootloader and not bootloader:
            problems.append(f"Feature {name} requires -Dbootloader=true")
    if problems:
        raise IoError([error(None, problem).diagnostics[0] for problem in problems])
    return Resolved(family.name if family else platform, features,
                    {name: why[name] for name in features}, board, chip, family, fixture)


def unavailable(targets: Targets, board: Board) -> dict[str, str]:
    """Features a board refuses, each with the reason: its own `unsupported`
    list, peripherals its chip lacks, and features limited to other boards."""
    chip = targets.chips[board.chip]
    refused: dict[str, str] = {}
    for name, rule in targets.features.items():
        missing = [p for p in rule.peripherals if p not in chip.peripherals]
        if name in board.unsupported:
            refused[name] = board.unsupported[name]
        elif missing:
            refused[name] = f"{chip.name} has no {', '.join(missing)}"
        elif rule.boards is not None and board.name not in rule.boards:
            refused[name] = f"only on {', '.join(rule.boards)}"
        elif rule.bootloader and board.bootloader is None:
            refused[name] = "needs a bootloader layout"
    return refused


# ----- applications (docs/spec/apps.md) ------------------------------------
DEFAULT_BOARD = "nucleo-h563zi"


@dataclass
class AppRequest:
    """An application description's `target:` section."""
    platform: str              # stm32, host or fake
    board: str | None          # the board's name
    fixture: str | None
    features: list[str]
    bootloader: bool
    board_directory: Path | None = None   # an app's own board (`board:` a path)


def app_request(path: Path) -> AppRequest:
    """Read `target:` from an app description (app.io.yaml), or from a
    description it includes (a variant that overlays the app's own)."""
    root = mapping(load_file(path, _display(path)), "app description")
    if "target" not in root:
        for item in sequence(root.get("include")).items if "include" in root else []:
            included = path.parent / _text(item)
            if included.is_file():
                return app_request(included)
        raise error(root.location, "an app description needs a 'target:' section "
                    "(board, or platform: host)")
    body = mapping(root.get("target"), "target")
    if "derive_features" in body:
        raise error(body.key("derive_features").location,
                    "derive_features was removed: features always follow from the devices "
                    "present for the build; choose nodes with `when:` "
                    "(docs/spec/apps.md#features-from-devices)")
    known_keys(body, ("board", "platform", "fixture", "features", "bootloader"), "target")
    board, board_directory = None, None
    if "board" in body and is_board_path(_text(body.get("board"))):
        # An app's own board: a directory, relative to this description.
        board_directory = (path.parent / _text(body.get("board"))).resolve()
        board = board_directory.name
        if not _NAME.match(board):
            raise error(body.get("board").location, f"board directory '{board}' must be named "
                        "like a board (lower case, digits and '-')")
    elif "board" in body:
        board = _name(body.get("board"), "board")
    platform = _text(body.get("platform")) if "platform" in body else None
    if board and platform and platform != "stm32":
        raise error(body.location, f"target names board {board} but platform {platform}")
    if platform not in (None, "stm32", "host", "fake"):
        raise error(body.get("platform").location,
                    f"unknown platform '{platform}' (stm32, host or fake)")
    platform = platform or ("stm32" if board else "host")
    features = ([_name(item, "feature") for item in sequence(body.get("features")).items]
                if "features" in body else [])
    return AppRequest(platform, board, _name(body.get("fixture"), "fixture")
                      if "fixture" in body else None, features,
                      boolean(body.get("bootloader")) if "bootloader" in body else False,
                      board_directory)


def _devices(path: Path | None, seen: set[Path] | None = None) -> dict[str, dict]:
    """A description's devices, after those of the descriptions it includes
    (a variant's own devices win). The IO checker reports include errors."""
    if path is None:
        return {}
    seen = set() if seen is None else seen
    path = path.resolve()
    if path in seen:
        return {}
    seen.add(path)
    root = to_python(load_file(path, _display(path)))
    devices: dict[str, dict] = {}
    for name in root.get("include") or []:
        included = path.parent / str(name)
        if "$" not in str(name) and included.is_file():
            devices.update(_devices(included, seen))
    devices.update(root.get("devices") or {})
    return devices


def with_requirements(targets: Targets, names, stm32: bool) -> list[str]:
    """`names` plus every feature they require, transitively."""
    found = [name for name in names if name in targets.features]
    pending = list(found)
    while pending:
        rule = targets.features[pending.pop(0)]
        for other in rule.features + (rule.stm32_features if stm32 else []):
            if other not in found:
                found.append(other)
                pending.append(other)
    return found


_TESTED = re.compile(r"\bfeatures\s+has\s+([a-z][a-z0-9-]*)")


def implied_features(targets: Targets, app: Path, board: Board | None,
                     fixture: Fixture | None, base: list[str] | None = None) -> dict[str, str]:
    """Features the devices present need (the app's, the fixture's and the
    board's own, apart from its `optional` buses), each with why.

    The description is resolved as the IO checker will resolve it (`when:`
    conditions and overlays applied) for the features so far, and the
    features its present devices need are added, until nothing changes. A
    device needs the feature its binding implies (`implied_by`), and so does
    every board node it refers to, transitively. A reference to a node that
    a `when: features has X` condition removed adds X: `port0: vcp` turns on
    `uart`, which brings the board's `vcp`. Devices removed by their own
    `when:` need nothing. Returned in resolved order."""
    from .resolve import resolve as resolve_io   # the IO checker's resolver

    by_compatible = {compatible: name for name, feature in targets.features.items()
                     for compatible in feature.implied_by}
    board_io = (ROOT / board.io).resolve() if board else None
    includes = ([ROOT / board.io] if board else []) + (
        [fixture.io] if fixture and fixture.io else [])
    stm32 = board is not None
    features = with_requirements(targets, base or [], stm32)
    implied: dict[str, str] = {}

    def references(body) -> list[str]:
        found = []
        values = body.values() if isinstance(body, dict) else body
        for value in values:
            if isinstance(value, str):
                found.append(re.split(r"[\s@.]", value.strip(), maxsplit=1)[0])
            elif isinstance(value, (dict, list)):
                found += references(value)
        return found

    for _ in range(len(targets.features) + 1):
        assignment: dict[str, object] = {"features": list(features)}
        if board is not None:
            assignment["board"] = board.name
        description = resolve_io(app, assignment, includes)
        nodes, removed = description.nodes, description.removed
        found: dict[str, str] = {}
        # Every device present is a root, the board's own included (a product
        # board's on-board display or card reader), except the board's
        # `optional` buses, which only what uses them brings in.
        # The app's and fixture's devices first, each followed to the board
        # nodes it uses, so a feature names the device that uses a board node
        # ("implied by vcp, via console"); then the board's own devices.
        def on_board(node) -> bool:
            return board_io is not None and (ROOT / node.location.file).resolve() == board_io

        groups = ([path for path, node in nodes.items() if not on_board(node)],
                  [path for path, node in nodes.items() if on_board(node)
                   and ("optional" not in node.entries
                        or to_python(node.entries["optional"].value) is not True)])
        seen: set[str] = set()
        for roots in groups:
            pending = [(path, path) for path in roots]   # (node, the device that reached it)
            while pending:
                path, origin = pending.pop(0)
                via = "" if path == origin else f", via {origin}"
                if path in removed:
                    for name in _TESTED.findall(removed[path].when or ""):
                        found.setdefault(name, f"needed by {path} (when: {removed[path].when}){via}")
                    continue
                if path in seen or path not in nodes:
                    continue
                seen.add(path)
                node = nodes[path]
                feature = by_compatible.get(node.compatible)
                if feature:
                    found.setdefault(feature, f"implied by {path} ({node.compatible}){via}")
                body = {name: to_python(entry.value) for name, entry in node.entries.items()}
                pending += [(ref, origin) for ref in references(body) if ref != path]
        new = [name for name in found if name in targets.features and name not in features
               and name not in implied]
        for name, why in found.items():
            # A device's binding explains a feature better than the condition
            # that first asked for it.
            if name in targets.features and (name not in implied or (
                    implied[name].startswith("needed by") and why.startswith("implied by"))):
                implied[name] = why
        if not new:
            break
        features = with_requirements(targets, features + new, stm32)
    return {name: implied[name] for name in targets.features if name in implied}


def meson_lines(targets: Targets, resolved: Resolved) -> list[str]:
    """`key value` lines for meson.build; a key repeats for list values.
    `input` lines name every description, so Meson reconfigures on edits."""
    lines = [f"input {path}" for path in targets.inputs]
    lines.append(f"platform {resolved.platform}")
    lines += [f"feature {name}" for name in resolved.features]
    lines += [f"feature_source {name} {resolved.sources[name]}" for name in resolved.features
              if name in resolved.sources]
    if resolved.board is not None:
        chip, board = resolved.chip, resolved.board
        lines += [f"cpu_flag {flag}" for flag in chip.cores["main"].flags()]
        lines.append(f"float_abi {chip.cores['main'].float_abi()}")
        lines += [f"board {board.name}", f"board_io {ROOT / board.io}",
                  f"cmsis_define {chip.cmsis_define}", f"board_directory {board.directory}",
                  f"chip {chip.name}", f"programmer {resolved.family.programmer}"]
        # The chip's memory map for C++, so family code needs no part's
        # numbers (the main RAM is the first region).
        ram = chip.ram[0]
        lines += [f"memory_define TASUKI_FLASH_BASE=0x{chip.flash.base:08x}u",
                  f"memory_define TASUKI_FLASH_SIZE=0x{chip.flash.size:x}u",
                  f"memory_define TASUKI_FLASH_BANK_SIZE=0x{chip.flash.size // chip.flash.banks:x}u",
                  f"memory_define TASUKI_FLASH_SECTOR_SIZE=0x{chip.flash.sector:x}u",
                  f"memory_define TASUKI_RAM_BASE=0x{ram.base:08x}u",
                  f"memory_define TASUKI_RAM_END=0x{ram.base + ram.size:08x}u"]
        lines += _build_lines(board.build, resolved.features)
    if resolved.fixture is not None:
        lines.append(f"fixture {resolved.fixture.name}")
        if resolved.fixture.io is not None:
            lines.append(f"fixture_io {resolved.fixture.io}")
        lines += [f"fixture_has {fact}" for fact in resolved.fixture.facts]
    return lines


def _build_lines(build: BoardBuild, features: list[str]) -> list[str]:
    """The board's build (board_* lines, paths relative to its directory): the
    base part, then each selected feature's part in feature order."""
    parts = [build.base] + [build.features[name] for name in features if name in build.features]
    lines = [f"board_linker_script {build.linker_script}"]
    if build.system_source is not None:
        lines.append(f"board_system_source {build.system_source}")
    if build.startup is not None:
        lines.append(f"board_startup {build.startup}")
    for key in ("hal", "sources", "includes", "defines"):
        # The startup file is a source of the firmware too, compiled first.
        seen: list[str] = [build.startup] if key == "sources" else []
        for part in parts:
            seen += [item for item in getattr(part, key) if item not in seen]
        lines += [f"board_{key} {item}" for item in seen]
    return lines


def header(targets: Targets, board_name: str) -> str:
    """target.hpp: the board's facts for C++ (LEDs, button, names).

    Pins are macros because CMSIS ports (GPIOB...) are casts, not constant
    expressions; board code fills its own tables from them, which keeps the
    generated code identical to hand-written tables. Include it after the
    device HAL header (the board's main.h)."""
    board = targets.boards[board_name]
    chip = targets.chips[board.chip]

    def port(pin: str) -> str:
        return f"GPIO{pin[1]}"

    def bit(pin: str) -> str:
        return f"GPIO_PIN_{int(pin[2:])}"

    led_names = ", ".join(led.name for led in board.leds)
    active = all(led.active_high for led in board.leds)
    lines = [
        "#pragma once",
        f"// Generated by tools/target.py from {board.directory}/board.yaml and",
        f"// targets/chips/{chip.name}.yaml. Do not edit.",
        "// Include after the device HAL header: the pin macros use GPIOx and GPIO_PIN_x.",
        "#include <cstddef>",
        "",
        "namespace target {",
        f'  inline constexpr const char* kBoard = "{board.name}";',
        f'  inline constexpr const char* kChip = "{chip.name}";',
        f"  inline constexpr std::size_t kLedCount = {len(board.leds)};",
        f"  inline constexpr bool kLedsActiveHigh = {'true' if active else 'false'};",
        f"  inline constexpr bool kButtonActiveHigh = "
        f"{'true' if board.button.active_high else 'false'};",
        "}  // namespace target",
        "",
        f"// {led_names}, in `board led` order.",
        "#define TARGET_LED_PORTS " + ", ".join(port(led.pin) for led in board.leds),
        "#define TARGET_LED_PINS " + ", ".join(bit(led.pin) for led in board.leds),
        f"// {board.button.name}",
        f"#define TARGET_BUTTON_PORT {port(board.button.pin)}",
        f"#define TARGET_BUTTON_PIN {bit(board.button.pin)}",
        "",
    ] + _boot_uart_lines(board)
    return "\n".join(lines)


# The bootloader's log UART: the board's `vcp` console when it is one of these
# H5 instances, whose transmit pin is alternate function 7 and whose clock
# enable is named here (RM0481). Any other board's bootloader does not log.
_BOOT_UARTS = {"USART1": "RCC->APB2ENR |= RCC_APB2ENR_USART1EN",
               "USART2": "RCC->APB1LENR |= RCC_APB1LENR_USART2EN",
               "USART3": "RCC->APB1LENR |= RCC_APB1LENR_USART3EN"}


def _boot_uart_lines(board: Board) -> list[str]:
    vcp = board.console.get("vcp", {})
    instance, tx = vcp.get("instance"), vcp.get("tx")
    if instance not in _BOOT_UARTS or not tx:
        return ["// No bootloader log UART: the board's vcp console is not USART1-3.", ""]
    return [
        f"// The bootloader's log UART: the vcp console, {instance} transmitting on {tx}.",
        f"#define TARGET_BOOT_UART {instance}",
        f"#define TARGET_BOOT_UART_ENABLE() ({_BOOT_UARTS[instance]})",
        f"#define TARGET_BOOT_UART_TX_PORT GPIO{tx[1]}",
        f"#define TARGET_BOOT_UART_TX_PORT_ENABLE() (RCC->AHB2ENR |= RCC_AHB2ENR_GPIO{tx[1]}EN)",
        f"#define TARGET_BOOT_UART_TX_PIN {int(tx[2:])}u",
        "#define TARGET_BOOT_UART_TX_AF 7u",
        "",
    ]


def boot_layout(chip: Chip, policy: BootPolicy) -> dict:
    """The A/B layout a chip's flash gives under a board's policy.

    Rule: the bootloader's area rounds its reservation up to whole sectors;
    each bank then holds a metadata sector followed by one image slot, and
    bank B's leading area (the same size) holds the OTP emulator or a second
    core's image. Needs two banks: single-bank parts would split one bank,
    which is not built yet."""
    flash = chip.flash
    if flash.banks != 2:
        raise ValueError(f"{chip.name} has {flash.banks} flash bank(s); the A/B rule needs two")
    bank = flash.size // flash.banks
    prefix = -(-policy.reservation // flash.sector) * flash.sector
    slot_size = bank - prefix - flash.sector
    if slot_size <= 0:
        raise ValueError(f"{chip.name}'s {bank // 1024} KiB banks leave no room for a slot "
                         f"after a {prefix // 1024} KiB bootloader area and a metadata sector")
    if policy.otp_emulator > prefix or (policy.second_core and flash.sector > prefix):
        raise ValueError("bank B's leading area is smaller than what it must hold")
    metadata = [flash.base + prefix, flash.base + bank + prefix]
    return {
        "bank_size": bank, "boot_reservation": policy.reservation,
        "boot_erase_reservation": prefix, "slot_size": slot_size,
        "slots": [address + flash.sector for address in metadata], "metadata": metadata,
        "sector_size": flash.sector, "write_size": flash.program_unit,
        "product": policy.product, "revision": 1,
        "operation_timeout_us": flash.operation_timeout_us,
        "otp_emulator_base": flash.base + bank, "otp_emulator_size": policy.otp_emulator,
        "second_core_address": flash.base + bank if policy.second_core else None,
        "second_core_reservation": flash.sector if policy.second_core else 0,
    }


def flash_summary(chip: Chip) -> str:
    """Human-readable flash geometry, for reports."""
    kib = Fraction(chip.flash.size, 1024)
    return (f"{kib} KiB in {chip.flash.banks} bank(s), {chip.flash.sector // 1024} KiB sectors, "
            f"{chip.flash.program_unit}-byte program unit")

