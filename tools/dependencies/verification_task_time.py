"""Observe Gradle verification generation during selected real task execution.

This is evidence collection, not enforcement or independent publisher trust.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

from verification_bootstrap import bounded_read, load_platform, parse_preview

# These are requested tasks, not an assertion that all dependency-resolution
# paths, variants, connected devices or task actions are covered.
PLAN = {
    "root": [
        ":app:tv:assembleRelease",
        ":app:tv:bundleRelease",
        ":app:phone:assembleRelease",
        ":app:phone:bundleRelease",
        ":app:tv:testDebugUnitTest",
        ":app:phone:testDebugUnitTest",
        ":core:database:testDebugUnitTest",
        ":app:tv:assembleDebugAndroidTest",
        ":app:phone:assembleDebugAndroidTest",
        ":core:database:assembleDebugAndroidTest",
        ":app:tv:lintDebug",
        ":app:phone:lintDebug",
        ":app:tv:cyclonedxDirectBom",
        ":benchmark:macrobenchmark:assembleBenchmarkRelease",
        ":benchmark:macrobenchmark:assembleNonMinifiedRelease",
    ],
    "standalone": [":convention:test"],
}
MAX_LOG_BYTES = 64 * 1024 * 1024
TASK_LINE = re.compile(r"^> Task (:\S+)(?: ([A-Z-]+))?\s*$", re.MULTILINE)


def validate_log(data, tasks):
    if not data or len(data) > MAX_LOG_BYTES:
        raise ValueError("Invalid execution log size")
    # PowerShell Tee-Object may emit UTF-8 BOM; tolerate CRLF.
    log = data.decode("utf-8-sig").replace("\r\n", "\n")
    if not re.search(r"^BUILD SUCCESSFUL(?: in .+)?\s*$", log, re.MULTILINE):
        raise ValueError("Missing successful Gradle execution marker")
    if re.search(r"^BUILD FAILED\b", log, re.MULTILINE):
        raise ValueError("Gradle failure marker present")
    outcomes = {}
    for task, status in TASK_LINE.findall(log):
        if task in tasks:
            if task in outcomes:
                raise ValueError(f"Duplicate requested task: {task}")
            outcomes[task] = status or "EXECUTED"
    missing = set(tasks) - outcomes.keys()
    if missing:
        raise ValueError(f"Missing requested tasks: {sorted(missing)}")
    rejected = {key: value for key, value in outcomes.items()
                if value not in ("EXECUTED", "UP-TO-DATE")}
    if rejected:
        raise ValueError(f"Unexpected requested task outcomes: {rejected}")
    # Unit-test actions and SBOM generation are not merely lifecycle tasks.
    for task in tasks:
        if (task.endswith(":test") or task.endswith(":testDebugUnitTest")
                or task.endswith(":cyclonedxDirectBom")) and outcomes[task] != "EXECUTED":
            raise ValueError(f"Expected actual test or SBOM task execution: {task}")
    return outcomes


def compare_maps(preview, executed):
    common = preview.keys() & executed.keys()
    return {
        "dryRunArtifacts": len(preview),
        "executedArtifacts": len(executed),
        "overlap": len(common),
        "dryRunOnly": [list(key) for key in sorted(preview.keys() - executed.keys())],
        "executionOnly": [
            {"identity": list(key), "sha256": executed[key]}
            for key in sorted(executed.keys() - preview.keys())
        ],
        "conflicts": [
            {"identity": list(key), "dryRun": preview[key], "executed": executed[key]}
            for key in sorted(common) if preview[key] != executed[key]
        ],
    }


def union_checked(root, standalone):
    common = root.keys() & standalone.keys()
    conflicts = sorted(key for key in common if root[key] != standalone[key])
    if conflicts:
        raise ValueError(f"Root/standalone execution hash conflict: {conflicts[:10]}")
    return root | standalone


def compare_execution(preview, executed, logs, source_commit, platform, artifact_id):
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("Expected full source SHA")
    if platform not in ("linux", "windows"):
        raise ValueError("Invalid platform")
    if not re.fullmatch(r"[1-9][0-9]*", artifact_id):
        raise ValueError("Expected exact preview artifact ID")
    maps = {scope: parse_preview(executed[scope]) for scope in PLAN}
    outcomes = {scope: validate_log(logs[scope], PLAN[scope]) for scope in PLAN}
    a, b = preview
    root, standalone = maps["root"], maps["standalone"]
    scopes = {
        "root": compare_maps(a, root),
        "standalone": compare_maps(b, standalone),
        "union": compare_maps(union_checked(a, b), union_checked(root, standalone)),
    }
    return {
        "schemaVersion": 1,
        "sourceCommit": source_commit,
        "platform": platform,
        "previewArtifactId": artifact_id,
        "reviewStatus": "UNREVIEWED",
        "enforcement": False,
        "scope": "selected-real-gradle-tasks-with-checksum-generation",
        "comparisonStatus": ("CONFLICT" if any(s["conflicts"] for s in scopes.values())
                             else "CONSISTENT_UNREVIEWED"),
        "requestedTasks": PLAN,
        "taskOutcomes": outcomes,
        "executionEvidence": {
            scope: {"xmlSha256": hashlib.sha256(executed[scope]).hexdigest(),
                    "logSha256": hashlib.sha256(logs[scope]).hexdigest()}
            for scope in PLAN
        },
        "scopes": scopes,
        "limitations": [
            "Gradle generation also resolves configurations outside requested tasks.",
            "Observed additional identities are not exact task-level provenance.",
            "Connected instrumentation and other unexecuted variants are not covered.",
            "Both invocations share one fresh runner-local Gradle user home.",
            "Observed checksums are not independent publisher authentication.",
            "No generated metadata is used for subsequent Gradle execution.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-plan", action="store_true")
    parser.add_argument("--source-commit")
    parser.add_argument("--platform", choices=("linux", "windows"))
    parser.add_argument("--preview-artifact-id")
    parser.add_argument("--preview-directory", type=Path)
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    if args.print_plan:
        print(json.dumps(PLAN))
        return
    if not all((args.source_commit, args.platform, args.preview_artifact_id,
                args.preview_directory, args.directory)):
        parser.error("Evidence comparison requires source, platform, artifact ID and directories")
    a, b, review = load_platform(args.preview_directory, args.source_commit, args.platform)
    executed = {scope: bounded_read(args.directory / f"{scope}.executed.xml") for scope in PLAN}
    logs = {}
    for scope in PLAN:
        path = args.directory / f"{scope}.log"
        if path.stat().st_size > MAX_LOG_BYTES:
            raise ValueError(f"Oversize task log: {scope}")
        logs[scope] = path.read_bytes()
    result = compare_execution((a, b), executed, logs, args.source_commit,
                               args.platform, args.preview_artifact_id)
    result["dryRunReview"] = review
    (args.directory / "task-time-review.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for scope, report in result["scopes"].items():
        print(f"{scope}: dry-run={report['dryRunArtifacts']} executed={report['executedArtifacts']} "
              f"overlap={report['overlap']} dry-run-only={len(report['dryRunOnly'])} "
              f"execution-only={len(report['executionOnly'])} conflicts={len(report['conflicts'])}")
    if result["comparisonStatus"] == "CONFLICT":
        raise ValueError("Observed checksum conflict; review required")
    print("Task-time verification evidence PASS (UNREVIEWED)")


if __name__ == "__main__":
    main()
