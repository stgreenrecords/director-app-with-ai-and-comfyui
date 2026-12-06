"""Discover SHOT workflows, detect their branches and build per-branch API prompts.

The installed workflow files are the single source of truth for shot structure. They are only read, never written.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from converter import Converter, ConverterError, dangling_links, missing_required, prune

ROLES = ["env_first", "env_last", "first", "last", "video"]
ROLE_LABELS = {
    "env_first": "Environment · start",
    "env_last": "Environment · end",
    "first": "First frame",
    "last": "Last frame",
    "video": "Video",
}
IMAGE_TITLE_KEYS = [("env_first", "ENVIRONMENT FIRST"), ("env_last", "ENVIRONMENT LAST"),
                    ("first", "FIRST FRAME"), ("last", "LAST FRAME")]
# which approved upstream asset may feed which generator image port (port index -> upstream role)
UPSTREAM = {"first": {0: "env_first"}, "last": {0: "env_last"}, "video": {0: "first", 1: "last"}}


class BlockedError(Exception):
    """The branch cannot run as configured (missing mandatory input, unknown node, ...)."""


@dataclass
class Port:
    index: int
    name: str
    label: str
    linked: bool
    source_title: str | None = None
    source_file: str | None = None
    source_node: int | None = None
    # LoadImage the workflow designates for this port while the port itself is not wired
    # (e.g. "FIRST FRAME — IMAGE 1 — …" or "Load First Frame"); used when no approved take exists.
    fallback_node: int | None = None
    fallback_title: str | None = None
    fallback_file: str | None = None


@dataclass
class Branch:
    role: str
    kind: str  # image | video
    save_id: int
    generator_id: int
    ports: list[Port]
    prompt: str | None
    seed: int | None
    width: int | None
    height: int | None
    duration: Any = None
    fps: Any = None
    notes: list[str] = field(default_factory=list)


@dataclass
class ShotWorkflow:
    number: int
    file: str
    path: Path
    mtime: float
    sha256: str
    data: dict
    branches: dict[str, Branch]
    description: str | None
    description_source: str

    @property
    def key(self) -> str:
        return f"SHOT_{self.number:02d}"

    @property
    def nn(self) -> str:
        return f"{self.number:02d}"


def _links(graph) -> dict[int, list]:
    out = {}
    for l in graph.get("links", []):
        if isinstance(l, dict):
            out[l["id"]] = [l["id"], l["origin_id"], l["origin_slot"], l["target_id"], l["target_slot"], l.get("type")]
        else:
            out[l[0]] = l
    return out


def _label(inp) -> str:
    return (inp.get("label") or inp.get("localized_name") or inp["name"]).lower()


class WorkflowLibrary:
    @staticmethod
    def uses_paid_api(sw, role):
        br = sw.branches.get(role)
        if not br:
            return False
        nodes = {n['id']: n for n in sw.data['nodes']}
        gen = nodes[br.generator_id]
        defs = {g['id']: g for g in sw.data.get('definitions', {}).get('subgraphs', [])}
        return gen['type'] == 'GeminiNanoBanana2V2' or any(
            n['type'] == 'GeminiNanoBanana2V2' for n in defs.get(gen['type'], {}).get('nodes', []))

    def __init__(self, cfg, object_info_provider):
        self.cfg = cfg
        self.object_info = object_info_provider  # callable -> dict
        self._cache: dict[str, ShotWorkflow] = {}
        self.errors: list[str] = []

    # ------------------------------------------------------------------ discovery
    def scan(self) -> list[ShotWorkflow]:
        root = Path(self.cfg["workflows_dir"])
        pattern = re.compile(self.cfg["workflow_pattern"], re.I)
        self.errors = []
        found: dict[int, ShotWorkflow] = {}
        if not root.is_dir():
            self.errors.append(f"Workflows folder not found: {root}")
            return []
        for p in sorted(root.iterdir()):
            m = pattern.match(p.name)
            if not m or not p.is_file():
                continue
            try:
                sw = self._load(p, int(m.group(1)))
            except Exception as e:  # malformed file: report, skip line
                self.errors.append(f"{p.name}: {e}")
                continue
            if sw.number in found:
                self.errors.append(f"{p.name}: duplicate shot number {sw.number} (kept {found[sw.number].file})")
                continue
            found[sw.number] = sw
        return [found[k] for k in sorted(found)]

    def get(self, number: int) -> ShotWorkflow:
        for sw in self.scan():
            if sw.number == number:
                return sw
        raise KeyError(f"No workflow for SHOT {number}")

    def _load(self, path: Path, number: int) -> ShotWorkflow:
        st = path.stat()
        cached = self._cache.get(str(path))
        if cached and cached.mtime == st.st_mtime:
            return cached
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        conv = Converter(data, self.object_info())
        branches = self._detect(data, conv)
        desc, src = self._description(data, branches)
        sw = ShotWorkflow(number, path.name, path, st.st_mtime, hashlib.sha256(raw).hexdigest(), data, branches, desc, src)
        self._cache[str(path)] = sw
        return sw

    # ------------------------------------------------------------------ branch detection
    def _detect(self, wf: dict, conv: Converter) -> dict[str, Branch]:
        nodes = {n["id"]: n for n in wf.get("nodes", [])}
        links = _links(wf)
        out: dict[str, Branch] = {}

        def source(inp):
            l = links.get(inp.get("link")) if inp.get("link") is not None else None
            return nodes.get(l[1]) if l else None

        for n in wf.get("nodes", []):
            if n["type"] not in ("SaveImage", "SaveVideo"):
                continue
            title = (n.get("title") or "").upper()
            if n["type"] == "SaveVideo":
                role = "video"
            else:
                role = next((r for r, key in IMAGE_TITLE_KEYS if title.startswith(key) or key in title), None)
            if role is None or role in out:
                continue
            img_in = next((i for i in n.get("inputs", []) if i["name"] in ("images", "video")), None)
            gen = source(img_in) if img_in else None
            if gen is None:
                continue
            ports = []
            k = 0
            for idx, inp in enumerate(gen.get("inputs", [])):
                if "IMAGE" not in str(inp.get("type", "")):
                    continue
                src = source(inp)
                label = inp.get("label") or (f"IMAGE {k + 1}" if role != "video" else inp["name"])
                # workflow labels carry sync-time status words ("(missing)", "PLACEHOLDER"); they are stale here
                label = re.sub(r"\s*\((missing|placeholder|ready)\)", "", label, flags=re.I).strip()
                port = Port(idx, inp["name"], label, src is not None)
                if src is not None:
                    port.source_title = src.get("title") or src["type"]
                    port.source_node = src["id"]
                    if src["type"] == "LoadImage":
                        port.source_file = (src.get("widgets_values") or [None])[0]
                else:
                    fb = self._designated_loader(wf, role, k)
                    if fb is not None:
                        port.fallback_node = fb["id"]
                        port.fallback_title = fb.get("title")
                        port.fallback_file = (fb.get("widgets_values") or [None])[0] or None
                ports.append(port)
                k += 1
            # Nano Banana's native autogrow UI removes unused trailing sockets.
            # Keep three logical shared-library roles even before references are bound.
            if gen['type'] == 'GeminiNanoBanana2V2':
                while len(ports) < 3:
                    pos = len(ports)
                    ports.append(Port(len(gen.get('inputs', [])) + pos - k,
                                      f'model.images.image_{pos + 1}', f'IMAGE {pos + 1}', False))
            kind = "video" if role == "video" else "image"
            br = Branch(role, kind, n["id"], gen["id"], ports, None, None, None, None)
            self._read_params(wf, conv, br, gen, nodes, links)
            out[role] = br
        return out

    @staticmethod
    def _designated_loader(wf, role, k):
        """LoadImage node the workflow reserves for port k of this branch, by title convention."""
        if role == "video":
            wanted = [("LOAD FIRST FRAME",), ("LOAD LAST FRAME",)]
            if k >= len(wanted):
                return None
            pats = [re.compile(r"^\s*" + re.escape(wanted[k][0]) + r"\b", re.I)]
        else:
            key = dict(IMAGE_TITLE_KEYS)[role]
            pats = [re.compile(r"^\s*" + re.escape(key) + r"\s*[—–-]\s*IMAGE\s*" + str(k + 1) + r"\b", re.I)]
        for n in wf.get("nodes", []):
            if n["type"] == "LoadImage" and n.get("mode", 0) != 2 and any(p.search(n.get("title") or "") for p in pats):
                return n
        return None

    def _param_input(self, gen, *names):
        for inp in gen.get("inputs", []):
            if _label(inp) in names or inp["name"].lower() in names:
                return inp
        return None

    def _read_params(self, wf, conv: Converter, br: Branch, gen, nodes, links):
        def value_of(names):
            inp = self._param_input(gen, *names)
            if inp is None:
                return None
            if inp.get("link") is not None:
                src = nodes.get(links[inp["link"]][1])
                if src and src["type"].startswith("Primitive"):
                    return (src.get("widgets_values") or [None])[0]
                return None
            if gen["type"] in conv.defs:
                return conv.instance_widget(gen, inp["name"])
            return conv.widget_map(gen).get(inp["name"])

        br.prompt = value_of(("prompt", "text", "positive_prompt"))
        br.seed = value_of(("seed", "noise_seed"))
        if br.kind == "video":
            br.width = value_of(("width",))
            br.height = value_of(("height",))
            br.duration = value_of(("duration",))
            br.fps = value_of(("fram_rate", "frame_rate", "fps"))
        else:
            scale = self._canvas_node(conv, gen)
            if scale is not None:
                wm = conv.widget_map(scale)
                br.width, br.height = wm.get("width"), wm.get("height")
            else:
                br.notes.append("Nano Banana uses provider 1K/2K/4K resolution buckets" if gen['type']=='GeminiNanoBanana2V2'
                                else "No ImageScale/latent size node found: resolution override unavailable")

    @staticmethod
    def _canvas_node(conv: Converter, gen):
        sg = conv.defs.get(gen["type"])
        if not sg:
            return None
        cands = [n for n in sg.get("nodes", []) if n["type"] in ("ImageScale", "EmptyLatentImage", "EmptySD3LatentImage")]
        cands.sort(key=lambda n: 0 if "canvas" in (n.get("title") or "").lower() else 1)
        return cands[0] if cands else None

    @staticmethod
    def _description(wf, branches):
        for n in wf.get("nodes", []):
            if n["type"] in ("MarkdownNote", "Note") and (n.get("title") or "").strip().upper() in ("DESCRIPTION", "SHOT DESCRIPTION"):
                text = ((n.get("widgets_values") or [""])[0] or "").strip()
                if text:
                    return text, "workflow note"
        vid = branches.get("video")
        if vid and vid.prompt:
            first = re.split(r"(?<=[.!?])\s+", vid.prompt.strip(), maxsplit=1)[0]
            return (first[:220] + "…") if len(first) > 220 else first, "video prompt"
        return None, "none"

    # ------------------------------------------------------------------ prompt building
    def build(self, sw: ShotWorkflow, role: str, params: dict, inject: dict[int, str] | None = None) -> dict:
        """Return {"api": prompt, "workflow": modified UI graph, "ports": [...]} for one branch.

        params: prompt, seed, width, height, duration (None = keep workflow value)
        inject: generator port index -> ComfyUI input filename (e.g. "director/x.png")
        """
        if role not in sw.branches:
            raise BlockedError(f"{ROLE_LABELS[role]} is not present in {sw.file}")
        br = sw.branches[role]
        wf = copy.deepcopy(sw.data)
        info = self.object_info()
        conv = Converter(wf, info)
        nodes = {n["id"]: n for n in wf["nodes"]}
        gen = nodes[br.generator_id]
        save = nodes[br.save_id]
        links = wf.setdefault("links", [])
        link_by_id = _links(wf)
        for port in br.ports:
            if port.index >= len(gen.get('inputs', [])):
                gen.setdefault('inputs', []).append({'name': port.name, 'type': 'IMAGE', 'label': port.label, 'link': None})

        def set_param(names, value):
            if value is None:
                return
            inp = self._param_input(gen, *names)
            if inp is None:
                raise BlockedError(f"Parameter {names[0]} not found on {gen.get('title') or gen['type']}")
            if inp.get("link") is not None:
                src = nodes.get(link_by_id[inp["link"]][1])
                if src and src["type"].startswith("Primitive"):
                    src["widgets_values"][0] = value
                    return
                raise BlockedError(f"{names[0]} is driven by {src and src['type']}; cannot override")
            if gen["type"] in conv.defs:
                names_list = conv.instance_widget_names(gen)
                gen["widgets_values"][names_list.index(inp["name"])] = value
            elif not conv.set_widget(gen, inp["name"], value):
                raise BlockedError(f"Cannot set {names[0]}")

        set_param(("prompt", "text", "positive_prompt"), params.get("prompt"))
        set_param(("seed", "noise_seed"), params.get("seed"))
        if br.kind == "video":
            set_param(("width",), params.get("width"))
            set_param(("height",), params.get("height"))
            duration = params.get('duration')
            if duration is not None:
                try:
                    valid = not isinstance(duration, bool) and int(duration) > 0 and float(duration) == int(duration)
                except (TypeError, ValueError, OverflowError):
                    valid = False
                if not valid:
                    raise BlockedError('Video duration must be a positive whole number of seconds')
                set_param(('duration',), int(duration))
        elif params.get("width") and params.get("height"):
            if gen['type']=='GeminiNanoBanana2V2':
                width,height=int(params['width']),int(params['height'])
                ratios=['1:1','1:4','1:8','2:3','3:2','3:4','4:1','4:3','4:5','5:4','8:1','9:16','16:9','21:9']
                ratio=min(ratios,key=lambda r:abs(int(r.split(':')[0])/int(r.split(':')[1])-width/height))
                bucket='1K' if max(width,height)<=1536 else '2K' if max(width,height)<=3072 else '4K'
                conv.set_widget(gen,'model.aspect_ratio',ratio)
                conv.set_widget(gen,'model.resolution',bucket)
            else:
                scale = self._canvas_node(conv, gen)
                if scale is None:
                    raise BlockedError("This branch has no canvas size node; resolution cannot be changed")
                conv.set_widget(scale, "width", int(params["width"]))
                conv.set_widget(scale, "height", int(params["height"]))

        # inject approved upstream images: new LoadImage node wired to the generator port
        next_node = max([n["id"] for n in wf["nodes"]] + [wf.get("last_node_id", 0)]) + 1
        next_link = max([l[0] if isinstance(l, list) else l["id"] for l in links] + [wf.get("last_link_id", 0)]) + 1
        for port_index, filename in (inject or {}).items():
            inp = gen["inputs"][port_index]
            if inp.get("link") is not None:  # detach old source
                old = inp["link"]
                links[:] = [l for l in links if (l[0] if isinstance(l, list) else l["id"]) != old]
                for n in wf["nodes"]:
                    for o in n.get("outputs") or []:
                        if o.get("links") and old in o["links"]:
                            o["links"] = [x for x in o["links"] if x != old]
            wf["nodes"].append({"id": next_node, "type": "LoadImage", "mode": 0, "title": f"DIRECTOR — input → {inp['name']}",
                                "inputs": [], "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": [next_link]},
                                                          {"name": "MASK", "type": "MASK", "links": []}],
                                "widgets_values": [filename, "image"], "pos": [0, 0], "size": [200, 100],
                                "flags": {}, "order": 0, "properties": {}})
            links.append([next_link, next_node, 0, gen["id"], port_index, "IMAGE"])
            inp["link"] = next_link
            next_node += 1
            next_link += 1
        wf["last_node_id"], wf["last_link_id"] = next_node, next_link

        gen["mode"] = 0
        save["mode"] = 0
        api = conv.convert()
        if str(br.save_id) not in api:
            raise BlockedError("Output node was not produced by the converter")
        api = prune(api, str(br.save_id))

        unknown = [f"{k} ({t})" for k, t in conv.unknown.items() if k in api]
        if unknown:
            raise BlockedError("Unknown node types for this ComfyUI: " + ", ".join(unknown))
        # friendly check for mandatory image ports
        for port in br.ports:
            first_mandatory = port.index == br.ports[0].index or br.kind == "video"
            if first_mandatory and gen["inputs"][port.index].get("link") is None:
                hint = ""
                up = UPSTREAM.get(role, {}).get(len([p for p in br.ports if p.index < port.index]))
                if up:
                    hint = f" Approve a take in '{ROLE_LABELS[up]}' first, or connect it in the workflow."
                raise BlockedError(f"{ROLE_LABELS[role]}: mandatory input {port.label} is not connected.{hint}")
        miss = missing_required(api, info)
        if miss:
            raise BlockedError("Missing required inputs: " + ", ".join(f"{c}.{n} (node {i})" for i, c, n in miss[:6]))
        bad = dangling_links(api)
        if bad:
            raise ConverterError(f"Dangling links after pruning: {bad[:4]}")
        return {"api": api, "workflow": wf}
