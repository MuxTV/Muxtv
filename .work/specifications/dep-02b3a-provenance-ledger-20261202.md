# DEP-02b3a — review-only publisher provenance ledger

Refs #466, #469. Accepted main 25a0080c2bbee4e8ec844768f10cd954e44b23f7; exact accepted evidence source 1ea89f7f2e7078df22097710f12addb7baba07b7, run 46894598544 (4/4 workflows, 5/5 specialized jobs). Independent review: all 16 requested task markers EXECUTED per host, root 1733→1932 (+195 POM, 3 JAR, 1 module), standalone 338→338, root/union cross-host overlap 1931, only AAPT2 9.5.1-16666295 OS classifiers differ, union 1933, no common hash conflicts or dropped preview identities. Original ZIP digest references:

| Platform | Stage | Artifact ID | SHA-256 |
|---|---|---:|---|
| Linux | preview | 15610333514 | 48b4340c5554ba62fbc17bf0cbb72dcdd9753ac7482c6a37d4b813ae5c15fc92 |
| Windows | preview | 15611915291 | eb415924a1339bcd9349ce677836681f25678f3c863e659c7dce12789b0ec34e |
| Linux | execution | 15612816855 | 2c647da5b7298f4f74aefa1bc214532f73661d2682d677a8fa2e8feb05766880 |
| Windows | execution | 15614396527 | fda40eeae2acc5cc99a9be46e90b8899fbb88b5b1006cd4aba275d44e5194726 |

## Scope and acceptance

Build a deterministic JSON review queue from separately digest-checked extracted inputs in linux/preview, linux/execution, windows/preview, windows/execution. Validate exact-source reports and raw XML/log digests, require all requested task markers EXECUTED, reject conflicts across every platform/scope/stage and retain dry-run-only observations. Identity is (group, module, version, artifact filename), not GAV alone. Each entry remains UNREVIEWED; filename triage does not establish publisher identity. No network fetch, signature trust, checksum allowlist, active Gradle policy, locking or production changes. Artifact IDs/run ID are supplied labels, not authenticated by this CLI; caller must verify GitHub run metadata and archive digests before extraction.

Run (from repository root, with independently verified and extracted inputs):

```sh
python3 tools/dependencies/verification_provenance.py \
  --directory .work/evidence/provenance-input \
  --source-commit 1ea89f7f2e7078df22097710f12addb7baba07b7 \
  --run-id 46894598544 \
  --linux-preview-id 15610333514 --linux-execution-id 15612816855 \
  --windows-preview-id 15611915291 --windows-execution-id 15614396527 \
  --output .work/evidence/provenance-input/review-queue.json
```

Historical artifacts expire; this is a reusable offline tool, not a permanent CI dependency on old artifact IDs. The inventory workflow already discovers test_*.py. Require all routed exact-head CI and actual accepted-input queue inspection (1933 unique, all UNREVIEWED) before accepting this slice. No assertion that artifact bytes or signatures have been independently authenticated.

## Subsequent publisher review (DEP-02b3b+)

Start with executable build-time artifacts (AGP/AAPT2, KSP, Kotlin plugins) and runtime binaries; include POM/module and plugin-marker resolution metadata in full coverage. For Maven Central use detached signatures with independently authenticated full publisher key fingerprints or publisher-controlled out-of-band digest/attestation; repository-provided bytes plus a checksum from the same repository are not independent publisher proof. For Google Maven and plugin portal, identify official publisher/distribution channels individually; no group-prefix trust or assumed signature availability. Record source URLs, artifact identity, observed and independently checked digest, verification method, reviewer decision and evidence limitations. Unsupported/unsigned artifacts stay unresolved until explicit risk review; no automatic exceptions or verification policy. Do not start DEP-02c before reviewed decisions and coverage accounting.

References: https://docs.gradle.org/current/userguide/dependency_verification.html ; https://central.sonatype.org/publish/requirements/gpg/ ; https://central.sonatype.org/publish/requirements/ .
