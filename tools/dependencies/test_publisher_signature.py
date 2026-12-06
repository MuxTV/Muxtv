import tempfile
import unittest
from pathlib import Path

from publisher_signature import (VerificationRejected, gpg, key_records, parse_status,
                                 sha, verify_detached)

FPR = "A" * 40
PRIMARY = "B" * 40


def valid_status():
    return (f"[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG {FPR[-16:]} test\n"
            f"[GNUPG:] VALIDSIG {FPR} 2026-12-06 1796544000 0 4 0 1 8 00 {PRIMARY}\n"
            "[GNUPG:] TRUST_UNDEFINED 0 pgp\n")


class StatusTest(unittest.TestCase):
    def test_exact_fingerprint_pair(self):
        result = parse_status(valid_status(), 0, FPR, PRIMARY)
        self.assertEqual(FPR, result["signingFingerprint"])
        self.assertEqual(PRIMARY, result["primaryFingerprint"])
        self.assertEqual(8, result["digestAlgorithm"])

    def test_fail_closed_status(self):
        good = valid_status()
        for bad in (good + "[GNUPG:] REVKEYSIG X user\n",
                    good + "[GNUPG:] EXPKEYSIG X user\n",
                    good + "[GNUPG:] EXPSIG X user\n",
                    good + "[GNUPG:] BADSIG X user\n",
                    good + "[GNUPG:] ERRSIG X\n",
                    good + "[GNUPG:] NO_PUBKEY X\n",
                    good + "[GNUPG:] FUTURE_STATUS\n",
                    good + good,
                    good.replace(" 1 8 00 ", " 1 2 00 "),
                    good.replace(" 1 8 00 ", " 1 8 01 "),
                    good.replace(FPR + " 2026", "C" * 40 + " 2026"),
                    good.replace(PRIMARY, "C" * 40),
                    good.replace("GOODSIG", "KEY_CONSIDERED")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_status(bad, 0, FPR, PRIMARY)
        with self.assertRaises(ValueError):
            parse_status(good, 1, FPR, PRIMARY)
        with self.assertRaises(ValueError):
            parse_status(good, 0, FPR[-16:], PRIMARY)


class RealGpgTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="muxtv-sign-test-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.home = Path(cls.temp.name)
        cls.home.chmod(0o700)
        result = gpg(cls.home, "--pinentry-mode", "loopback", "--passphrase", "",
                     "--quick-generate-key", "MuxTV disposable test <test@example.invalid>",
                     "rsa2048", "sign", "1d")
        if result.returncode:
            raise RuntimeError(result.stderr)
        listing = gpg(cls.home, "--with-colons", "--with-fingerprint", "--list-keys")
        cls.fpr = key_records(listing.stdout)[0][-1]
        cls.payload = b"original synthetic artifact"
        data = cls.home / "payload"
        data.write_bytes(cls.payload)
        result = gpg(cls.home, "--pinentry-mode", "loopback", "--passphrase", "",
                     "--digest-algo", "SHA256", "--armor", "--output", cls.home / "sig.asc",
                     "--detach-sign", data)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.signature = (cls.home / "sig.asc").read_bytes()
        cls.cert = gpg(cls.home, "--armor", "--export", cls.fpr).stdout.encode()
        if not cls.cert:
            raise RuntimeError("Missing synthetic public certificate")

    def verify(self, payload=None, signature=None, certificate=None, signer=None):
        data = self.payload if payload is None else payload
        sig = self.signature if signature is None else signature
        cert = self.cert if certificate is None else certificate
        return verify_detached(data, sig, cert, sha(data), sha(sig),
                               signer or self.fpr, self.fpr)

    def test_real_valid(self):
        result = self.verify()
        self.assertEqual(self.fpr, result["signingFingerprint"])

    def test_real_tampered_payload_and_signature(self):
        # Recompute the input digest to exercise signature verification, not just the hash gate.
        with self.assertRaises(VerificationRejected) as rejected:
            self.verify(payload=self.payload + b"x")
        evidence = rejected.exception.evidence
        self.assertNotEqual(0, evidence["returnCode"])
        self.assertTrue(any(line.startswith("[GNUPG:] BADSIG") for line in evidence["statusLines"]))
        self.assertEqual(sha(self.payload + b"x"), evidence["payloadSha256"])
        with self.assertRaises(ValueError):
            self.verify(signature=self.signature[:len(self.signature)//2])
        with self.assertRaises(ValueError):
            verify_detached(self.payload + b"x", self.signature, self.cert,
                            sha(self.payload), sha(self.signature), self.fpr, self.fpr)

    def test_real_wrong_fingerprint_and_certificate(self):
        with self.assertRaises(ValueError):
            self.verify(signer="0" * 40)
        with self.assertRaises(ValueError):
            self.verify(certificate=b"not a key")

    def test_real_revocation(self):
        # GnuPG produces a protected revocation certificate for the disposable key.
        path = self.home / "openpgp-revocs.d" / (self.fpr + ".rev")
        raw = path.read_text()
        armor = raw[raw.index(":-----BEGIN PGP PUBLIC KEY BLOCK-----") + 1:]
        revocation = self.home / "revocation.asc"
        revocation.write_text(armor)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            home.chmod(0o700)
            public = home / "public.asc"
            public.write_bytes(self.cert)
            self.assertEqual(0, gpg(home, "--import", public).returncode)
            self.assertEqual(0, gpg(home, "--import", revocation).returncode)
            revoked = gpg(home, "--armor", "--export", self.fpr).stdout.encode()
            self.assertTrue(revoked)
            with self.assertRaises(ValueError):
                self.verify(certificate=revoked)


if __name__ == "__main__":
    unittest.main()
