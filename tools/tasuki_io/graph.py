"""Graph views of a checked model: Graphviz dot and Mermaid.

Edges point from consumer to provider, as in the model, and are drawn
bottom-to-top so the MCU sits at the top. Nodes show their path,
compatible and init index; nodes absent from this build are drawn dashed
with the reason, without edges. SVG is rendered from the dot output by
Graphviz when it is installed (an optional build target).
"""
from __future__ import annotations

from .model import Model
from .provenance import header, inputs


def _id(path: str) -> str:
    return "n_" + path.replace(".", "__")


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dot(model: Model) -> str:
    out = [header("graph", inputs(model), "//"),
           "digraph io {\n",
           "  rankdir=BT;\n",
           '  node [shape=box, style="rounded", fontname="Helvetica", fontsize=10];\n',
           '  edge [fontname="Helvetica", fontsize=9];\n']
    for path in model.order:
        device = model.devices[path]
        label = f"{path}\\n{device.compatible}\\n#{device.init_index}"
        shape = ', shape=box3d' if path in model.roots else ""
        out.append(f"  {_id(path)} [label={_quote(label)}{shape}];\n".replace("\\\\n", "\\n"))
    for path, removed in model.description.removed.items():
        label = f"{path}\\nabsent: {removed.reason}"
        out.append(f"  {_id(path)} [label={_quote(label)}, style=\"rounded,dashed\", "
                   f"color=gray50, fontcolor=gray40];\n".replace("\\\\n", "\\n"))
    for consumer, provider, label in model.edges():
        out.append(f"  {_id(consumer)} -> {_id(provider)} [label={_quote(label)}];\n")
    out.append("}\n")
    return "".join(out)


def _mermaid_text(text: str) -> str:
    return text.replace('"', "#quot;")


def mermaid(model: Model) -> str:
    out = [header("graph", inputs(model), "%%"), "flowchart BT\n"]
    for path in model.order:
        device = model.devices[path]
        text = _mermaid_text(f"{path}<br/>{device.compatible}<br/>#{device.init_index}")
        shape = ('[["', '"]]') if path in model.roots else ('["', '"]')
        out.append(f"  {_id(path)}{shape[0]}{text}{shape[1]}\n")
    for path, removed in model.description.removed.items():
        text = _mermaid_text(f"{path}<br/>absent: {removed.reason}")
        out.append(f'  {_id(path)}["{text}"]\n')
        out.append(f"  style {_id(path)} stroke-dasharray: 5 5,color:#777\n")
    for consumer, provider, label in model.edges():
        out.append(f'  {_id(consumer)} -->|"{_mermaid_text(label)}"| {_id(provider)}\n')
    return "".join(out)
