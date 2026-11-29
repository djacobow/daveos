"""Resolve descriptions into the IR: includes, components, overlays, when:.

Description files (`schema: tasuki-io/1`) may contain:
    include:    paths relative to this file, loaded first, depth-first, once
    variables:  presence variables {name: {kind: build|runtime, values: [...]}}
    devices:    {label: {compatible: vendor/part, when: ..., optional: true,
                         <entries>}}   optional: present only while another
                                       present node connects to it
    instances:  {name: {component: path, when: ..., <param>: <reference>}}
    overlays:   ordered [{set: {node: path, ...}} | {delete: {node: path}} |
                         {replace: {node: path, with: {...}}}], each with an
                         optional when: decided at build time
    signals:    {name: {from|to|at: <channel>, when: ..., optional: true,
                        <entries>}}   typed by signals.py (checks 9 and 10)

Component files (`component: name`) declare `params:` and may contain
`devices:` and `instances:`. Labels inside an instance are prefixed with the
instance name (`sensors.exp`); a component sees only its own labels and its
parameters (`$bus`), never the including file's labels.

Device entries other than `compatible` and `when` are kept unclassified here;
the schema and typing stages decide, from the binding, which are properties
and which are consumed ports. Nothing is merged implicitly: the only way to
change a node defined elsewhere is an overlay, and every overlay that touches
a value is recorded on it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from . import predicate as pred
from .diagnostics import IoError, Location, Note, error
from .types import boolean, known_keys, mapping, scalar, sequence
from .units import ROOT
from .yaml_strict import Mapping, Node, Scalar, load_file

DESCRIPTION_FORMAT = "tasuki-io/1"
_LABEL = re.compile(r"[a-z][a-z0-9_]*$")
_SIGNAL = re.compile(r"[a-z][A-Za-z0-9_]*$")    # unit suffixes: probe_V, temp_degC
_PATH = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
RESERVED_ENTRIES = ("compatible", "when", "optional")
NOT_YET = {"groups": "exclusive groups need a configurable-channel provider"}
SIGNAL_RESERVED = ("when", "optional")


def display(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


# ----- IR --------------------------------------------------------------------
@dataclass
class Entry:
    name: str
    value: Node
    defined: Location
    overlays: list[Location] = field(default_factory=list)


@dataclass
class Param:
    name: str
    interface: str
    optional: bool
    location: Location


@dataclass
class Scope:
    """Where references in a node resolve: its instance prefix and parameters."""
    prefix: str                                   # '' or 'sensors.'
    labels: set[str]                              # local labels (unprefixed)
    params: dict[str, Param] = field(default_factory=dict)
    arguments: dict[str, tuple[Node, "Scope"]] = field(default_factory=dict)
    instance: str | None = None
    parent: "Scope | None" = None


@dataclass
class DeviceNode:
    path: str
    compatible: str
    compatible_node: Scalar
    entries: dict[str, Entry]
    when: object                                  # True or a residual runtime predicate
    when_node: Node | None
    scope: Scope
    location: Location
    optional: bool = False                        # present only while used


@dataclass
class SignalNode:
    """A signal declaration after presence evaluation; typed later (signals.py)."""
    path: str
    entries: dict[str, Entry]
    when: object                                  # True or a residual runtime predicate
    when_node: Node | None
    scope: Scope
    location: Location
    optional: bool = False                        # absent, not an error, if its channel is


@dataclass
class Removed:
    path: str
    reason: str
    location: Location
    when: str | None = None      # the predicate that removed it, if any


@dataclass
class Description:
    root: str
    files: list[str]
    variables: dict[str, pred.Variable]
    assignment: dict[str, object]
    nodes: dict[str, DeviceNode]
    removed: dict[str, Removed]
    headers: list[str] = field(default_factory=list)   # C++ includes for generated code
    signals: dict[str, SignalNode] = field(default_factory=dict)
    removed_signals: dict[str, Removed] = field(default_factory=dict)


# ----- resolution ------------------------------------------------------------
@dataclass
class _Pending:
    """A device before overlays and presence evaluation."""
    path: str
    body: Mapping
    scope: Scope
    instance_when: list[tuple[Node, Scope]]
    location: Location
    entries: dict[str, Entry] = field(default_factory=dict)
    when_node: Node | None = None
    compatible_node: Scalar | None = None
    optional: bool = False


class _Resolver:
    def __init__(self, assignment: dict[str, object], extra: list[Path] | None = None):
        self.assignment = assignment
        self.extra = list(extra or [])     # included after the top file's own includes
        self.files: list[str] = []
        self.loaded: set[Path] = set()
        self.variables: dict[str, pred.Variable] = dict(pred.BUILTIN_VARIABLES)
        self.devices: dict[str, _Pending] = {}
        self.overlays: list[tuple[Mapping, Location]] = []
        self.components: dict[Path, Mapping] = {}
        self.top = Scope("", set())
        self.headers: list[str] = []
        self.signals: dict[str, tuple[Mapping, Location]] = {}

    # files ---------------------------------------------------------------
    def read(self, path: Path) -> Mapping:
        shown = display(path)
        if shown not in self.files:
            self.files.append(shown)
        return mapping(load_file(path, shown), "description")

    def description(self, path: Path, chain: list[tuple[Path, Location | None]]) -> None:
        path = path.resolve()
        if any(path == item for item, _ in chain):
            first = next(location for item, location in chain if item == path)
            notes = [Note(location, f"includes {display(item)}") for item, location in chain
                     if location is not None]
            raise error(first, f"include cycle through {display(path)}", *notes)
        if path in self.loaded:
            return
        self.loaded.add(path)
        root = self.read(path)
        # `target:` (an app's board, fixture and features, docs/spec/apps.md)
        # is read and checked by tools/target.py before the checker runs.
        known_keys(root, ("schema", "target", "include", "headers", "variables", "devices",
                          "instances", "overlays", "signals") + tuple(NOT_YET),
                   "description")
        fmt = root.get("schema")
        if fmt is None or scalar(fmt).value != DESCRIPTION_FORMAT:
            raise error(root.location, f"a description starts with 'schema: {DESCRIPTION_FORMAT}'")
        for key, phase in NOT_YET.items():
            if key in root:
                raise error(root.key(key).location, f"'{key}' is not implemented yet ({phase})")
        for item in sequence(root.get("include")).items if "include" in root else []:
            name = self.substitute(scalar(item))
            target = (path.parent / name)
            if not target.is_file():
                raise error(item.location, f"included file not found: {name}")
            self.description(target, chain + [(path, item.location)])
        if not chain:
            # Extra includes (a test fixture's IO, docs/spec/targets.md) join
            # after the top file's includes and before its own devices.
            for target in self.extra:
                if not Path(target).is_file():
                    raise error(None, f"included file not found: {display(Path(target))}")
                self.description(Path(target), [(path, None)])
        for item in sequence(root.get("headers")).items if "headers" in root else []:
            name = scalar(item).value
            if not re.match(r"[A-Za-z0-9_./-]+\.(h|hpp)$", name):
                raise error(item.location, f"'{name}' is not a C++ header path")
            if name not in self.headers:
                self.headers.append(name)
        if "variables" in root:
            self.declare_variables(root.get("variables"))
        self.collect(root, path, self.top, [])
        for name, body in mapping(root.get("signals") or Mapping(root.location)).entries:
            if not _SIGNAL.match(name.value):
                raise error(name.location, f"invalid signal name '{name.value}' (letters, "
                            "digits and underscores, starting with a lowercase letter)")
            if name.value in self.signals:
                raise error(name.location, f"duplicate signal '{name.value}'",
                            Note(self.signals[name.value][1], "first defined here"))
            self.signals[name.value] = (mapping(body, f"signal '{name.value}'"), name.location)
        for item in sequence(root.get("overlays")).items if "overlays" in root else []:
            self.overlays.append((mapping(item, "overlay"), item.location))

    def substitute(self, item: Scalar) -> str:
        """Replace $variable in an include path with a scalar build variable's value."""
        def replace(match: re.Match) -> str:
            name = match.group(1)
            value = self.assignment.get(name)
            if value is None or isinstance(value, (list, tuple)):
                raise error(item.location, f"include path uses ${name}, which needs a single "
                            f"build value (--set {name}=...)")
            return str(value)
        return re.sub(r"\$([a-z][a-z0-9_]*)", replace, item.value)

    def declare_variables(self, node: Node) -> None:
        for name, body_node in mapping(node, "variables").entries:
            if not _LABEL.match(name.value):
                raise error(name.location, f"invalid variable name '{name.value}'")
            if name.value in self.variables:
                first = self.variables[name.value].location
                raise error(name.location, f"variable '{name.value}' is already declared",
                            *([Note(first, "first declared here")] if first else []))
            body = mapping(body_node, f"variable '{name.value}'")
            known_keys(body, ("kind", "values", "source", "description"),
                       f"variable '{name.value}'")
            kind = scalar(body.get("kind") or name).value if "kind" in body else None
            if kind not in ("build", "runtime"):
                raise error(body.location, f"variable '{name.value}' needs kind: build or runtime")
            if "values" not in body:
                raise error(body.location, f"variable '{name.value}' needs 'values'")
            values = tuple(scalar(item).value for item in sequence(body.get("values")).items)
            if len(set(values)) != len(values) or not values:
                raise error(body.get("values").location, "values must be unique and non-empty")
            self.variables[name.value] = pred.Variable(name.value, kind, values,
                                                       location=name.location)

    # devices and instances ----------------------------------------------
    def collect(self, root: Mapping, path: Path, scope: Scope,
                instance_when: list[tuple[Node, Scope]]) -> None:
        for label, body in mapping(root.get("devices") or Mapping(root.location)).entries:
            self.add_device(label, body, scope, instance_when)
        for name, body in mapping(root.get("instances") or Mapping(root.location)).entries:
            self.instantiate(name, body, path, scope, instance_when)

    def add_device(self, label: Scalar, body_node: Node, scope: Scope,
                   instance_when: list[tuple[Node, Scope]]) -> None:
        if not _LABEL.match(label.value):
            raise error(label.location, f"invalid label '{label.value}' (lowercase letters, "
                        "digits and underscores, starting with a letter)")
        full = scope.prefix + label.value
        if full in self.devices:
            raise error(label.location, f"duplicate node '{full}'",
                        Note(self.devices[full].location, "first defined here"))
        body = mapping(body_node, f"device '{full}'")
        scope.labels.add(label.value)
        pending = _Pending(full, body, scope, instance_when, label.location)
        self.load_body(pending, body)
        self.devices[full] = pending

    def load_body(self, pending: _Pending, body: Mapping) -> None:
        compatible = body.get("compatible")
        if compatible is None:
            raise error(body.location, f"node '{pending.path}' has no compatible")
        pending.compatible_node = scalar(compatible, "compatible")
        pending.when_node = body.get("when")
        pending.optional = boolean(body.get("optional")) if "optional" in body else False
        pending.entries = {}
        for key, value in body.entries:
            if key.value in RESERVED_ENTRIES:
                continue
            if not _LABEL.match(key.value):
                raise error(key.location, f"invalid entry name '{key.value}'")
            pending.entries[key.value] = Entry(key.value, value, key.location)

    def instantiate(self, name: Scalar, body_node: Node, path: Path, scope: Scope,
                    instance_when: list[tuple[Node, Scope]]) -> None:
        if not _LABEL.match(name.value):
            raise error(name.location, f"invalid instance name '{name.value}'")
        full = scope.prefix + name.value
        if full in self.devices or any(p.startswith(full + ".") for p in self.devices):
            raise error(name.location, f"instance '{full}' clashes with an existing node")
        body = mapping(body_node, f"instance '{full}'")
        component_node = body.get("component")
        if component_node is None:
            raise error(body.location, f"instance '{full}' needs 'component'")
        target = (path.parent / scalar(component_node).value).resolve()
        if not target.is_file():
            raise error(component_node.location,
                        f"component not found: {scalar(component_node).value}")
        component = self.load_component(target)
        params = self.params(component)
        inner = Scope(full + ".", set(), params, {}, full, scope)
        for key, value in body.entries:
            if key.value in ("component", "when"):
                continue
            if key.value not in params:
                known = ", ".join(sorted(params)) or "none"
                raise error(key.location, f"component '{display(target)}' has no parameter "
                            f"'{key.value}' (parameters: {known})")
            inner.arguments[key.value] = (value, scope)
        for param in params.values():
            if param.name not in inner.arguments and not param.optional:
                raise error(name.location, f"instance '{full}' is missing parameter "
                            f"'{param.name}'", Note(param.location, "declared here"))
        scope.labels.add(name.value)
        conditions = list(instance_when)
        if "when" in body:
            conditions.append((body.get("when"), scope))
        if "overlays" in component:
            raise error(component.key("overlays").location,
                        "components cannot contain overlays; apply them where the component "
                        "is instantiated")
        self.collect(component, target, inner, conditions)

    def load_component(self, path: Path) -> Mapping:
        if path not in self.components:
            root = self.read(path)
            known_keys(root, ("component", "description", "params", "devices", "instances",
                              "overlays"), "component")
            if "component" not in root:
                raise error(root.location, "a component file starts with 'component: <name>'")
            self.components[path] = root
        return self.components[path]

    @staticmethod
    def params(component: Mapping) -> dict[str, Param]:
        result: dict[str, Param] = {}
        for name, body_node in mapping(component.get("params") or Mapping(component.location)).entries:
            body = mapping(body_node, f"parameter '{name.value}'")
            known_keys(body, ("interface", "optional", "description"), f"parameter '{name.value}'")
            if "interface" not in body:
                raise error(body.location, f"parameter '{name.value}' needs an interface")
            optional = boolean(body.get("optional")) if "optional" in body else False
            result[name.value] = Param(name.value, scalar(body.get("interface")).value,
                                       optional, name.location)
        return result

    # overlays ------------------------------------------------------------
    def apply_overlays(self) -> dict[str, Location]:
        deleted: dict[str, Location] = {}
        for overlay, location in self.overlays:
            operations = [(k, v) for k, v in overlay.entries if k.value != "when"]
            if len(operations) != 1:
                raise error(location, "each overlay has exactly one operation: set, delete or "
                            "replace (and an optional when:)")
            if "when" in overlay:
                applies = self.evaluate(overlay.get("when"), self.top)
                if applies not in (True, False):
                    raise error(overlay.get("when").location, "an overlay's when: must be "
                                "decided at build time (no runtime variables)")
                if not applies:
                    continue
            op, body_node = operations[0]
            if op.value not in ("set", "delete", "replace"):
                raise error(op.location, f"unknown overlay operation '{op.value}' (set, "
                            "delete, replace)")
            body = mapping(body_node, f"{op.value} overlay")
            target_node = body.get("node")
            if target_node is None:
                if "signal" in body:
                    raise error(body.key("signal").location, "signal overlays are not "
                                "implemented yet")
                raise error(body.location, f"{op.value} overlay needs 'node'")
            target = scalar(target_node).value
            if target in deleted:
                raise error(target_node.location, f"node '{target}' was already deleted",
                            Note(deleted[target], "deleted here"))
            pending = self.devices.get(target)
            if pending is None:
                raise error(target_node.location, f"overlay names unknown node '{target}'")
            if op.value == "delete":
                known_keys(body, ("node",), "delete overlay")
                deleted[target] = op.location
                del self.devices[target]
            elif op.value == "replace":
                known_keys(body, ("node", "with"), "replace overlay")
                replacement = body.get("with")
                if replacement is None:
                    raise error(body.location, "replace overlay needs 'with'")
                self.load_body(pending, mapping(replacement, "replacement node"))
                for entry in pending.entries.values():
                    entry.overlays.append(op.location)
            else:
                for key, value in body.entries:
                    if key.value == "node":
                        continue
                    if key.value == "compatible":
                        raise error(key.location, "use a replace overlay to change a node's "
                                    "compatible")
                    if key.value == "when":
                        pending.when_node = value
                        continue
                    entry = pending.entries.get(key.value)
                    if entry is None:
                        pending.entries[key.value] = Entry(key.value, value, key.location,
                                                           [key.location])
                    else:
                        entry.value = value
                        entry.overlays.append(key.location)
        return deleted

    # presence --------------------------------------------------------------
    def evaluate(self, node: Node, scope: Scope):
        expression = pred.parse(scalar(node, "predicate").value, node.location, self.variables)
        for name in pred.variables_in(expression):
            variable = self.variables[name]
            if variable.kind == "build" and name not in self.assignment:
                raise error(node.location, f"build variable '{name}' has no value; pass "
                            f"--set {name}=...")
        return pred.partial(expression, self.assignment, self.variables)


def resolve(root: Path | str, assignment: dict[str, object] | None = None,
            includes: list[Path | str] | None = None) -> Description:
    """Resolve a description file. `assignment` gives build variable values;
    `includes` are further descriptions loaded after the file's own includes
    (a test fixture's IO additions)."""
    assignment = dict(assignment or {})
    resolver = _Resolver(assignment, [Path(item) for item in includes or []])
    root_path = Path(root)
    if not root_path.is_file():
        raise error(None, f"description not found: {root}")
    resolver.description(root_path, [])
    for name, value in assignment.items():
        variable = resolver.variables.get(name)
        if variable is None:
            raise error(None, f"--set names unknown variable '{name}'")
        if variable.kind != "build":
            raise error(variable.location, f"'{name}' is a runtime variable; it cannot be set "
                        "at build time")
        if variable.is_list != isinstance(value, (list, tuple)):
            raise error(None, f"'{name}' expects {'a list' if variable.is_list else 'one value'}")
        values = value if variable.is_list else [value]
        if variable.values is not None:
            for item in values:
                if item not in variable.values:
                    raise error(variable.location, f"--set {name}={item}: not one of "
                                f"{', '.join(variable.values)}")
    deleted = resolver.apply_overlays()
    nodes: dict[str, DeviceNode] = {}
    removed: dict[str, Removed] = {path: Removed(path, "deleted by overlay", location)
                                   for path, location in deleted.items()}
    for path, pending in resolver.devices.items():
        when = True
        when_nodes = [(node, scope) for node, scope in pending.instance_when]
        if pending.when_node is not None:
            when_nodes.append((pending.when_node, pending.scope))
        reason_node = None
        for node, scope in when_nodes:
            value = resolver.evaluate(node, scope)
            when = pred.conjoin(when, value)
            if value is False and reason_node is None:
                reason_node = node
        if when is False:
            removed[path] = Removed(path, f"when: {scalar(reason_node).value} is false for "
                                    "this build", reason_node.location,
                                    scalar(reason_node).value)
            continue
        compatible = scalar(pending.compatible_node).value
        nodes[path] = DeviceNode(path, compatible, pending.compatible_node, pending.entries,
                                 when, pending.when_node, pending.scope, pending.location,
                                 pending.optional)
    signals: dict[str, SignalNode] = {}
    removed_signals: dict[str, Removed] = {}
    for name, (body, location) in resolver.signals.items():
        entries = {}
        for key, value in body.entries:
            if key.value in SIGNAL_RESERVED:
                continue
            entries[key.value] = Entry(key.value, value, key.location)
        when_node = body.get("when")
        when = resolver.evaluate(when_node, resolver.top) if when_node is not None else True
        if when is False:
            removed_signals[name] = Removed(name, f"when: {scalar(when_node).value} is false "
                                            "for this build", when_node.location)
            continue
        optional = boolean(body.get("optional")) if "optional" in body else False
        signals[name] = SignalNode(name, entries, when, when_node, resolver.top, location,
                                   optional)
    return Description(display(root_path), resolver.files, resolver.variables, assignment,
                       nodes, removed, resolver.headers, signals, removed_signals)


def parse_assignments(items: list[str]) -> dict[str, object]:
    """`--set board=nucleo-h563zi --set features=uart,usb` → {'board': 'nucleo-h563zi', 'features': [...]}."""
    result: dict[str, object] = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name:
            raise IoError([error(None, f"--set expects name=value, got '{item}'").diagnostics[0]])
        if name == "features" or "," in value:
            result[name] = [part for part in value.split(",") if part]
        else:
            result[name] = value
    return result
