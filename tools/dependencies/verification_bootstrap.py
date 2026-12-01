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


def compare_previews(root_bytes, standalone_bytes, source_commit, platform="linux"):
    if platform not in ("linux", "windows"):
        raise ValueError("Invalid preview platform")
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
        "scope": f"{platform}-dry-run-help-root-and-standalone",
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


def bounded_read(path):
    if path.stat().st_size > MAX_XML_BYTES:
        raise ValueError(f"Oversize evidence: {path.name}")
    return path.read_bytes()


def load_platform(directory, source_commit, platform):
    root, standalone = (bounded_read(directory / name) for name in
                        ("root.dryrun.xml", "standalone.dryrun.xml"))
    report = json.loads(bounded_read(directory / "bootstrap-review.json"))
    expected = compare_previews(root, standalone, source_commit, platform)
    if report != expected:
        raise ValueError(f"{platform} review does not match exact-source XML and digests")
    return parse_preview(root), parse_preview(standalone), expected


def compare_platforms(linux, windows, source_commit, artifact_ids):
    if len(artifact_ids) != 2 or any(not re.fullmatch(r"[1-9][0-9]*", x) for x in artifact_ids) or artifact_ids[0] == artifact_ids[1]:
        raise ValueError("Expected two distinct accepted artifact IDs")
    a, b = linux
    c, d = windows
    report = {
        "schemaVersion": 1,
        "sourceCommit": source_commit,
        "reviewStatus": "UNREVIEWED",
        "enforcement": False,
        "scope": "independent-hosted-linux-windows-dry-run",
        "artifactIds": dict(zip(("linux", "windows"), artifact_ids)),
        "scopes": {},
        "limitations": [
            "Cross-host agreement is not publisher authentication; repositories may be shared.",
            "Dry-run observations do not prove task-time or variant completeness.",
            "Platform-specific entries require review; no automatic union or trust.",
        ],
    }
    for name, left, right in (("root", a, c), ("standalone", b, d),
                              ("union", a | b, c | d)):
        common = left.keys() & right.keys()
        conflicts = [{"identity": list(key), "linux": left[key], "windows": right[key]}
                     for key in sorted(common) if left[key] != right[key]]
        report["scopes"][name] = {
            "linuxArtifacts": len(left), "windowsArtifacts": len(right),
            "overlap": len(common),
            "linuxOnly": [list(key) for key in sorted(left.keys() - right.keys())],
            "windowsOnly": [list(key) for key in sorted(right.keys() - left.keys())],
            "conflicts": conflicts,
        }
    report["comparisonStatus"] = (
        "CONFLICT" if any(scope["conflicts"] for scope in report["scopes"].values())
        else "CONSISTENT_UNREVIEWED"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--directory", type=Path)
    mode.add_argument("--cross-platform-directory", type=Path)
    parser.add_argument("--platform", choices=("linux", "windows"), default="linux")
    parser.add_argument("--linux-artifact-id")
    parser.add_argument("--windows-artifact-id")
    args = parser.parse_args()
    if args.cross_platform_directory:
        directory = args.cross_platform_directory
        linux = load_platform(directory / "linux", args.source_commit, "linux")
        windows = load_platform(directory / "windows", args.source_commit, "windows")
        report = compare_platforms(linux[:2], windows[:2], args.source_commit,
                                   (args.linux_artifact_id or "", args.windows_artifact_id or ""))
        report["inputReviews"] = {"linux": linux[2], "windows": windows[2]}
        (directory / "cross-platform-review.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        for name, scope in report["scopes"].items():
            print(f"{name}: Linux={scope['linuxArtifacts']} Windows={scope['windowsArtifacts']} "
                  f"overlap={scope['overlap']} Linux-only={len(scope['linuxOnly'])} "
                  f"Windows-only={len(scope['windowsOnly'])} conflicts={len(scope['conflicts'])}")
        if report["comparisonStatus"] == "CONFLICT":
            raise ValueError("Cross-platform observed checksum conflict; review required")
        print("Cross-platform comparison PASS (UNREVIEWED)")
        return
    directory = args.directory
    paths = [directory / name for name in ("root.dryrun.xml", "standalone.dryrun.xml")]
    for path in paths:
        if path.stat().st_size > MAX_XML_BYTES:
            raise ValueError(f"Oversize preview: {path.name}")
    result = compare_previews(*(path.read_bytes() for path in paths), args.source_commit, args.platform)
    output = directory / "bootstrap-review.json"
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Verification bootstrap evidence PASS (UNREVIEWED): root={result['root']['artifacts']}, "
          f"standalone={result['standalone']['artifacts']}, overlap={result['overlap']}, "
          f"root-only={len(result['rootOnly'])}, standalone-only={len(result['standaloneOnly'])}")


if __name__ == "__main__":
    main()
