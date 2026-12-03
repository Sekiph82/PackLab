"""PL-0516: deterministic CycloneDX 1.5 JSON SBOM from ``uv.lock``.

    python -m tools.release.sbom [--lock uv.lock] [--registry REGISTRY_JSON] [--output FILE]

Every locked package becomes a component (name, version, ``pkg:pypi`` purl). Packages reached
from the project's runtime dependencies are scope ``required``; dev/workflow-only tools are
``excluded``. A licence is stated only where ``windows_component_license_registry.json``
records one; everything else is left without a licence claim and marked
``packlab:licence_status=UNREVIEWED`` — this SBOM never clears redistribution, and public builds
stay blocked by the licence gate. Python packages only: native payloads (OCCT, Qt DLLs,
COLMAP/OpenMVS) are covered by the PL-0350 native inventory, not here. No timestamp: the same
lock and registry always give byte-identical output. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
import uuid
from pathlib import Path
from typing import Any

_TREE_VERSION = re.compile(r"/tree/v?([0-9]+(?:\.[0-9]+)+[0-9A-Za-z.+-]*)(?:/|$)")
REPO = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = REPO / "tools" / "packaging" / "windows_component_license_registry.json"


def _purl(name: str, version: str) -> str:
    return f"pkg:pypi/{name.lower().replace('_', '-')}@{version}"


def _evidence_version_matches(entry: dict[str, Any], locked: str | None) -> bool:
    """A licence claim counts only for the version it was reviewed at: an explicit
    ``version``, else a version-like ``.../tree/<version>`` in ``upstream_reference``. Entries
    with neither (commit pins, tag refs) are not tied to a version: UNREVIEWED."""
    if "version" in entry:
        return str(entry["version"]) == locked
    match = _TREE_VERSION.search(str(entry.get("upstream_reference", "")))
    return match is not None and match.group(1) == locked


def generate(lock_path: Path, registry_path: Path | None = DEFAULT_REGISTRY) -> dict[str, Any]:
    raw = Path(lock_path).read_bytes()
    packages = tomllib.loads(raw.decode("utf-8"))["package"]
    registry: dict[str, Any] = {}
    if registry_path is not None:
        registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    locked = {p["name"]: p["version"] for p in packages}
    licences = {
        name: entry["license_identifier"]
        for name, entry in registry.get("supplemental_evidence", {}).items()
        if isinstance(entry, dict)
        and entry.get("license_identifier")
        and _evidence_version_matches(entry, locked.get(name))
    }
    roots = [p for p in packages if "editable" in p["source"] or "virtual" in p["source"]]
    if len(roots) != 1:
        raise ValueError(f"expected one project package in the lock, found {len(roots)}")
    root = roots[0]
    by_name = {p["name"]: p for p in packages}
    runtime: set[str] = set()
    pending = [d["name"] for d in root.get("dependencies", [])]
    while pending:  # transitive closure of the runtime dependencies
        name = pending.pop()
        if name not in runtime:
            runtime.add(name)
            pending.extend(d["name"] for d in by_name[name].get("dependencies", []))

    def ref(p: dict[str, Any]) -> str:
        return _purl(p["name"], p["version"])

    components = []
    for p in sorted(packages, key=lambda p: (p["name"], p["version"])):
        if p is root:
            continue
        component: dict[str, Any] = {
            "type": "library",
            "bom-ref": ref(p),
            "name": p["name"],
            "version": p["version"],
            "purl": ref(p),
            "scope": "required" if p["name"] in runtime else "excluded",
        }
        if p["name"] in licences:
            component["licenses"] = [{"expression": licences[p["name"]]}]
        else:
            component["properties"] = [{"name": "packlab:licence_status", "value": "UNREVIEWED"}]
        components.append(component)
    dependencies = []
    for p in sorted(packages, key=lambda p: (p["name"], p["version"])):
        names = {d["name"] for d in p.get("dependencies", [])}
        for group in p.get("dev-dependencies", {}).values():
            names |= {d["name"] for d in group}
        dependencies.append(
            {"ref": ref(p), "dependsOn": sorted(ref(by_name[n]) for n in names if n in by_name)}
        )
    lock_sha = hashlib.sha256(raw).hexdigest()
    project = {"type": "application", "bom-ref": ref(root), "name": root["name"]}
    project |= {"version": root["version"], "purl": ref(root)}
    if root["name"] in licences:
        project["licenses"] = [{"expression": licences[root["name"]]}]
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'uv.lock:' + lock_sha)}",
        "version": 1,
        "metadata": {
            "component": project,
            "properties": [
                {"name": "packlab:uv_lock_sha256", "value": lock_sha},
                {"name": "packlab:release_authorization", "value": "NOT_RELEASE_AUTHORIZED"},
            ],
        },
        "components": components,
        "dependencies": dependencies,
    }


def render(bom: dict[str, Any]) -> bytes:
    return (json.dumps(bom, indent=2, sort_keys=True) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sbom")
    parser.add_argument("--lock", type=Path, default=REPO / "uv.lock")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    data = render(generate(args.lock, args.registry))
    if args.output is None:
        sys.stdout.buffer.write(data)
    else:
        args.output.write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
