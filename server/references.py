"""Shared references and Director takes, without inferring creative acceptance.

The spatial plan owns atlas acceptance. Director owns shot-take approval.
This catalog joins them for browsing and explicit, hash-pinned input bindings.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from store import IMAGE_EXT
from workflows import BlockedError


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class ReferenceCatalog:
    def __init__(self, root, assets, state):
        self.root = Path(root).resolve()
        self.assets, self.state = assets, state
        self._hashes = {}

    def digest(self, path):
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in self._hashes:
            self._hashes[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        return self._hashes[key]

    def local(self, value):
        if not value:
            return None
        p = (self.root / value).resolve()
        if not p.is_relative_to(self.root):
            return None
        return p

    def snapshot(self):
        plan = read_json(self.root / "reference_images/spatial/OPENING_LIBRARY_PLAN.json", {})
        site = plan.get("site", {})
        revision = f"{site.get('id', 'unknown')}/{site.get('revision', 'unknown')}"
        entries = []

        def add(id, label, path, kind, status, **extra):
            p = self.local(path)
            exists = bool(p and p.is_file() and p.suffix.lower() in IMAGE_EXT)
            digest = self.digest(p) if exists else None
            expected = extra.pop("expected_sha256", None)
            if expected and digest != expected:
                status = "changed" if exists else "missing"
            blocked = status.startswith(("BLOCKED", "QUARANTINED", "REJECTED")) or status in ("missing", "planned", "changed", "placeholder")
            entries.append({"id": id, "label": label, "path": str(p) if p else None,
                            "kind": kind, "status": status, "exists": exists,
                            "sha256": digest, "selectable": exists and not blocked,
                            "url": f"/api/library/{id}/image" if exists else None, **extra})

        for c in plan.get("characters", []):
            add(f"character:{c['id']}", c["id"], c.get("source_path"), "identity",
                "provided_candidate" if c.get("source_path") else "missing",
                expected_sha256=c.get("source_sha256"), identity=c["id"],
                approval_scope="none", camera="Identity sheet; not a scene viewpoint")
        # Include other reusable identities without assigning them to the opening sequence.
        folder = self.root / "reference_images/characters"
        for p in sorted(folder.glob("*")):
            if p.suffix.lower() in IMAGE_EXT and not any(e["path"] == str(p.resolve()) for e in entries):
                add(f"character:{p.stem}", p.stem, str(p), "identity",
                    "placeholder" if ".placeholder" in p.name else "provided_candidate",
                    identity=p.stem, approval_scope="none")
        for s in plan.get("sources", []):
            add(f"source:{s['id']}", s["role"], s.get("path"), "location", "provided_candidate",
                expected_sha256=s.get("sha256"), location_revision=revision,
                approval_scope="none", camera=s["role"])
        for v in plan.get("views", []):
            accepted = (v.get("status") in ("accepted", "approved") and v.get("accepted_path")
                        and v.get("accepted_sha256") and v.get("user_decision"))
            add(f"view:{v['id']}", f"{v['id']} · {v['title']}", v.get("accepted_path"),
                "location", "atlas_accepted" if accepted else "planned",
                expected_sha256=v.get("accepted_sha256"), location_revision=revision,
                approval_scope="atlas" if accepted else "none", camera=v.get("camera"),
                coverage=[v["id"]], shots=v.get("shots", []), overlap_with=v.get("overlap_with", []))
        legacy = read_json(self.root / "reference_images/REFERENCE_LIBRARY.json", {})
        for name, loc in legacy.get("locations", {}).items():
            for view, v in loc.get("views", {}).items():
                add(f"location:{name}:{view}", f"{loc.get('name', name)} · {view}", v.get("path"),
                    "location", "missing" if v.get("status") == "missing" else "provided_candidate",
                    location_revision=revision if name in ("clinic_approach", "silver_bus", "forest_main_road") else None,
                    approval_scope="none", camera=v.get("description"),
                    catalog_source="legacy file inventory only; no shot numbering authority")
        manifest = read_json(self.root / "reference_images/spatial/candidates/direct_opening_v01/manifest.json", {})
        audit = read_json(self.local(manifest.get("latest_reassessment")) or "", {})
        rows = {r["asset_id"]: r for r in audit.get("rows", [])}
        for a in manifest.get("assets", []):
            review = rows.get(a["asset_id"], {})
            add(f"atlas:{a['asset_id']}", a["asset_id"], a.get("output_path"), "location",
                review.get("disposition", "unreviewed_candidate"),
                expected_sha256=a.get("output_sha256"), location_revision=a.get("location_revision"),
                approval_scope="none", camera=a.get("camera"), coverage=a.get("coverage", []),
                review=a.get("review_path"), issues=review.get("issues"),
                origin="agent_generated", agent=a.get("generating_and_reviewing_agent"), assessment_path=a.get("review_path"),
                observed=review.get("actual_visual_observation"))
        for a in self.assets.list("candidates"):
            if a.get("kind") != "image":
                continue
            current = self.state.approved(a["shot"], a["role"])["current"] == a["id"]
            _, media, _ = self.assets.find(a["id"])
            add(f"director:{a['id']}", f"{a['shot']} · {a['role']} · {a['created']}", str(media),
                "environment" if a["role"].startswith("env_") else "frame",
                "shot_approved" if current else "candidate", approval_scope="shot" if current else "none",
                shot=a["shot"], role=a["role"], source_asset=a["id"], inputs=a.get("inputs"),
                location_revision=a.get("location_revision"), camera="Shot endpoint; atlas compatibility unverified")
        return {"entries": entries, "site": site, "shot_coverage": plan.get("shot_coverage", []),
                "policy": "Shot approval does not accept an atlas view. Candidate use requires explicit draft selection. No automatic wiring or approval."}

    def get(self, id):
        for e in self.snapshot()["entries"]:
            if e["id"] == id:
                return e
        raise BlockedError(f"Shared reference '{id}' no longer exists")

    def validate_binding(self, binding, role, pos):
        if not isinstance(binding, dict) or not binding.get("id") or not binding.get("sha256"):
            raise BlockedError("Shared input needs a library ID and a pinned image hash")
        e = self.get(binding["id"])
        if not e["selectable"]:
            raise BlockedError(f"{e['label']}: {e['status']} reference cannot be used")
        if e["sha256"] != binding["sha256"]:
            raise BlockedError(f"{e['label']}: image changed since selection; review and select it again")
        if e["approval_scope"] == "none" and binding.get("draft") is not True:
            raise BlockedError(f"{e['label']}: unapproved reference needs explicit draft use")
        # Image workflows accept explicit references from any shared image library.
        # Port labels describe prompt roles, not immutable character assignments.
        allowed = {'frame'} if role == 'video' else {'location', 'environment', 'identity', 'frame'}
        if e['kind'] not in allowed:
            raise BlockedError(f"{e['label']}: {e['kind']} is incompatible with this input")
        return e
