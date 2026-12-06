import json
import tempfile
import unittest
from pathlib import Path

from test_verification_bootstrap import artifact, preview
from test_verification_task_time import task_log
from verification_bootstrap import compare_previews, parse_preview
from verification_task_time import PLAN, compare_execution
from verification_provenance import build_ledger, review_kind

SHA = "a" * 40
IDS = {"linux": {"preview": "11", "execution": "12"},
       "windows": {"preview": "21", "execution": "22"}}


def fixture(directory, platform, root, standalone, executed_root=None, executed_standalone=None,
            logs=None):
    p = directory / platform / "preview"
    e = directory / platform / "execution"
    p.mkdir(parents=True, exist_ok=True)
    e.mkdir(parents=True, exist_ok=True)
    report = compare_previews(root, standalone, SHA, platform)
    (p / "root.dryrun.xml").write_bytes(root)
    (p / "standalone.dryrun.xml").write_bytes(standalone)
    (p / "bootstrap-review.json").write_text(json.dumps(report), encoding="utf-8")
    xml = {"root": executed_root or root, "standalone": executed_standalone or standalone}
    logs = logs or {scope: task_log(tasks) for scope, tasks in PLAN.items()}
    for scope in PLAN:
        (e / f"{scope}.executed.xml").write_bytes(xml[scope])
        (e / f"{scope}.log").write_bytes(logs[scope])
    result = compare_execution((parse_preview(root), parse_preview(standalone)),
                               xml, logs, SHA, platform, IDS[platform]["preview"])
    result["dryRunReview"] = report
    (e / "task-time-review.json").write_text(json.dumps(result), encoding="utf-8")


class ProvenanceLedgerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def test_complete_union_and_platform_observations(self):
        shared = preview()
        for p in IDS:
            fixture(self.path, p, shared, shared,
                    preview(artifact() + artifact(p + ".jar") + artifact("n-1.pom")))
        first = build_ledger(self.path, SHA, "99", IDS)
        self.assertEqual(first, build_ledger(self.path, SHA, "99", IDS))
        self.assertEqual(4, first["counts"]["identities"])
        self.assertEqual(4, first["counts"]["unreviewed"])
        self.assertFalse(first["enforcement"])
        entries = {x["identity"][-1]: x for x in first["entries"]}
        self.assertEqual(8, len(entries["n-1.jar"]["observations"]))
        self.assertEqual({"linux"}, {x["platform"] for x in entries["linux.jar"]["observations"]})
        self.assertTrue(all(x["reviewStatus"] == "UNREVIEWED" for x in entries.values()))

    def test_dryrun_only_is_not_dropped(self):
        before = preview(artifact() + artifact("only.pom"))
        for p in IDS:
            fixture(self.path, p, before, preview(), preview())
        ledger = build_ledger(self.path, SHA, "99", IDS)
        entry = next(x for x in ledger["entries"] if x["identity"][-1] == "only.pom")
        self.assertEqual({"preview"}, {x["stage"] for x in entry["observations"]})

    def test_cross_platform_conflict(self):
        fixture(self.path, "linux", preview(), preview())
        other = preview(artifact(checksum="b" * 64))
        fixture(self.path, "windows", other, other)
        with self.assertRaisesRegex(ValueError, "Cross-input checksum conflict"):
            build_ledger(self.path, SHA, "99", IDS)

    def test_tampered_report_and_duplicate_ids(self):
        for p in IDS:
            fixture(self.path, p, preview(), preview())
        duplicate = {"linux": IDS["linux"], "windows": IDS["linux"]}
        with self.assertRaises(ValueError):
            build_ledger(self.path, SHA, "99", duplicate)
        path = self.path / "linux/execution/task-time-review.json"
        report = json.loads(path.read_text())
        report["enforcement"] = True
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "inconsistent task-time report"):
            build_ledger(self.path, SHA, "99", IDS)

    def test_lifecycle_up_to_date_not_accepted(self):
        logs = {scope: task_log(tasks) for scope, tasks in PLAN.items()}
        logs["root"] = logs["root"].replace(b":app:tv:lintDebug\n", b":app:tv:lintDebug UP-TO-DATE\n")
        for p in IDS:
            fixture(self.path, p, preview(), preview(), logs=logs)
        with self.assertRaisesRegex(ValueError, "actual execution"):
            build_ledger(self.path, SHA, "99", IDS)

    def test_kind_is_triage_not_trust(self):
        self.assertEqual("plugin-marker-candidate", review_kind(("g", "x.gradle.plugin", "1", "x.pom")))
        self.assertEqual("binary", review_kind(("g", "x", "1", "x.aar")))
        self.assertEqual("metadata", review_kind(("g", "x", "1", "x.module")))
        self.assertEqual("other", review_kind(("g", "x", "1", "x.txt")))


if __name__ == "__main__":
    unittest.main()
