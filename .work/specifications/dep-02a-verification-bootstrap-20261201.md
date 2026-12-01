# DEP-02a — review-only verification bootstrap

Refs #466, #465, #463, #179. Baseline accepted main ddcd32c0f1e17e8a0b99ba83172ed21f6243036e. No active verification metadata or Gradle lockfiles in the accepted tree. Preserve all dependency versions, wrapper, repositories, AVDs and product code.

## Decision and scope

Official Gradle documentation: https://docs.gradle.org/current/userguide/dependency_verification.html and https://docs.gradle.org/current/userguide/dependency_locking.html . The dry-run preview `--write-verification-metadata sha256 --dry-run help` is a discovery mechanism, not independent publisher authentication. It covers resolvable configurations discovered by Gradle but may miss resolution at task execution; only a Linux hosted runner in this slice. Root composite and standalone build-logic must be observed separately because the latter can be invoked with -p build-logic. Use a fresh isolated Gradle user home shared across the two invocations; no restored cache, automatic trust, lenient/off flags, or automatic commits of metadata. Root and standalone previews must be moved out of active Gradle paths, and no active metadata may be created. Preserve failure logs. Actual Gradle 9.9.3 behavior is to be measured, not inferred from documentation alone.

## Acceptance

New hosted workflow, read-only permissions, exact checkout SHA, existing wrapper/JDK guard, bounded timeout, fixture validation, two nonempty XML previews and checksum-only structural comparison. Require valid single SHA-256 for each observed artifact; reject trust bypasses, malformed/duplicate identities and conflicting overlapping hashes. Preserve differences as explicit coverage observations, not proof of completeness. Publish raw previews, logs and JSON tagged UNREVIEWED with digest/source. No version/policy changes or lockfiles; no ordinary build with generated metadata. Review all triggered workflows before merge. If generation fails, diagnose the exact cause; do not activate partial metadata.

## Next slices

DEP-02b independently validate publisher checksums/signatures and trust sources, compare actual graph/metadata coverage including task-time resolution and Windows, investigate differences; no blanket allowlists or auto-trust from the same download. DEP-02c reviewed strict verification with tamper/missing-metadata negatives and all applicable exact-head gates, including standalone build-logic. DEP-02d scoped locking (project vs buildscript, root vs included build); compare versions to accepted inventory. DEP-02e drift reporting; separate residual build advisory/applicability and unselected test graph coverage. No claim that bootstrap remediates known vulnerabilities.
