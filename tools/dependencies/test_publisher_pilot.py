import datetime
import hashlib
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path

from publisher_pilot import (PILOT, NoRedirect, RepositorySession, artifact_url,
                             collect, fetch, check_ledger, retry_delay)


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, url, headers=None):
        super().__init__(data)
        self.url = url
        self.headers = headers or {}

    def geturl(self):
        return self.url


class Opener:
    def __init__(self, response):
        self.response = response

    def open(self, request, timeout):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class PublisherPilotTest(unittest.TestCase):
    def setUp(self):
        self.url = artifact_url(*PILOT[0][:2])

    def test_exact_bytes_and_no_redirect(self):
        data = b"abc"
        result, saved = fetch(self.url, 3, True, Opener(Response(data, self.url, {"Content-Length": "3"})))
        self.assertEqual(hashlib.sha256(data).hexdigest(), result["sha256"])
        self.assertEqual(data, saved)
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere.test/"))
        with self.assertRaises(ValueError):
            fetch("https://elsewhere.test/file", 10)

    def test_reject_invalid_responses(self):
        for response in (Response(b"abc", self.url, {"Content-Length": "4"}),
                         Response(b"abc", self.url, {"Content-Encoding": "gzip"}),
                         Response(b"abcd", self.url), Response(b"", self.url),
                         Response(b"abc", self.url + ".redirect")):
            with self.subTest(response=response):
                self.assertEqual("UNAVAILABLE", fetch(self.url, 3, opener=Opener(response))[0]["status"])

    def test_missing_signature_and_network_failure(self):
        for code, expected in ((404, "NOT_FOUND"), (302, "UNAVAILABLE"), (503, "UNAVAILABLE")):
            err = urllib.error.HTTPError(self.url, code, "", {}, None)
            self.assertEqual(expected, fetch(self.url, 3, opener=Opener(err))[0]["status"])
        self.assertEqual("UNAVAILABLE", fetch(self.url, 3, opener=Opener(TimeoutError()))[0]["status"])

    def test_never_trust_even_on_match(self):
        digests = {artifact_url(i, r): h for i, r, h in PILOT}
        sig = b"not a verified signature"
        def downloader(url, limit, keep=False):
            if keep:
                return {"status": "FETCHED", "sha256": hashlib.sha256(sig).hexdigest(),
                        "bytes": len(sig)}, sig
            return {"status": "FETCHED", "sha256": digests[url], "bytes": 1}, b""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "output"
            report = collect("a" * 40, path, downloader)
            self.assertFalse(report["enforcement"])
            self.assertEqual(4, len(report["entries"]))
            for entry in report["entries"]:
                self.assertEqual("MATCH", entry["byteComparison"])
                self.assertEqual("UNRESOLVED", entry["publisherAuthentication"])
                self.assertEqual("NOT_PERFORMED", entry["signatureVerification"])
                self.assertEqual(sig, (path / entry["detachedSignature"]["file"]).read_bytes())
            with self.assertRaises(FileExistsError):
                collect("a" * 40, path, downloader)

    def test_conflict_retained_and_unavailable_distinct(self):
        def downloader(url, limit, keep=False):
            if keep:
                return {"status": "NOT_FOUND", "httpStatus": 404}, b""
            if url == self.url:
                return {"status": "FETCHED", "sha256": "0" * 64, "bytes": 1}, b""
            return {"status": "UNAVAILABLE"}, b""
        with tempfile.TemporaryDirectory() as temp:
            report = collect("a" * 40, Path(temp) / "output", downloader)
            self.assertEqual(["CONFLICT", "UNAVAILABLE", "UNAVAILABLE", "UNAVAILABLE"],
                             [e["byteComparison"] for e in report["entries"]])
            self.assertTrue(all(e["reviewStatus"] == "UNREVIEWED" for e in report["entries"]))

    def test_rate_limit_stops_repository_without_retry_after(self):
        calls = []
        def downloader(url, limit, keep=False):
            calls.append(url)
            return {"status": "UNAVAILABLE", "httpStatus": 429}, b""
        session = RepositorySession(downloader, lambda _: self.fail("unexpected retry"))
        first, _ = session.get("repo", self.url, 10)
        second, _ = session.get("repo", self.url + ".asc", 10)
        self.assertEqual(429, first["httpStatus"])
        self.assertEqual("REPOSITORY_RATE_LIMITED", second["reason"])
        self.assertEqual([self.url], calls)
        self.assertEqual([], second["attempts"])

    def test_retry_after_is_bounded_and_only_once_per_repository(self):
        calls, sleeps = [], []
        responses = [{"status": "UNAVAILABLE", "httpStatus": 429, "retryAfter": "5"},
                     {"status": "FETCHED", "bytes": 1, "sha256": "a" * 64},
                     {"status": "UNAVAILABLE", "httpStatus": 429, "retryAfter": "5"}]
        def downloader(url, limit, keep=False):
            calls.append(url)
            return responses.pop(0), b""
        session = RepositorySession(downloader, sleeps.append)
        recovered, _ = session.get("repo", self.url, 10)
        self.assertEqual("FETCHED", recovered["status"])
        self.assertEqual(2, len(recovered["attempts"]))
        session.get("repo", self.url + ".asc", 10)
        skipped, _ = session.get("repo", self.url, 10)
        self.assertEqual("REPOSITORY_RATE_LIMITED", skipped["reason"])
        self.assertEqual([5], sleeps)
        self.assertEqual(3, len(calls))
        now = datetime.datetime(2026, 12, 6, 8, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(10, retry_delay("Sun, 06 Dec 2026 08:00:10 GMT", now))
        for value in (None, "", "0", "61", "999999999", "garbage"):
            self.assertIsNone(retry_delay(value))

    def test_capture_retry_after_header(self):
        err = urllib.error.HTTPError(self.url, 429, "", {"Retry-After": "12"}, None)
        result, _ = fetch(self.url, 3, opener=Opener(err))
        self.assertEqual("12", result["retryAfter"])

    def test_bad_ledger_and_signature_rejected(self):
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            check_ledger(b"{}")
        def downloader(url, limit, keep=False):
            return {"status": "FETCHED", "sha256": "0" * 64, "bytes": 1}, b"x"
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "signature evidence"):
                collect("a" * 40, Path(temp) / "output", downloader)


if __name__ == "__main__":
    unittest.main()
