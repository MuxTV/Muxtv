"""Prepare an observation ledger for manual publisher provenance review.

Never downloads dependencies, establishes trust, or writes Gradle metadata.
Input directories must be extracted from independently digest-checked artifacts.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from verification_bootstrap import bounded_read, load_platform, parse_preview
from verification_task_time import MAX_LOG_BYTES, PLAN, compare_execution

PLATFORMS = ("linux", "windows")


def review_kind(identity):
    _, module, _, filename = identity
    if filename.endswith(".pom") and module.endswith(".gradle.plugin"):
        return "plugin-marker-candidate"
    if filename.endswith((".jar", ".aar", ".zip", ".exe", ".so", ".dll", ".klib")):
        return "binary"
    if filename.endswith((".pom", ".module")):
        return "metadata"
    return "other"


def build_ledger(directory, source, run_id, artifact_ids):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Expected full evidence source SHA")
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("Expected exact evidence run ID")
    if set(artifact_ids) != set(PLATFORMS):
        raise ValueError("Expected both platform inputs")
    ids = []
    for platform in PLATFORMS:
        if set(artifact_ids[platform]) != {"preview", "execution"}:
            raise ValueError("Expected preview and execution IDs")
        ids.extend(artifact_ids[platform].values())
    if len(set(ids)) != 4 or any(not re.fullmatch(r"[1-9][0-9]*", x) for x in ids):
        raise ValueError("Expected four distinct positive artifact IDs")

    entries = {}
    evidence = {}
    for platform in PLATFORMS:
        paths = directory / platform
        preview = load_platform(paths / "preview", source, platform)
        execution = paths / "execution"
        xml = {scope: bounded_read(execution / f"{scope}.executed.xml") for scope in PLAN}
        logs = {}
        for scope in PLAN:
            path = execution / f"{scope}.log"
            if path.stat().st_size > MAX_LOG_BYTES:
                raise ValueError(f"Oversize task log: {scope}")
            logs[scope] = path.read_bytes()
        expected = compare_execution(preview[:2], xml, logs, source, platform,
                                     artifact_ids[platform]["preview"])
        expected["dryRunReview"] = preview[2]
        actual = json.loads(bounded_read(execution / "task-time-review.json"))
        if expected != actual or expected["comparisonStatus"] != "CONSISTENT_UNREVIEWED":
            raise ValueError(f"{platform} inconsistent task-time report")
        if any(outcome != "EXECUTED" for scope in PLAN
               for outcome in expected["taskOutcomes"][scope].values()):
            raise ValueError(f"{platform} requires actual execution of every requested task")
        evidence[platform] = {
            "artifactIds": artifact_ids[platform],
            "dryRunXmlSha256": {scope: preview[2][scope]["sha256"] for scope in PLAN},
            "executionEvidence": expected["executionEvidence"],
        }
        for scope, dryrun_map in zip(PLAN, preview[:2]):
            for stage, mapping in (("preview", dryrun_map), ("execution", parse_preview(xml[scope]))):
                for identity, checksum in mapping.items():
                    entry = entries.setdefault(identity, {
                        "identity": list(identity), "observedSha256": checksum,
                        "kind": review_kind(identity), "reviewStatus": "UNREVIEWED",
                        "observations": [],
                    })
                    if entry["observedSha256"] != checksum:
                        raise ValueError(f"Cross-input checksum conflict: {identity}")
                    entry["observations"].append({
                        "platform": platform, "scope": scope, "stage": stage,
                        "artifactId": artifact_ids[platform][stage],
                    })
    ordered = [entries[key] for key in sorted(entries)]
    return {
        "schemaVersion": 1,
        "sourceCommit": source,
        "evidenceRunId": run_id,
        "reviewStatus": "UNREVIEWED",
        "enforcement": False,
        "inputEvidence": evidence,
        "counts": {"identities": len(ordered),
                   "byKind": dict(sorted(Counter(x["kind"] for x in ordered).items())),
                   "unreviewed": len(ordered)},
        "entries": ordered,
        "limitations": [
            "Artifact IDs are caller-provided labels; download and ZIP digest validation are external prerequisites.",
            "Observed checksums and group names do not authenticate publishers.",
            "Kind is filename-based triage only; all entries require review.",
            "No active metadata, signature trust, or completeness claim is established.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--run-id", required=True)
    for platform in PLATFORMS:
        for stage in ("preview", "execution"):
            parser.add_argument(f"--{platform}-{stage}-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ids = {p: {s: getattr(args, f"{p}_{s}_id") for s in ("preview", "execution")}
           for p in PLATFORMS}
    report = build_ledger(args.directory, args.source_commit, args.run_id, ids)
    if args.output.suffix != ".json":
        parser.error("Review ledger output must be JSON")
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, sort_keys=True, indent=2)
        out.write("\n")
    print(f"Provenance review queue: {report['counts']['identities']} UNREVIEWED identities")


if __name__ == "__main__":
    main()
