import unittest

from verification_bootstrap import compare_previews, parse_preview

SHA = "a" * 40
HASH = "a" * 64
OTHER = "b" * 64


def artifact(name="n-1.jar", checksum=HASH):
    return f'<artifact name="{name}"><sha256 value="{checksum}"/></artifact>'


def preview(artifacts=None, policy=None):
    if artifacts is None:
        artifacts = artifact()
    if policy is None:
        policy = "<verify-metadata>true</verify-metadata><verify-signatures>false</verify-signatures>"
    return (
        '<verification-metadata xmlns="https://schema.gradle.org/dependency-verification">'
        f"<configuration>{policy}</configuration>"
        f'<components><component group="g" name="n" version="1">{artifacts}</component></components>'
        "</verification-metadata>"
    ).encode()


class VerificationBootstrapTest(unittest.TestCase):
    def test_compare_and_review_scope(self):
        report = compare_previews(preview(), preview(artifact() + artifact("n-1.pom", OTHER)), SHA)
        self.assertEqual("UNREVIEWED", report["reviewStatus"])
        self.assertFalse(report["enforcement"])
        self.assertEqual(SHA, report["sourceCommit"])
        self.assertEqual(1, report["overlap"])
        self.assertEqual([["g", "n", "1", "n-1.pom"]], report["standaloneOnly"])
        self.assertEqual([], report["rootOnly"])

    def test_reject_unsafe_or_ambiguous_metadata(self):
        item = artifact()
        policy = "<verify-metadata>true</verify-metadata><verify-signatures>false</verify-signatures>"
        mutations = {
            "invalid XML": b"<broken",
            "empty": b"",
            "entity": b"<!DOCTYPE x [<!ENTITY x 'test'>]>" + preview(),
            "namespace": preview().replace(b"schema.gradle.org", b"example.org"),
            "disabled metadata": preview(policy=policy.replace("true", "false")),
            "trust bypass": preview(policy=policy + "<trusted-artifacts/>"),
            "duplicate policy": preview(policy=policy + "<verify-metadata>true</verify-metadata>"),
            "no artifact": preview(artifacts=""),
            "duplicate artifact": preview(artifacts=item + item),
            "invalid checksum": preview(artifacts=artifact(checksum="bad")),
            "alternative hash": preview(artifacts=item.replace(
                "/></artifact>", f'/><sha256 value="{OTHER}"/></artifact>')),
            "alternate trust": preview(artifacts=item.replace(
                "/></artifact>", "><also-trust value='x'/></sha256></artifact>")),
        }
        for name, data in mutations.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_preview(data)

    def test_conflicting_overlap(self):
        with self.assertRaisesRegex(ValueError, "Conflicting observed hashes"):
            compare_previews(preview(), preview(artifact(checksum=OTHER)), SHA)

    def test_invalid_source(self):
        with self.assertRaises(ValueError):
            compare_previews(preview(), preview(), "main")


if __name__ == "__main__":
    unittest.main()
