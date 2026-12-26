"""One decoder for the Qwen speech model instead of two: the prefill (decoder_init) and the step (decoder_step) carry the
same 648 weight tensors byte for byte (936 MB of 4-bit weights), and each ONNX Runtime session packed its own copy, so the
recogniser held them twice. This joins both graphs as the two branches of one `If` node whose weights live once, in the
outer graph, still read from decoder_weights.int4.data (nothing is copied, nothing is re-quantised: the same numbers).

    python scripts/merge_qwen_decoder.py [models/qwen3-asr-17]

Writes decoder_merged.int4.onnx beside the others (a few MB: the weights stay in the .data file)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

OUT_NAME = "decoder_merged.int4.onnx"


def _external(t) -> tuple[int, int]:
    d = {e.key: e.value for e in t.external_data}
    return int(d.get("offset", 0)), int(d.get("length", 0))


def _rename_inside(graph, outer: set[str], prefix: str, mapping: dict[str, str]) -> None:
    """Every name made inside the branch gets `prefix`, so the two branches and the outer graph never clash; names of the
    outer graph (inputs and the shared weights) are kept, or mapped to the shared weight they duplicate."""
    made = {o for node in graph.node for o in node.output if o}  # made inside: always the branch's own, even if an
    # outer weight happens to have the same name (both graphs were exported with names like val_127)

    def name(n: str) -> str:
        if not n:
            return n
        if n in made:
            return prefix + n
        if n in mapping:
            return mapping[n]
        if n in outer:
            return n
        return prefix + n

    for node in graph.node:
        node.input[:] = [name(i) for i in node.input]
        node.output[:] = [name(o) for o in node.output]
        node.name = prefix + node.name if node.name else node.name
    for out in graph.output:
        out.name = name(out.name)


def merge(folder: Path) -> Path:
    import onnx  # only here: DroneDesk needs it once, to make the file
    from onnx import TensorProto, helper

    init = onnx.load(str(folder / "decoder_init.int4.onnx"), load_external_data=False)
    step = onnx.load(str(folder / "decoder_step.int4.onnx"), load_external_data=False)
    data = np.memmap(folder / "decoder_weights.int4.data", dtype=np.uint8, mode="r")

    def digest(t) -> tuple:
        off, ln = _external(t)
        return tuple(t.dims), t.data_type, hashlib.md5(data[off:off + ln]).hexdigest()

    # the shared weights: the step's, by content; the prefill's duplicates point at them
    by_content = {digest(t): t.name for t in step.graph.initializer if t.external_data}
    mapping, extra = {}, []
    for t in init.graph.initializer:
        if t.external_data and digest(t) in by_content:
            mapping[t.name] = by_content[digest(t)]
        else:
            extra.append(t)  # only the prefill's own (the embedding table it looks the prompt up in, and tiny constants)
    if len(mapping) < 600:
        raise SystemExit(f"only {len(mapping)} weights match: not the model this was written for")

    shared = list(step.graph.initializer)
    taken = {t.name for t in shared}
    for t in extra:  # the prefill's own constants join the outer graph under a name of their own
        new = "p_" + t.name
        mapping[t.name] = new
        t.name = new
        shared.append(t)
        taken.add(new)

    inputs: dict[str, onnx.ValueInfoProto] = {}
    for g in (init.graph, step.graph):
        for i in g.input:
            inputs.setdefault(i.name, i)
    outer = set(inputs) | taken

    then_graph, else_graph = onnx.GraphProto(), onnx.GraphProto()
    then_graph.CopyFrom(init.graph)
    else_graph.CopyFrom(step.graph)
    for g, prefix in ((then_graph, "p_"), (else_graph, "s_")):
        del g.initializer[:]
        del g.input[:]
        del g.value_info[:]
        _rename_inside(g, outer, prefix, mapping if prefix == "p_" else {})
        for out in g.output:  # the two branches must agree on types; shapes are left free
            out.type.tensor_type.ClearField("shape")
        g.name = "prefill" if prefix == "p_" else "step"

    prefill = helper.make_tensor_value_info("prefill", TensorProto.BOOL, [])
    names = ["logits", "present_keys", "present_values"]
    node = helper.make_node("If", ["prefill"], names, then_branch=then_graph, else_branch=else_graph, name="prefill_or_step")
    outputs = [helper.make_tensor_value_info(n, TensorProto.FLOAT, None) for n in names]
    graph = helper.make_graph([node], "qwen_decoder", [prefill, *inputs.values()], outputs, initializer=shared)
    opsets = {o.domain: o.version for o in (*step.opset_import, *init.opset_import)}
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid(d, v) for d, v in opsets.items()])
    model.ir_version = step.ir_version
    out = folder / OUT_NAME
    part = folder / (OUT_NAME + ".part")  # never a half-written file under the real name
    onnx.save(model, str(part))  # the initializers keep pointing at decoder_weights.int4.data
    part.replace(out)
    return out
