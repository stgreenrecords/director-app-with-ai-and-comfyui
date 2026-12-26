"""ComfyUI UI-format workflow -> API prompt converter.

Reproduces the ComfyUI frontend's ``graphToPrompt()`` for the features used by Director's shot
workflows and verified against frontend 1.53.10 (see tests/test_converter.py):

* native subgraphs (``definitions.subgraphs``), including nesting; ids are flattened as ``"outer:inner"``
* subgraph inputs that are promoted widgets on the instance node
* V3 dynamic combos (``COMFY_DYNAMICCOMBO_V3`` -> ``name.sub`` keys), autogrow / matchtype sockets
* ``control_after_generate`` and ``*_upload`` extra widget values (not serialized)
* muted (mode 2) and bypassed (mode 4) nodes, Reroute and legacy PrimitiveNode
* ``%Title.widget%`` / ``%date:...%`` replacements in ``filename_prefix``

Usage::

    api = Converter(workflow, object_info).convert()
    api = prune(api, "263")          # keep only what output node 263 needs
"""
from __future__ import annotations

import copy
import datetime as _dt
import re
from typing import Any

SUBGRAPH_INPUT_NODE = -10
SUBGRAPH_OUTPUT_NODE = -20
VIRTUAL_TYPES = {"Reroute", "PrimitiveNode", "Note", "MarkdownNote", "Label (rgthree)", "Fast Groups Muter (rgthree)"}
WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
MODE_ALWAYS, MODE_NEVER, MODE_BYPASS = 0, 2, 4


class ConverterError(Exception):
    pass


def _norm_links(links: list) -> dict[int, dict]:
    out = {}
    for l in links or []:
        if isinstance(l, dict):
            out[l["id"]] = l
        else:  # [id, origin_id, origin_slot, target_id, target_slot, type]
            out[l[0]] = {"id": l[0], "origin_id": l[1], "origin_slot": l[2], "target_id": l[3],
                         "target_slot": l[4], "type": l[5] if len(l) > 5 else None}
    return out


def _ordered(section: dict, order: list | None) -> list[str]:
    if order:
        return [n for n in order if n in section] + [n for n in section if n not in order]
    return list(section)


class _Ctx:
    """One graph level: the root graph or one instance of a subgraph definition."""

    def __init__(self, nodes, links, prefix="", sg=None, instance=None, parent=None):
        self.nodes = {n["id"]: n for n in nodes}
        self.links = _norm_links(links)
        self.prefix = prefix
        self.sg = sg
        self.instance = instance
        self.parent = parent


class Converter:
    def __init__(self, workflow: dict, object_info: dict):
        self.wf = workflow
        self.info = object_info
        self.defs = {sg["id"]: sg for sg in (workflow.get("definitions") or {}).get("subgraphs", [])}
        self.api: dict[str, dict] = {}
        self.unknown: dict[str, str] = {}

    # ------------------------------------------------------------------ widgets
    def widget_positions(self, node: dict) -> dict[str, int]:
        """Input name -> index into widgets_values (control/upload companion values are skipped)."""
        if node["type"] in self.defs:
            return {n: k for k, n in enumerate(self.instance_widget_names(node))}
        info = self.info.get(node["type"])
        values = node.get("widgets_values")
        if not info or not isinstance(values, list):
            return {}
        pos = [0]
        out: dict[str, int] = {}

        def walk(inputs: dict, order: dict | None, prefix: str):
            for section in ("required", "optional"):
                sec = inputs.get(section) or {}
                for name in _ordered(sec, (order or {}).get(section)):
                    spec = sec[name]
                    t = spec[0] if isinstance(spec, (list, tuple)) else spec
                    opts = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) else {}
                    full = prefix + name
                    if isinstance(t, str) and "," in t and opts.get("widgetType") in WIDGET_TYPES:
                        t = opts["widgetType"]
                    if isinstance(t, list) or t in WIDGET_TYPES:
                        if opts.get("forceInput") or opts.get("rawLink"):
                            continue
                        out[full] = pos[0]
                        pos[0] += 1
                        if opts.get("control_after_generate"):
                            pos[0] += 1
                        if any(k.endswith("_upload") and v for k, v in opts.items()):
                            pos[0] += 1
                    elif t == "COMFY_DYNAMICCOMBO_V3":
                        out[full] = pos[0]
                        sel = values[pos[0]] if pos[0] < len(values) else None
                        pos[0] += 1
                        for opt in opts.get("options", []):
                            if opt.get("key") == sel:
                                walk(opt.get("inputs") or {}, None, full + ".")
                                break
                    # sockets (IMAGE, MATCHTYPE, AUTOGROW, ...) carry no widget value

        walk(info.get("input") or {}, info.get("input_order"), "")
        return {k: v for k, v in out.items() if v < len(values)}

    def widget_map(self, node: dict) -> dict[str, Any]:
        """Map a node's widgets_values to input names (order of object_info, dynamic combos expanded)."""
        values = node.get("widgets_values")
        if values is None:
            return {}
        if isinstance(values, dict):  # some custom nodes save a dict already
            return dict(values)
        return {name: values[i] for name, i in self.widget_positions(node).items()}

    def set_widget(self, node: dict, name: str, value) -> bool:
        idx = self.widget_positions(node).get(name)
        if idx is None:
            return False
        node["widgets_values"][idx] = value
        return True

    def instance_widget_names(self, inst: dict) -> list[str]:
        """Promoted widget names of a subgraph instance, in widgets_values order.

        The subgraph definition's widget-typed inputs are authoritative; the instance's own ``inputs`` list can
        omit promoted widgets after a frontend round-trip, so it is only used as a fallback."""
        vals = inst.get("widgets_values") or []
        sg = self.defs.get(inst["type"]) or {}
        by_def = [i["name"] for i in sg.get("inputs", []) if _is_widget_type(i.get("type"))]
        if len(by_def) == len(vals):
            return by_def
        by_inst = [i["name"] for i in inst.get("inputs", []) if i.get("widget")]
        return by_inst if len(by_inst) == len(vals) else by_def

    def instance_widget(self, inst: dict, name: str):
        names = self.instance_widget_names(inst)
        vals = inst.get("widgets_values") or []
        if isinstance(vals, dict):
            return vals.get(name)
        if name in names and names.index(name) < len(vals):
            return vals[names.index(name)]
        return None

    # ------------------------------------------------------------------ links
    def resolve_link(self, ctx: _Ctx, link_id):
        """Return ('link', api_id, slot) | ('value', v) | None for the source of a link."""
        link = ctx.links.get(link_id)
        if link is None:
            return None
        oid, oslot = link["origin_id"], link["origin_slot"]
        if oid == SUBGRAPH_INPUT_NODE:
            if ctx.sg is None:
                return None
            sg_in = ctx.sg["inputs"][oslot]
            inst = ctx.instance
            inp = next((i for i in inst.get("inputs", []) if i["name"] == sg_in["name"]), None)
            if inp is not None and inp.get("link") is not None:
                r = self.resolve_link(ctx.parent, inp["link"])
                if r is not None:
                    return r
            if _is_widget_type(sg_in.get("type")) or (inp is not None and inp.get("widget")):
                if sg_in["name"] in self.instance_widget_names(inst):
                    return ("value", self.instance_widget(inst, sg_in["name"]))
            return None
        node = ctx.nodes.get(oid)
        if node is None:
            return None
        return self.resolve_output(ctx, node, oslot)

    def resolve_output(self, ctx: _Ctx, node: dict, slot: int):
        mode = node.get("mode", 0)
        if mode == MODE_NEVER:
            return None
        if mode == MODE_BYPASS:
            out_type = (node.get("outputs") or [{}])[slot].get("type") if slot < len(node.get("outputs") or []) else None
            ins = [(k, i) for k, i in enumerate(node.get("inputs", [])) if i.get("link") is not None]
            match = [(k, i) for k, i in ins if out_type is None or _fits(i.get("type"), out_type)]
            pick = next(((k, i) for k, i in match if k == slot), match[0] if match else None)
            return self.resolve_link(ctx, pick[1]["link"]) if pick else None
        t = node["type"]
        if t == "Reroute":
            inp = (node.get("inputs") or [{}])[0]
            return self.resolve_link(ctx, inp.get("link")) if inp.get("link") is not None else None
        if t == "PrimitiveNode":
            vals = node.get("widgets_values") or [None]
            return ("value", vals[0])
        if t in self.defs:
            sg = self.defs[t]
            inner = self._child(ctx, node)
            for l in inner.links.values():
                if l["target_id"] == SUBGRAPH_OUTPUT_NODE and l["target_slot"] == slot:
                    return self.resolve_link(inner, l["id"])
            return None
        return ("link", ctx.prefix + str(node["id"]), slot)

    def _child(self, ctx: _Ctx, inst: dict) -> _Ctx:
        sg = self.defs[inst["type"]]
        return _Ctx(sg.get("nodes", []), sg.get("links", []), ctx.prefix + str(inst["id"]) + ":", sg, inst, ctx)

    # ------------------------------------------------------------------ nodes
    def _emit(self, ctx: _Ctx):
        for node in ctx.nodes.values():
            mode = node.get("mode", 0)
            if mode in (MODE_NEVER, MODE_BYPASS):
                continue
            t = node["type"]
            if t in self.defs:
                self._emit(self._child(ctx, node))
                continue
            if t in VIRTUAL_TYPES:
                continue
            api_id = ctx.prefix + str(node["id"])
            info = self.info.get(t)
            if info is None:
                self.unknown[api_id] = t
            inputs: dict[str, Any] = {}
            wmap = self.widget_map(node)
            inputs.update(wmap)
            for inp in node.get("inputs", []):
                name = inp["name"]
                if inp.get("link") is None:
                    continue
                r = self.resolve_link(ctx, inp["link"])
                if r is None:
                    if name in wmap:
                        continue
                    inputs.pop(name, None)
                elif r[0] == "link":
                    inputs[name] = [r[1], r[2]]
                else:
                    inputs[name] = r[1]
            title = node.get("title") or (info or {}).get("display_name") or t
            self.api[api_id] = {"inputs": inputs, "class_type": t, "_meta": {"title": title}}

    def convert(self) -> dict[str, dict]:
        self.api = {}
        self.unknown = {}
        root = _Ctx(self.wf.get("nodes", []), self.wf.get("links", []))
        self._emit(root)
        self._apply_text_replacements()
        return self.api

    # ------------------------------------------------------------------ %replacements%
    def _apply_text_replacements(self):
        titles: dict[str, dict] = {}
        for n in self.wf.get("nodes", []):
            if n.get("title"):
                titles.setdefault(n["title"], n)
        for n in self.wf.get("nodes", []):
            info = self.info.get(n["type"])
            if info and info.get("display_name"):
                titles.setdefault(info["display_name"], n)
            titles.setdefault(n["type"], n)

        root = _Ctx(self.wf.get("nodes", []), self.wf.get("links", []))

        def widget_value(node, wname):
            inp = next((i for i in node.get("inputs", []) if i["name"] == wname and i.get("link") is not None), None)
            if inp is not None:
                r = self.resolve_link(root, inp["link"])
                if r and r[0] == "value":
                    return r[1]
            if node["type"] in self.defs:
                return self.instance_widget(node, wname)
            return self.widget_map(node).get(wname)

        def repl(m):
            body = m.group(1)
            if body.startswith("date:"):
                return _format_date(body[5:])
            if "." in body:
                title, wname = body.split(".", 1)
                node = titles.get(title)
                if node is not None:
                    v = widget_value(node, wname)
                    if v is not None:
                        return str(v)
            return m.group(0)

        for node in self.api.values():
            v = node["inputs"].get("filename_prefix")
            if isinstance(v, str) and "%" in v:
                node["inputs"]["filename_prefix"] = re.sub(r"%([^%]+)%", repl, v)


def _fits(input_type, output_type) -> bool:
    """Whether a bypassed node passes this input on as this output; a socket may list several types ("IMAGE,MASK")."""
    if input_type in (output_type, "*"):
        return True
    split = lambda t: {part.strip() for part in t.split(",")} if isinstance(t, str) else set()  # noqa: E731
    return bool(split(input_type) & split(output_type))


def _is_widget_type(t) -> bool:
    if not isinstance(t, str):
        return False
    return any(part.strip() in WIDGET_TYPES for part in t.split(","))


def _format_date(fmt: str) -> str:
    now = _dt.datetime.now()
    for k, v in (("yyyy", "%Y"), ("yy", "%y"), ("MM", "%m"), ("dd", "%d"), ("hh", "%H"), ("mm", "%M"), ("ss", "%S")):
        fmt = fmt.replace(k, v)
    return now.strftime(fmt)


def prune(api: dict, output_id: str) -> dict:
    """Keep only the dependency closure of one output node."""
    keep: set[str] = set()

    def visit(i):
        if i in keep or i not in api:
            return
        keep.add(i)
        for v in api[i]["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                visit(v[0])
    visit(str(output_id))
    return {k: copy.deepcopy(api[k]) for k in api if k in keep}


def dangling_links(api: dict) -> list[tuple[str, str, str]]:
    bad = []
    for nid, n in api.items():
        for k, v in n["inputs"].items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in api:
                bad.append((nid, k, v[0]))
    return bad


def missing_required(api: dict, object_info: dict) -> list[tuple[str, str, str]]:
    """(node id, class, input) for required socket inputs that are absent."""
    out = []
    for nid, n in api.items():
        info = object_info.get(n["class_type"])
        if not info:
            continue
        req = (info.get("input") or {}).get("required") or {}
        for name, spec in req.items():
            t = spec[0] if isinstance(spec, (list, tuple)) else spec
            if t in ("COMFY_AUTOGROW_V3",):
                continue
            if name not in n["inputs"]:
                out.append((nid, n["class_type"], name))
    return out
