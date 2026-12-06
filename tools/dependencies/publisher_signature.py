"""Isolated detached-signature diagnostic; never grants publisher trust.

Only the two fixed AAPT2 observations have full candidate signer and primary
fingerprints. These are review hypotheses, not a Gradle trust policy.
"""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from publisher_pilot import (PILOT, LEDGER_SHA, EVIDENCE_SOURCE, MAX_JAR,
                             MAX_SIGNATURE, NoRedirect, RepositorySession,
                             artifact_url, fetch)

KEY_URL = "https://dl.google.com/linux/linux_signing_key.pub"
PRIMARY = "EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796"
SIGNER = "0E225917414670F4442C250DFD533C07C264648F"
SIGNATURES = (
    "45586d2026b956e5877899c51501d64249977b0cf5cdcef7bfb5e9ab345f5fbe",
    "c4e04eaaebcee00a13fe1db261f29ab6bb735f4607b6fc9536f84258faa40770",
)
MAX_KEY = 1024 * 1024
FPR = re.compile(r"[0-9A-F]{40}")
HEX = re.compile(r"[0-9a-f]{64}")
# An unknown verification status is intentionally not accepted.
ALLOWED = {"NEWSIG", "KEY_CONSIDERED", "SIG_ID", "GOODSIG", "VALIDSIG",
           "TRUST_UNDEFINED", "TRUST_UNKNOWN", "TRUST_MARGINAL",
           "TRUST_FULLY", "TRUST_ULTIMATE", "VERIFICATION_COMPLIANCE_MODE"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require_fpr(value):
    if not FPR.fullmatch(value):
        raise ValueError("Full uppercase v4 fingerprint required")


def parse_status(status, returncode, signer, primary, expired_other=()):
    require_fpr(signer)
    require_fpr(primary)
    if returncode != 0:
        raise ValueError("GnuPG verification failed")
    records = {}
    for line in status.splitlines():
        if not line.startswith("[GNUPG:] "):
            raise ValueError("Unexpected machine output")
        fields = line[9:].split()
        if not fields:
            raise ValueError("Empty GnuPG status")
        if fields[0] == "KEYEXPIRED":
            # DETAILS: GnuPG emits KEYEXPIRED for unused expired subkeys.
            # Only exact expiration epochs independently seen on unrelated
            # expired subkeys in this certificate may be tolerated.
            if (len(fields) != 2 or not fields[1].isascii() or not fields[1].isdecimal()
                    or fields[1] not in expired_other):
                raise ValueError("Unattributed KEYEXPIRED status")
        elif fields[0] not in ALLOWED:
            raise ValueError("Rejected or unknown GnuPG status")
        if fields[0] == "KEY_CONSIDERED" and fields[1:] != [primary, "0"]:
            raise ValueError("Unexpected key consideration")
        records.setdefault(fields[0], []).append(fields[1:])
    for tag in ("NEWSIG", "GOODSIG", "VALIDSIG"):
        if len(records.get(tag, [])) != 1:
            raise ValueError("Expected exactly one detached signature")
    valid = records["VALIDSIG"][0]
    good = records["GOODSIG"][0]
    # VALIDSIG: signing fingerprint, date, epoch, expiry, version, reserved,
    # public-key algorithm, digest algorithm, signature class, primary FPR.
    if len(valid) != 10 or valid[0] != signer or valid[9] != primary:
        raise ValueError("Signing or primary fingerprint mismatch")
    if not good or good[0] not in (signer, signer[-16:]):
        raise ValueError("GOODSIG and VALIDSIG disagree")
    if (valid[4:7] != ["4", "0", "1"] or valid[7] not in ("8", "9", "10")
            or valid[8] != "00" or not valid[2].isdecimal() or int(valid[2]) <= 0):
        raise ValueError("Rejected signature algorithms, version or class")
    return {"signingFingerprint": signer, "primaryFingerprint": primary,
            "signatureEpoch": int(valid[2]), "publicKeyAlgorithm": int(valid[6]),
            "digestAlgorithm": int(valid[7]), "signatureClass": valid[8],
            "unusedExpiredSubkeyWarnings": [row[0] for row in records.get("KEYEXPIRED", [])]}


def gpg(home, *args):
    return subprocess.run(
        ["gpg", "--no-options", "--homedir", str(home), "--batch", "--no-tty",
         "--no-auto-key-retrieve", "--no-auto-key-import", "--no-auto-key-locate",
         *map(str, args)], capture_output=True, timeout=60, check=False,
        text=True, encoding="utf-8", errors="replace")


def key_records(listing):
    """Return one primary and its subkeys from machine-readable key listing."""
    records, pending = [], None
    for line in listing.splitlines():
        fields = line.split(":")
        if fields[0] in ("pub", "sub"):
            if pending is not None or len(fields) < 12:
                raise ValueError("Malformed key listing")
            expiry = fields[6] or "0"
            if not expiry.isascii() or not expiry.isdecimal():
                raise ValueError("Malformed key expiration epoch")
            pending = (fields[0], fields[1], fields[2], fields[3], fields[11], expiry)
        elif fields[0] == "fpr" and pending is not None:
            if len(fields) < 10:
                raise ValueError("Missing fingerprint")
            require_fpr(fields[9])
            records.append((*pending, fields[9]))
            pending = None
    if pending is not None or not records or records[0][0] != "pub":
        raise ValueError("Missing primary key")
    return records


class VerificationRejected(ValueError):
    """Preserve diagnostic status output even when fail-closed parsing rejects it."""

    def __init__(self, message, evidence):
        super().__init__(message)
        self.evidence = evidence


def verify_detached(payload, signature, certificate, observed, sig_digest, signer, primary):
    require_fpr(signer)
    require_fpr(primary)
    if (not HEX.fullmatch(observed) or not HEX.fullmatch(sig_digest)
            or not 0 < len(payload) <= MAX_JAR or sha(payload) != observed
            or not 0 < len(signature) <= MAX_SIGNATURE or sha(signature) != sig_digest
            or not 0 < len(certificate) <= MAX_KEY):
        raise ValueError("Invalid input size or observed digest mismatch")
    with tempfile.TemporaryDirectory(prefix="muxtv-gpg-") as directory:
        home = Path(directory)
        home.chmod(0o700)
        key, data, sig = (home / name for name in ("public.asc", "artifact.bin", "signature.asc"))
        key.write_bytes(certificate)
        data.write_bytes(payload)
        sig.write_bytes(signature)
        imported = gpg(home, "--import", key)
        if imported.returncode:
            raise ValueError("Certificate import failed")
        listing = gpg(home, "--with-colons", "--with-fingerprint",
                      "--with-subkey-fingerprint", "--list-keys")
        if listing.returncode:
            raise ValueError("Key listing failed")
        records = key_records(listing.stdout)
        primaries = [r for r in records if r[0] == "pub"]
        signers = [r for r in records if r[-1] == signer]
        if len(primaries) != 1 or primaries[0][-1] != primary or len(signers) != 1:
            raise ValueError("Unexpected certificate primary or signer")
        now = int(time.time())
        selected = (primaries[0], signers[0])
        for record in selected:
            if (record[1] in ("r", "e", "d", "i") or not record[2].isdecimal()
                    or int(record[2]) < 2048 or record[3] != "1"
                    or "D" in record[4] or (int(record[5]) and int(record[5]) <= now)):
                raise ValueError("Revoked, expired, disabled or unsupported key")
        expired_other = {r[5] for r in records if r[0] == "sub" and r[-1] not in (signer, primary)
                         and r[1] == "e" and 0 < int(r[5]) <= now}
        # Never attribute an epoch shared with a selected key to an unused key.
        expired_other.difference_update(r[5] for r in selected)
        if "s" not in signers[0][4]:
            raise ValueError("Expected signing-capable key")
        secret = gpg(home, "--with-colons", "--list-secret-keys")
        if secret.returncode or any(line.startswith(("sec:", "ssb:"))
                                    for line in secret.stdout.splitlines()):
            raise ValueError("Secret keys not permitted")
        verified = gpg(home, "--status-fd", "1", "--verify", sig, data)
        evidence = {"payloadSha256": observed, "signatureSha256": sig_digest,
                    "certificateSha256": sha(certificate),
                    "returnCode": verified.returncode,
                    "statusLines": verified.stdout.splitlines(),
                    "selectedKeyRecords": [list(r) for r in selected],
                    "unusedExpiredSubkeyRecords": [list(r) for r in records
                        if r[0] == "sub" and r[-1] not in (signer, primary)
                        and r[1] == "e" and r[5] in expired_other]}
        try:
            result = parse_status(verified.stdout, verified.returncode, signer, primary, expired_other)
        except ValueError as error:
            raise VerificationRejected(str(error), evidence) from error
        return {**result, **evidence}


def fetch_certificate():
    opener = urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(KEY_URL, headers={"Accept-Encoding": "identity",
                                                        "User-Agent": "MuxTV-provenance-review/1"})
    with opener.open(request, timeout=20) as response:
        if (response.status != 200 or response.geturl() != KEY_URL
                or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
            raise ValueError("Unexpected certificate response")
        raw = response.read(MAX_KEY + 1)
        if not 0 < len(raw) <= MAX_KEY:
            raise ValueError("Invalid certificate size")
        length = response.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or int(length) != len(raw)):
            raise ValueError("Incomplete certificate")
        return raw


def collect(source, output):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Expected full collector commit")
    output.mkdir(parents=True, exist_ok=False)
    certificate = None
    certificate_error = None
    try:
        certificate = fetch_certificate()
        (output / "google-candidate-key.asc").write_bytes(certificate)
    except (OSError, ValueError) as error:
        certificate_error = type(error).__name__
    session = RepositorySession(fetch)
    entries = []
    for index, (identity, repository, observed) in enumerate(PILOT):
        entry = {"identity": list(identity), "observedSha256": observed,
                 "signatureVerification": "NOT_PERFORMED",
                 "publisherAuthentication": "UNRESOLVED", "reviewStatus": "UNREVIEWED"}
        entries.append(entry)
        if index >= len(SIGNATURES):
            entry["reason"] = "NO_INDEPENDENT_FULL_FINGERPRINT_PAIR"
            continue
        entry.update(expectedSigningFingerprint=SIGNER, expectedPrimaryFingerprint=PRIMARY,
                     expectedSignatureSha256=SIGNATURES[index])
        if certificate is None:
            entry["reason"] = "CERTIFICATE_UNAVAILABLE"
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
            entry["verification"] = verify_detached(payload, detached, certificate, observed,
                                                     SIGNATURES[index], SIGNER, PRIMARY)
            entry["signatureVerification"] = "VALID_CANDIDATE_KEY"
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            if isinstance(error, VerificationRejected):
                entry["rejectedEvidence"] = error.evidence
            entry["signatureVerification"] = "REJECTED"
            entry["reason"] = str(error) if isinstance(error, ValueError) else type(error).__name__
    report = {"schemaVersion": 1, "collectorCommit": source,
              "observationSource": EVIDENCE_SOURCE, "observationLedgerSha256": LEDGER_SHA,
              "certificateUrl": KEY_URL, "certificateSha256": sha(certificate) if certificate else None,
              "certificateError": certificate_error, "entries": entries,
              "reviewStatus": "UNREVIEWED", "enforcement": False,
              "limitations": ["Candidate signer/primary scope is not publisher authorization.",
                              "No automatic trust or current revocation freshness guarantee.",
                              "Only two AAPT2 artifacts are selected for actual verification.",
                              "KSP and coroutines remain unresolved without full fingerprint pairs."]}
    (output / "signature-review.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                                 encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = collect(args.source_commit, args.output)
    for entry in report["entries"]:
        print(entry["identity"][-1], entry["signatureVerification"], entry["publisherAuthentication"])
    if any(entry["signatureVerification"] != "VALID_CANDIDATE_KEY"
           for entry in report["entries"][:len(SIGNATURES)]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
