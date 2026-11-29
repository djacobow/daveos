"""The elaborated model (io.json): write it from a checked Model, load it typed.

io.json is for tools that should not re-run the checker: telemetry decoders,
test harnesses, dashboards. It follows lib/io/schema/model.schema.json:

    {"_meta": {"format": "tasuki-io-model/1", "inputs": [...]},
     "build": {"board": "nucleo-h563zi", "features": [...]},
     "nodes": [{"path", "id", "compatible", "init_index", "generated", ...}],
     "signals": [{"path", "id", "index", "direction", "kind", "channel", ...}],
     "domains": [{"bus", "load", "signals": [...]}]}

`load()` returns typed dataclasses and rejects a document that does not
match (wrong format tag, missing or mistyped fields), so consumers fail
loudly instead of reading half a model. Quantities are SI floats; `unit` is
the display unit name from units.yaml.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import json
from pathlib import Path

from .types import show

FORMAT = "tasuki-io-model/1"


@dataclass(frozen=True)
class Connection:
    port: str
    provider: str | None
    attachment: dict[str, str]


@dataclass(frozen=True)
class NodeRecord:
    path: str
    id: int | None
    compatible: str
    init_index: int
    generated: bool                  # has a gen::Io member
    when: str | None                 # residual runtime predicate, if any
    properties: dict[str, str]       # display text, e.g. "80 kHz"
    connections: list[Connection]


@dataclass(frozen=True)
class SignalRecord:
    path: str
    id: int | None
    index: int
    direction: str                   # in | out | inout
    kind: str                        # level | bool | uint | int | quantity
    channel: str                     # provider port reference, e.g. mcu.gpio.PC13
    unit: str | None
    period_s: float | None
    views: list[str]
    active_low: bool
    modes: list[str]
    initial: str | None
    start: bool | None               # outputs: start level (asserted / high)
    early: bool                      # on-chip line: set up before devices
    settle_s: float | None           # wait after the start level, before devices
    pipeline: list[str]
    filter: str | None
    range: list[float] | None        # SI
    when: str | None


@dataclass(frozen=True)
class Domain:
    bus: str
    load: float                      # fraction of bus time
    signals: list[str]


@dataclass(frozen=True)
class Elaborated:
    inputs: list[str]
    build: dict[str, object]
    nodes: list[NodeRecord]
    signals: list[SignalRecord]
    domains: list[Domain] = field(default_factory=list)

    def signal(self, path: str) -> SignalRecord:
        return next(record for record in self.signals if record.path == path)


def document(model, ids: dict[str, int], signal_ids: dict[str, int], inputs: list[str]) -> dict:
    nodes = []
    for path in model.order:
        device = model.devices[path]
        driver = device.binding.driver
        nodes.append({
            "path": path, "id": ids.get(path), "compatible": device.compatible,
            "init_index": device.init_index,
            "generated": bool(driver and driver.init is not None),
            "when": None if device.node.when is True else str(device.node.when),
            "properties": {name: show(value) for name, value in device.properties.items()},
            "connections": [{"port": c.port,
                             "provider": str(c.provider) if c.provider else None,
                             "attachment": {k: (f"0x{v:02x}" if k == "address" else show(v))
                                            for k, v in c.attachment.items()}}
                            for c in device.connections.values()],
        })
    signals = []
    for path, signal in model.signals.items():
        signals.append({
            "path": path, "id": signal_ids.get(path), "index": signal.index,
            "direction": signal.direction, "kind": signal.kind, "channel": str(signal.channel),
            "unit": signal.unit_name,
            "period_s": float(signal.period) if signal.period is not None else None,
            "views": signal.views, "active_low": signal.active_low, "modes": signal.modes,
            "initial": signal.initial, "start": signal.start,
            "early": signal.channel.line is not None,
            "settle_s": float(signal.settle) if signal.settle else None,
            "pipeline": [stage.signature.name for stage in signal.stages],
            "filter": signal.filter.signature.name if signal.filter else None,
            "range": [float(v) for v in signal.range] if signal.range else None,
            "when": None if signal.node.when is True else str(signal.node.when),
        })
    domains = [{"bus": bus, "load": float(sum(s.cost / s.period for s in members)),
                "signals": [s.path for s in members]}
               for bus, members in model.domains.items()]
    build = {name: value for name, value in sorted(model.description.assignment.items())}
    return {"_meta": {"format": FORMAT, "generator": "tools/tasuki_io", "inputs": inputs},
            "build": build, "nodes": nodes, "signals": signals, "domains": domains}


def dumps(model, ids, signal_ids, inputs) -> str:
    return json.dumps(document(model, ids, signal_ids, inputs), indent=2, sort_keys=False) + "\n"


# ----- loading ---------------------------------------------------------------
class ModelFormatError(ValueError):
    pass


def _record(cls, raw, where: str):
    if not isinstance(raw, dict):
        raise ModelFormatError(f"{where}: expected an object")
    names = [f.name for f in fields(cls)]
    unknown = set(raw) - set(names)
    missing = [name for name in names if name not in raw]
    if unknown or missing:
        raise ModelFormatError(f"{where}: unknown {sorted(unknown)} missing {missing}")
    values = dict(raw)
    if cls is NodeRecord:
        values["connections"] = [_record(Connection, item, f"{where}.connections")
                                 for item in raw["connections"]]
    for f in fields(cls):
        _check_type(f.type, values[f.name], f"{where}.{f.name}")
    return cls(**values)


_TYPES = {"str": str, "int": int, "bool": bool, "float": (int, float)}


def _check_type(annotation: str, value, where: str) -> None:
    text = str(annotation).replace(" ", "")
    optional = text.endswith("|None")
    if value is None:
        if not optional:
            raise ModelFormatError(f"{where}: may not be null")
        return
    base = text.removesuffix("|None")
    if base.startswith("list["):
        if not isinstance(value, list):
            raise ModelFormatError(f"{where}: expected a list")
        inner = base[5:-1]
        for item in value:
            if inner in _TYPES and (not isinstance(item, _TYPES[inner])
                                    or isinstance(item, bool) and inner != "bool"):
                raise ModelFormatError(f"{where}: expected {inner} items")
        return
    if base.startswith("dict["):
        if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
            raise ModelFormatError(f"{where}: expected an object of strings")
        return
    expected = _TYPES.get(base)
    if expected and (not isinstance(value, expected)
                     or isinstance(value, bool) and base != "bool"):
        raise ModelFormatError(f"{where}: expected {base}")


def loads(text: str) -> Elaborated:
    raw = json.loads(text)
    meta = raw.get("_meta") if isinstance(raw, dict) else None
    if not isinstance(meta, dict) or meta.get("format") != FORMAT:
        raise ModelFormatError(f"not a {FORMAT} document")
    unknown = set(raw) - {"_meta", "build", "nodes", "signals", "domains"}
    if unknown:
        raise ModelFormatError(f"unknown top-level keys {sorted(unknown)}")
    nodes = [_record(NodeRecord, item, f"nodes[{i}]") for i, item in enumerate(raw["nodes"])]
    signals = [_record(SignalRecord, item, f"signals[{i}]")
               for i, item in enumerate(raw["signals"])]
    domains = [_record(Domain, item, f"domains[{i}]") for i, item in enumerate(raw["domains"])]
    return Elaborated(list(meta.get("inputs", [])), dict(raw["build"]), nodes, signals, domains)


def load(path: Path | str) -> Elaborated:
    return loads(Path(path).read_text(encoding="utf-8"))
