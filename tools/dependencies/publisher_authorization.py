"""Review-only certificate refresh and authorization evidence for two AAPT2 JARs.

A public keyserver is a source of certificate updates, not a trust anchor.
Never infer publisher authorization or absence of revocation from this probe.
"""
import argparse
import datetime
import json
import re
import tempfile
import time
import urllib.request
from pathlib import Path

from publisher_pilot import (PILOT, LEDGER_SHA, EVIDENCE_SOURCE, MAX_JAR,
                             MAX_SIGNATURE, NoRedirect, RepositorySession,
                             artifact_url, fetch)
from publisher_signature import (KEY_URL, PRIMARY, SIGNER, SIGNATURES, MAX_KEY,
                                 VerificationRejected, gpg, key_records,
                                 require_fpr, sha, verify_detached)

KEYSERVER = "https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x" + PRIMARY
ACCEPTED_SIGNATURE_SOURCE = "a786a8770a815c47c26e246114ac43f4c3b8c373"
ACCEPTED_SIGNATURE_ARCHIVE_SHA = "60c414abdc9f6b22bb6244be31748ad6410457b185f6aa7196786b6126a87177"
SOURCES = {
    "primaryIdentity": "https://www.google.com/linuxrepositories/",
    "signingIdentityJetpack": "https://developer.android.com/jetpack/getting-started",
    "artifactDistribution": "https://developer.android.com/tools/aapt2",
}


def fetch_certificate_at(url):
    if url not in (KEY_URL, KEYSERVER):
        raise ValueError("Certificate URL outside fixed probe")
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity",
                                                  "User-Agent": "MuxTV-provenance-review/1"})
    opener = urllib.request.build_opener(NoRedirect())
    start = time.monotonic()
    with opener.open(request, timeout=20) as response:
        if (response.status != 200 or response.geturl() != url
                or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
            raise ValueError("Unexpected certificate response")
        length = response.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or not 0 < int(length) <= MAX_KEY):
            raise ValueError("Invalid certificate content length")
        data = bytearray()
        while True:
            if time.monotonic() - start > 120:
                raise TimeoutError("Certificate download deadline exceeded")
            chunk = response.read(65536)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > MAX_KEY:
                raise ValueError("Certificate exceeds size limit")
        if not data or (length is not None and int(length) != len(data)):
            raise ValueError("Empty or incomplete certificate")
        return bytes(data)


def listing(home):
    result = gpg(home, "--with-colons", "--with-fingerprint",
                 "--with-subkey-fingerprint", "--list-keys")
    if result.returncode:
        raise ValueError("Public key listing failed")
    secret = gpg(home, "--with-colons", "--list-secret-keys")
    if secret.returncode or any(line.startswith(("sec:", "ssb:"))
                                for line in secret.stdout.splitlines()):
        raise ValueError("Secret keys not permitted")
    return key_records(result.stdout)


def require_pair(records, signer, primary):
    require_fpr(signer)
    require_fpr(primary)
    primaries = [r for r in records if r[0] == "pub"]
    selected = [r for r in records if r[-1] == signer]
    if len(primaries) != 1 or primaries[0][-1] != primary or len(selected) != 1:
        raise ValueError("Certificate does not contain exact primary and signing pair")
    return [primaries[0], selected[0]]


def certificate_records(raw, signer, primary):
    if not 0 < len(raw) <= MAX_KEY:
        raise ValueError("Invalid certificate size")
    with tempfile.TemporaryDirectory(prefix="muxtv-cert-") as directory:
        home = Path(directory)
        home.chmod(0o700)
        key = home / "input.asc"
        key.write_bytes(raw)
        if gpg(home, "--import", key).returncode:
            raise ValueError("Certificate import failed")
        records = listing(home)
        require_pair(records, signer, primary)
        return records


def merge_certificates(publisher, keyserver, signer, primary):
    # Independently inspect both inputs first: no wrong primary, ambiguous
    # certificate or secret key may enter the combined verification keyring.
    first = certificate_records(publisher, signer, primary)
    second = certificate_records(keyserver, signer, primary)
    with tempfile.TemporaryDirectory(prefix="muxtv-refresh-") as directory:
        home = Path(directory)
        home.chmod(0o700)
        for name, raw in (("publisher.asc", publisher), ("keyserver.asc", keyserver)):
            path = home / name
            path.write_bytes(raw)
            if gpg(home, "--import", path).returncode:
                raise ValueError("Certificate update import failed")
        merged = listing(home)
        selected = require_pair(merged, signer, primary)
        # Reject explicit adverse state in ANY input; do not let an older
        # certificate mask a revocation or expiry reported by another source.
        now = int(time.time())
        for records in (first, second, merged):
            for r in require_pair(records, signer, primary):
                if (r[1] in ("r", "e", "d", "i") or "D" in r[4]
                        or (int(r[5]) and int(r[5]) <= now)):
                    raise ValueError("Selected key revoked, expired, disabled or invalid")
        exported = gpg(home, "--armor", "--export", primary)
        raw = exported.stdout.encode("utf-8")
        if exported.returncode or not 0 < len(raw) <= MAX_KEY:
            raise ValueError("Combined public certificate export failed")
        return raw, {"publisherKeyRecords": [list(r) for r in first],
                     "keyserverKeyRecords": [list(r) for r in second],
                     "mergedKeyRecords": [list(r) for r in merged],
                     "selectedMergedKeyRecords": [list(r) for r in selected]}


def collect(source, output):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Expected full collector commit SHA")
    output.mkdir(parents=True, exist_ok=False)
    report = {"schemaVersion": 1, "collectorCommit": source,
              "observationSource": EVIDENCE_SOURCE, "observationLedgerSha256": LEDGER_SHA,
              "priorSignatureSource": ACCEPTED_SIGNATURE_SOURCE,
              "priorSignatureArchiveSha256": ACCEPTED_SIGNATURE_ARCHIVE_SHA,
              "retrievedAtUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "sources": SOURCES, "reviewStatus": "UNREVIEWED", "enforcement": False,
              "publisherScope": "REQUIRES_EXPLICIT_REVIEW",
              "revocationFreshness": "UNRESOLVED",
              "certificateInputs": {}, "entries": [],
              "limitations": ["Publisher documentation identifies Google keys but Jetpack scope is not AAPT2-specific.",
                              "Keyserver is not a trust anchor; no revocation observed is not proof of no revocation.",
                              "No automatic publisher authorization or Gradle policy." ]}
    inputs = {}
    for name, url in (("publisher", KEY_URL), ("keyserver", KEYSERVER)):
        evidence = {"url": url}
        report["certificateInputs"][name] = evidence
        try:
            raw = fetch_certificate_at(url)
            (output / (name + ".asc")).write_bytes(raw)
            inputs[name] = raw
            evidence.update(status="FETCHED", bytes=len(raw), sha256=sha(raw))
        except (OSError, ValueError) as error:
            evidence.update(status="UNAVAILABLE", errorType=type(error).__name__)
    merged = None
    if len(inputs) == 2:
        try:
            merged, details = merge_certificates(inputs["publisher"], inputs["keyserver"],
                                                SIGNER, PRIMARY)
            (output / "merged.asc").write_bytes(merged)
            report["certificateMerge"] = {**details, "status": "MATCHED_PAIR",
                                           "sha256": sha(merged)}
        except (ValueError, OSError) as error:
            report["certificateMerge"] = {"status": "REJECTED", "reason": str(error)}
    session = RepositorySession(fetch)
    for index, (identity, repository, observed) in enumerate(PILOT):
        entry = {"identity": list(identity), "observedSha256": observed,
                 "signatureVerification": "NOT_PERFORMED",
                 "publisherAuthentication": "UNRESOLVED", "reviewStatus": "UNREVIEWED"}
        report["entries"].append(entry)
        if index >= len(SIGNATURES):
            entry["reason"] = "NO_INDEPENDENT_FULL_FINGERPRINT_PAIR"
            continue
        if merged is None:
            entry["reason"] = "CERTIFICATE_REFRESH_UNAVAILABLE_OR_REJECTED"
            continue
        url = artifact_url(identity, repository)
        jar, payload = session.get(repository, url, MAX_JAR, keep=True)
        signature, detached = session.get(repository, url + ".asc", MAX_SIGNATURE, keep=True)
        entry.update(repositoryBytes=jar, detachedSignature=signature)
        if jar["status"] != "FETCHED" or signature["status"] != "FETCHED":
            entry["reason"] = "INPUT_UNAVAILABLE"
            continue
        (output / f"detached-{index}.asc").write_bytes(detached)
        try:
            entry["verification"] = verify_detached(payload, detached, merged, observed,
                                                     SIGNATURES[index], SIGNER, PRIMARY)
            entry["signatureVerification"] = "VALID_REFRESHED_CANDIDATE_KEY"
        except (ValueError, OSError) as error:
            entry["signatureVerification"] = "REJECTED"
            entry["reason"] = str(error)
            if isinstance(error, VerificationRejected):
                entry["rejectedEvidence"] = error.evidence
    if all(e["signatureVerification"] == "VALID_REFRESHED_CANDIDATE_KEY"
           for e in report["entries"][:len(SIGNATURES)]):
        report["revocationFreshness"] = "TWO_SOURCE_CHECK_NO_ADVERSE_STATE_OBSERVED"
    (output / "authorization-review.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = collect(args.source_commit, args.output)
    print("Certificate refresh:", report["revocationFreshness"])
    for entry in report["entries"]:
        print(entry["identity"][-1], entry["signatureVerification"], entry["publisherAuthentication"])
    if report["revocationFreshness"] != "TWO_SOURCE_CHECK_NO_ADVERSE_STATE_OBSERVED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
