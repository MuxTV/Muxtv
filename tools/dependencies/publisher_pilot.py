"""Bounded review-only repository-byte and detached-signature evidence.

The four identities/hashes are observations, not trusted verification policy.
No downloaded data is executed; no key is imported or trusted.
"""
import argparse
import datetime
import email.utils
import math
import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

LEDGER_SHA = "575e06f991c2925294b6bdcae21c5c22b727990e70b05e7755c13b37bbd20482"
EVIDENCE_SOURCE = "1ea89f7f2e7078df22097710f12addb7baba07b7"
GOOGLE = "https://dl.google.com/dl/android/maven2/"
CENTRAL = "https://repo.maven.apache.org/maven2/"
# Explicitly bounded pilot; do not infer a repository or trust from a group prefix.
PILOT = (
    (("com.android.tools.build", "aapt2", "9.5.1-16666295",
      "aapt2-9.5.1-16666295-linux.jar"), GOOGLE,
     "fa1014cb1431622d292ef55ba870e75882ea19987bec541698b912f446a2d08f"),
    (("com.android.tools.build", "aapt2", "9.5.1-16666295",
      "aapt2-9.5.1-16666295-windows.jar"), GOOGLE,
     "0cca28660dd8f8ac75c28023c14e929392e6d094ddac1564945d6ceca8fc6df8"),
    (("com.google.devtools.ksp", "symbol-processing-aa-embeddable", "2.3.14",
      "symbol-processing-aa-embeddable-2.3.14.jar"), CENTRAL,
     "cf70c1202981f60ea3ce395b22eb86e04df48582fe9facc6fb2b0446855c4015"),
    (("org.jetbrains.kotlinx", "kotlinx-coroutines-core-jvm", "1.10.2",
      "kotlinx-coroutines-core-jvm-1.10.2.jar"), CENTRAL,
     "5ca175b38df331fd64155b35cd8cae1251fa9ee369709b36d42e0a288ccce3fd"),
)
MAX_JAR = 256 * 1024 * 1024
MAX_SIGNATURE = 128 * 1024
TIMEOUT = 20
DEADLINE = 120
MAX_RETRY_AFTER = 60


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def artifact_url(identity, repository):
    return repository + "/".join((identity[0].replace(".", "/"), *identity[1:]))


def allowed_urls():
    return {artifact_url(i, r) + suffix
            for i, r, _ in PILOT for suffix in ("", ".asc")}


def check_ledger(raw):
    if hashlib.sha256(raw).hexdigest() != LEDGER_SHA:
        raise ValueError("Accepted ledger digest mismatch")
    ledger = json.loads(raw)
    if (ledger["sourceCommit"] != EVIDENCE_SOURCE or ledger["enforcement"] is not False
            or ledger["reviewStatus"] != "UNREVIEWED"):
        raise ValueError("Unexpected ledger status or source")
    entries = {tuple(e["identity"]): e for e in ledger["entries"]}
    if len(entries) != len(ledger["entries"]):
        raise ValueError("Duplicate ledger identity")
    for identity, _, checksum in PILOT:
        e = entries[identity]
        if (e["observedSha256"] != checksum or e["reviewStatus"] != "UNREVIEWED"
                or not e["observations"]
                or any(o["stage"] != "execution" for o in e["observations"])):
            raise ValueError("Pilot observation mismatch")


def fetch(url, limit, keep=False, opener=None):
    if url not in allowed_urls():
        raise ValueError("URL outside fixed pilot")
    opener = opener or urllib.request.build_opener(NoRedirect())
    try:
        req = urllib.request.Request(url, headers={"Accept-Encoding": "identity",
                                                   "User-Agent": "MuxTV-provenance-review/1"})
        start = time.monotonic()
        with opener.open(req, timeout=TIMEOUT) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError("Unexpected response status or URL")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Unexpected content encoding")
            declared = response.headers.get("Content-Length")
            if declared is not None and (not declared.isdecimal()
                                         or not 0 < int(declared) <= limit):
                raise ValueError("Invalid content length")
            digest, size, saved = hashlib.sha256(), 0, bytearray()
            while True:
                if time.monotonic() - start > DEADLINE:
                    raise TimeoutError("Download deadline exceeded")
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError("Response exceeds size limit")
                digest.update(chunk)
                if keep:
                    saved.extend(chunk)
            if not size or (declared is not None and int(declared) != size):
                raise ValueError("Empty or incomplete response")
            return {"status": "FETCHED", "bytes": size, "sha256": digest.hexdigest()}, bytes(saved)
    except urllib.error.HTTPError as error:
        code = error.code
        retry = error.headers.get("Retry-After") if error.headers is not None else None
        error.close()
        result = {"status": "NOT_FOUND" if code == 404 else "UNAVAILABLE", "httpStatus": code}
        if code == 429 and retry is not None:
            result["retryAfter"] = retry[:128]
        return result, b""
    except (OSError, http.client.HTTPException, ValueError) as error:
        return {"status": "UNAVAILABLE", "errorType": type(error).__name__}, b""


def retry_delay(value, now=None):
    """Honor a server-requested delay only within this bounded experiment."""
    if not value:
        return None
    if value.isascii() and value.isdecimal() and len(value) <= 6:
        seconds = int(value)
    else:
        try:
            target = email.utils.parsedate_to_datetime(value)
            if target.tzinfo is None:
                return None
            now = now or datetime.datetime.now(datetime.timezone.utc)
            seconds = math.ceil((target - now).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None
    return seconds if 1 <= seconds <= MAX_RETRY_AFTER else None


class RepositorySession:
    """At most one server-authorized retry per repository; stop on persistent 429."""

    def __init__(self, downloader, sleep=time.sleep):
        self.downloader = downloader
        self.sleep = sleep
        self.retried = set()
        self.blocked = set()

    def get(self, repository, url, limit, keep=False):
        if repository in self.blocked:
            return {"status": "UNAVAILABLE", "reason": "REPOSITORY_RATE_LIMITED",
                    "attempts": []}, b""
        result, data = self.downloader(url, limit, keep=keep)
        attempts = [dict(result)]
        if result.get("httpStatus") == 429:
            delay = retry_delay(result.get("retryAfter"))
            if delay is not None and repository not in self.retried:
                self.retried.add(repository)
                self.sleep(delay)
                result, data = self.downloader(url, limit, keep=keep)
                attempts.append(dict(result))
            if result.get("httpStatus") == 429:
                self.blocked.add(repository)
        return {**result, "attempts": attempts}, data


def collect(source, output, downloader=fetch, sleep=time.sleep):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Expected full collector commit SHA")
    output.mkdir(parents=True, exist_ok=False)
    entries = []
    session = RepositorySession(downloader, sleep)
    for index, (identity, repository, observed) in enumerate(PILOT):
        url = artifact_url(identity, repository)
        jar, _ = session.get(repository, url, MAX_JAR)
        signature, data = session.get(repository, url + ".asc", MAX_SIGNATURE, keep=True)
        if signature["status"] == "FETCHED":
            # Preserve the untrusted detached file, never interpret it as a valid signature.
            if (not data or len(data) > MAX_SIGNATURE or len(data) != signature["bytes"]
                    or hashlib.sha256(data).hexdigest() != signature["sha256"]):
                raise ValueError("Inconsistent signature evidence")
            name = f"detached-{index}.asc"
            (output / name).write_bytes(data)
            signature["file"] = name
        comparison = ("MATCH" if jar["sha256"] == observed else "CONFLICT"
                      ) if jar["status"] == "FETCHED" else "UNAVAILABLE"
        entries.append({
            "identity": list(identity), "observedSha256": observed,
            "repositoryUrl": url, "repositoryBytes": jar, "byteComparison": comparison,
            "detachedSignatureUrl": url + ".asc", "detachedSignature": signature,
            "signatureVerification": "NOT_PERFORMED",
            "publisherAuthentication": "UNRESOLVED", "reviewStatus": "UNREVIEWED",
        })
    report = {"schemaVersion": 1, "collectorCommit": source,
              "observationSource": EVIDENCE_SOURCE, "observationLedgerSha256": LEDGER_SHA,
              "reviewStatus": "UNREVIEWED", "enforcement": False, "entries": entries,
              "limitations": ["Repository byte match is not independent publisher proof.",
                              "Detached signature availability does not prove validity or signer identity.",
                              "No trusted key, Gradle policy or artifact execution."]}
    (output / "publisher-pilot.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                               encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--accepted-ledger", type=Path)
    args = parser.parse_args()
    if args.accepted_ledger:
        check_ledger(args.accepted_ledger.read_bytes())
    report = collect(args.source_commit, args.output)
    for entry in report["entries"]:
        print(entry["identity"][-1], entry["byteComparison"], entry["detachedSignature"]["status"],
              entry["publisherAuthentication"])
    # Fail closed on byte conflict/unavailability or unavailable signature probe.
    # A recorded 404 is not a trusted signature and is explicitly unresolved.
    if any(e["byteComparison"] != "MATCH" or e["detachedSignature"]["status"] == "UNAVAILABLE"
           for e in report["entries"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
