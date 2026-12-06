import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from publisher_authorization import (certificate_records, merge_certificates,
                                     collect, fetch_certificate_at)
from publisher_signature import gpg, key_records


def make_key(home, uid):
    result = gpg(home, "--pinentry-mode", "loopback", "--passphrase", "",
                 "--quick-generate-key", uid, "rsa2048", "sign", "1d")
    if result.returncode:
        raise RuntimeError(result.stderr)
    fingerprint = key_records(gpg(home, "--with-colons", "--with-fingerprint",
                                  "--list-keys").stdout)[0][-1]
    cert = gpg(home, "--armor", "--export", fingerprint).stdout.encode()
    return fingerprint, cert


class AuthorizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.home = Path(cls.temp.name)
        cls.home.chmod(0o700)
        cls.fpr, cls.cert = make_key(cls.home, "MuxTV disposable refresh <test@example.invalid>")

    def test_merge_exact_pair(self):
        combined, details = merge_certificates(self.cert, self.cert, self.fpr, self.fpr)
        self.assertTrue(combined)
        self.assertEqual(self.fpr, details["selectedMergedKeyRecords"][0][-1])
        self.assertEqual(self.fpr, certificate_records(combined, self.fpr, self.fpr)[0][-1])

    def test_mismatch_and_secret_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            home.chmod(0o700)
            _, other = make_key(home, "MuxTV unrelated refresh <other@example.invalid>")
            with self.assertRaises(ValueError):
                merge_certificates(self.cert, other, self.fpr, self.fpr)
            with self.assertRaises(ValueError):
                merge_certificates(self.cert, self.cert + other, self.fpr, self.fpr)
        secret = gpg(self.home, "--pinentry-mode", "loopback", "--passphrase", "",
                     "--armor", "--export-secret-keys", self.fpr).stdout.encode()
        self.assertTrue(secret)
        with self.assertRaises(ValueError):
            certificate_records(secret, self.fpr, self.fpr)

    def test_revocation_from_second_source_not_masked(self):
        path = self.home / "openpgp-revocs.d" / (self.fpr + ".rev")
        raw = path.read_text()
        armor = raw[raw.index(":-----BEGIN PGP PUBLIC KEY BLOCK-----") + 1:]
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            home.chmod(0o700)
            public, revocation = home / "public.asc", home / "revocation.asc"
            public.write_bytes(self.cert)
            revocation.write_text(armor)
            self.assertEqual(0, gpg(home, "--import", public).returncode)
            self.assertEqual(0, gpg(home, "--import", revocation).returncode)
            revoked = gpg(home, "--armor", "--export", self.fpr).stdout.encode()
            self.assertTrue(revoked)
            for pair in ((self.cert, revoked), (revoked, self.cert)):
                with self.assertRaisesRegex(ValueError, "revoked"):
                    merge_certificates(*pair, self.fpr, self.fpr)

    def test_unavailable_source_never_grants_trust(self):
        with tempfile.TemporaryDirectory() as directory, patch(
                "publisher_authorization.fetch_certificate_at", side_effect=OSError("offline")):
            report = collect("a" * 40, Path(directory) / "output")
            self.assertEqual("UNRESOLVED", report["revocationFreshness"])
            self.assertFalse(report["enforcement"])
            self.assertEqual(4, len(report["entries"]))
            self.assertTrue(all(e["publisherAuthentication"] == "UNRESOLVED"
                                for e in report["entries"]))
            self.assertTrue(all(e["signatureVerification"] == "NOT_PERFORMED"
                                for e in report["entries"]))

    def test_arbitrary_url_rejected(self):
        with self.assertRaises(ValueError):
            fetch_certificate_at("https://example.invalid/key")


if __name__ == "__main__":
    unittest.main()
