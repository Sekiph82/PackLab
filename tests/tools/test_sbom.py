"""PL-0516: CycloneDX SBOM from uv.lock is deterministic, complete and never over-claims licences."""

from __future__ import annotations

import tomllib
from pathlib import Path

from tools.release import sbom

REPO = Path(__file__).resolve().parents[2]


def test_sbom_covers_the_lock_deterministically() -> None:
    lock = REPO / "uv.lock"
    first = sbom.render(sbom.generate(lock))
    assert first == sbom.render(sbom.generate(lock))
    bom = sbom.generate(lock)
    assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.5"
    locked = {(p["name"], p["version"]) for p in tomllib.loads(lock.read_text("utf-8"))["package"]}
    listed = {(c["name"], c["version"]) for c in bom["components"]}
    assert listed | {("packlab", bom["metadata"]["component"]["version"])} == locked
    by_name = {c["name"]: c for c in bom["components"]}
    assert by_name["pyside6-essentials"]["scope"] == "required"  # runtime closure
    assert by_name["shiboken6"]["scope"] == "required"  # transitive
    assert by_name["pytest"]["scope"] == "excluded"  # dev only
    assert by_name["pyside6-essentials"]["licenses"] == [{"expression": "LGPL-3.0-only"}]
    assert by_name["pyside6-essentials"]["purl"].startswith("pkg:pypi/pyside6-essentials@")
    unreviewed = [c for c in bom["components"] if "licenses" not in c]
    assert unreviewed and all(
        c["properties"] == [{"name": "packlab:licence_status", "value": "UNREVIEWED"}]
        for c in unreviewed
    )
    refs = {c["bom-ref"] for c in bom["components"]} | {bom["metadata"]["component"]["bom-ref"]}
    assert all(set(d["dependsOn"]) <= refs for d in bom["dependencies"])


def test_licence_comes_only_from_the_registry(tmp_path: Path) -> None:
    lock = tmp_path / "uv.lock"
    lock.write_text(
        'version = 1\n[[package]]\nname = "app"\nversion = "1.0"\nsource = { editable = "." }\n'
        'dependencies = [{ name = "dep_a" }]\n'
        '[[package]]\nname = "dep_a"\nversion = "2.0"\nsource = { registry = "x" }\n',
        encoding="utf-8",
    )
    bom = sbom.generate(lock, None)
    (dep,) = bom["components"]
    assert dep["purl"] == "pkg:pypi/dep-a@2.0" and "licenses" not in dep
    assert dep["scope"] == "required"


def test_licence_claim_is_tied_to_the_locked_version(tmp_path: Path) -> None:
    import json

    lock = tmp_path / "uv.lock"
    lock.write_text(
        'version = 1\n[[package]]\nname = "app"\nversion = "1.0"\nsource = { editable = "." }\n'
        + "".join(
            f'[[package]]\nname = "{n}"\nversion = "2.0"\nsource = {{ registry = "x" }}\n'
            for n in ("exact", "stale", "tree-ok", "tree-stale", "commit")
        ),
        encoding="utf-8",
    )
    tree = "https://example.invalid/p/tree/"
    entries = {
        "exact": {"version": "2.0"},
        "stale": {"version": "1.9"},
        "tree-ok": {"upstream_reference": tree + "2.0"},
        "tree-stale": {"upstream_reference": tree + "v1.9"},
        "commit": {"upstream_reference": tree + "ab" * 20},
    }
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "supplemental_evidence": {
                    n: {"license_identifier": "MIT"} | e for n, e in entries.items()
                }
            }
        ),
        encoding="utf-8",
    )
    bom = sbom.generate(lock, registry)
    licensed = {c["name"] for c in bom["components"] if "licenses" in c}
    assert licensed == {"exact", "tree-ok"}  # commit pins carry no version: UNREVIEWED
