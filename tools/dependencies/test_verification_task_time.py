import unittest

from test_verification_bootstrap import preview
from verification_bootstrap import parse_preview
from verification_task_time import PLAN, compare_execution, compare_maps, union_checked, validate_log

SHA = "a" * 40
HASH = "a" * 64
OTHER = "b" * 64


def task_log(tasks):
    return ("\n".join(f"> Task {task}" for task in tasks) + "\nBUILD SUCCESSFUL in 1s\n").encode()


class TaskTimeVerificationTest(unittest.TestCase):
    def test_execution_report(self):
        data = preview()
        mapping = parse_preview(data)
        report = compare_execution((mapping, mapping),
                                   {scope: data for scope in PLAN},
                                   {scope: task_log(tasks) for scope, tasks in PLAN.items()},
                                   SHA, "windows", "123")
        self.assertEqual("CONSISTENT_UNREVIEWED", report["comparisonStatus"])
        self.assertFalse(report["enforcement"])
        self.assertEqual(0, len(report["scopes"]["union"]["executionOnly"]))
        self.assertEqual("123", report["previewArtifactId"])
        self.assertEqual(PLAN, report["requestedTasks"])

    def test_artifact_delta_and_conflict(self):
        shared = ("g", "a", "1", "a.jar")
        old = ("g", "b", "1", "b.jar")
        new = ("g", "c", "1", "c.jar")
        report = compare_maps({shared: HASH, old: HASH}, {shared: OTHER, new: HASH})
        self.assertEqual([list(old)], report["dryRunOnly"])
        self.assertEqual([{"identity": list(new), "sha256": HASH}], report["executionOnly"])
        self.assertEqual([{"identity": list(shared), "dryRun": HASH, "executed": OTHER}],
                         report["conflicts"])
        with self.assertRaises(ValueError):
            union_checked({shared: HASH}, {shared: OTHER})

    def test_log_rejections(self):
        tasks = [":app:tv:testDebugUnitTest", ":app:tv:assembleRelease"]
        good = task_log(tasks)
        self.assertEqual("EXECUTED", validate_log(good, tasks)[tasks[0]])
        self.assertEqual("UP-TO-DATE", validate_log(good.replace(
            b":assembleRelease\n", b":assembleRelease UP-TO-DATE\n"), tasks)[tasks[1]])
        for bad in (
            b"",
            good.replace(b"BUILD SUCCESSFUL", b"BUILD FAILED"),
            good.replace(b"> Task :app:tv:assembleRelease\n", b""),
            good.replace(b":testDebugUnitTest\n", b":testDebugUnitTest UP-TO-DATE\n"),
            good.replace(b":testDebugUnitTest\n", b":testDebugUnitTest NO-SOURCE\n"),
            good.replace(b":assembleRelease\n", b":assembleRelease SKIPPED\n"),
            good + b"> Task :app:tv:assembleRelease\n",
        ):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                validate_log(bad, tasks)

    def test_execution_conflict_and_provenance(self):
        data = preview()
        mapping = parse_preview(data)
        logs = {scope: task_log(tasks) for scope, tasks in PLAN.items()}
        changed = data.replace(HASH.encode(), OTHER.encode())
        report = compare_execution((mapping, mapping),
                                   {"root": changed, "standalone": changed}, logs,
                                   SHA, "linux", "123")
        self.assertEqual("CONFLICT", report["comparisonStatus"])
        for commit, platform, artifact in (("main", "linux", "123"),
                                           (SHA, "other", "123"), (SHA, "linux", "")):
            with self.subTest(commit=commit, platform=platform, artifact=artifact), self.assertRaises(ValueError):
                compare_execution((mapping, mapping),
                                  {"root": data, "standalone": data}, logs,
                                  commit, platform, artifact)


if __name__ == "__main__":
    unittest.main()
