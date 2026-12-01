"""Review-only Gradle SHA-256 bootstrap evidence; never activate metadata."""

import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{https://schema.gradle.org/dependency-verification}"
MAX_XML_BYTES = 32 * 1024 * 1024


def tag(name):
    return NS + name


def required_attr(element, name):
    value = element.get(name)
    if not value or value != value.strip():
        raise ValueError(f"Missing or invalid {name}")
    return value


def parse_preview(data):
    if not data or len(data) > MAX_XML_BYTES:
        raise ValueError("Invalid preview size")
    xml = data.decode("utf-8-sig")
    if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise ValueError("DTD and entities are not permitted")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("Malformed verification preview") from exc
    if root.tag != tag("verification-metadata"):
        raise ValueError("Unexpected verification metadata root")
    if [node.tag for node in root] != [tag("configuration"), tag("components")]:
        raise ValueError("Unexpected verification metadata sections")
    config, components = root
    expected = {tag("verify-metadata"): "true", tag("verify-signatures"): "false"}
    seen = {}
    for entry in config:
        if entry.tag not in expected or entry.tag in seen or len(entry) or entry.attrib:
            raise ValueError("Unexpected or duplicate verification policy")
        seen[entry.tag] = (entry.text or "").strip()
    if seen != expected:
        raise ValueError("Expected checksum-only policy with metadata verification")
    result = {}
    component_ids = set()
    for component in components:
        if component.tag != tag("component") or set(component.attrib) != {"group", "name", "version"}:
            raise ValueError("Unexpected component element")
        gav = tuple(required_attr(component, attr) for attr in ("group", "name", "version"))
        if gav in component_ids or not len(component):
            raise ValueError(f"Duplicate or empty component: {gav}")
        component_ids.add(gav)
        for artifact in component:
            if artifact.tag != tag("artifact") or set(artifact.attrib) != {"name"}:
                raise ValueError("Unexpected artifact element")
            key = gav + (required_attr(artifact, "name"),)
            if key in result:
                raise ValueError(f"Duplicate artifact: {key}")
            if len(artifact) != 1 or artifact[0].tag != tag("sha256") or len(artifact[0]):
                raise ValueError(f"Expected exactly one SHA-256 without alternatives: {key}")
            if not set(artifact[0].attrib) <= {"value", "origin", "reason"}:
                raise ValueError(f"Unexpected checksum attributes: {key}")
            checksum = required_attr(artifact[0], "value")
            if not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
                raise ValueError(f"Invalid SHA-256: {key}")
            result[key] = checksum.lower()
    if not result:
        raise ValueError("Empty verification preview")
    return result


def compare_previews(root_bytes, standalone_bytes, source_commit):
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("Expected full source SHA")
    root = parse_preview(root_bytes)
    standalone = parse_preview(standalone_bytes)
    common = root.keys() & standalone.keys()
    conflicts = sorted(key for key in common if root[key] != standalone[key])
    if conflicts:
        raise ValueError(f"Conflicting observed hashes: {conflicts[:10]}")
    return {
        "schemaVersion": 1,
        "sourceCommit": source_commit,
        "scope": "linux-dry-run-help-root-and-standalone",
        "reviewStatus": "UNREVIEWED",
        "enforcement": False,
        "root": {"artifacts": len(root), "sha256": hashlib.sha256(root_bytes).hexdigest()},
        "standalone": {"artifacts": len(standalone), "sha256": hashlib.sha256(standalone_bytes).hexdigest()},
        "overlap": len(common),
        "rootOnly": [list(key) for key in sorted(root.keys() - standalone.keys())],
        "standaloneOnly": [list(key) for key in sorted(standalone.keys() - root.keys())],
        "limitations": [
            "Observed checksums are not independently authenticated.",
            "Both previews use one fresh hosted runner and shared isolated Gradle user home.",
            "Dry-run help can miss task-time resolution and other OS/variant artifacts.",
            "No active verification metadata, locking or publisher trust is established.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    directory = args.directory
    paths = [directory / name for name in ("root.dryrun.xml", "standalone.dryrun.xml")]
    for path in paths:
        if path.stat().st_size > MAX_XML_BYTES:
            raise ValueError(f"Oversize preview: {path.name}")
    result = compare_previews(*(path.read_bytes() for path in paths), args.source_commit)
    output = directory / "bootstrap-review.json"
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Verification bootstrap evidence PASS (UNREVIEWED): root={result['root']['artifacts']}, "
          f"standalone={result['standalone']['artifacts']}, overlap={result['overlap']}, "
          f"root-only={len(result['rootOnly'])}, standalone-only={len(result['standaloneOnly'])}")


if __name__ == "__main__":
    main()
