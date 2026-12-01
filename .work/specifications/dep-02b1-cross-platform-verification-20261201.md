# DEP-02b1 — independent hosted cross-platform verification discovery

Refs #466, #467, #465. Accepted main 98d94c4e37f3d41eb86deff3d9ba5ccac805ca28. Linux bootstrap artifact 15464704447 independently inspected, 1733 artifact identities / 1051 GAV, standalone 338 / 195, subset with no conflict. Exact #467 inventory 15465312170 confirmed 345/345 runtime and 264/264 build GAV present in root preview (coordinate presence, not artifact coverage).

## Scope

Retain accepted Linux discovery and add independent Windows hosted job, fresh isolated Gradle user home, same root and standalone dry-run help, exact checkout SHA, wrapper/JDK guard. Move previews outside Gradle paths; assert no active metadata or tracked/index changes. Separate platform evidence with immutable accepted IDs; compare on third hosted job using pinned official actions/download-artifact v8.0.2 (9000827ccba6bdab643e8b6fd33ac0654aef8333), digest-mismatch error. No emulator changes or dependency version changes. Both OSes share public repositories, not caches; this is reproducibility observation, not independent publisher proof.

## Acceptance

Recompute both review reports from original XML and exact source, reject stale/mismatched report, wrong platform, malformed input, missing/duplicate artifact IDs and hash conflicts (including across root/standalone scope). Report per-scope overlap and OS-only differences, no automatic union or trust. Conflicts produce review JSON and fail comparison. Require all triggered workflows and all three bootstrap jobs SUCCESS, inspect live reports. No active metadata, no locks, no lenient/off, no new enforcement. Publisher-signature/key identity verification, independent publisher checksums, task-time artifact coverage and strict enforcement remain separate gates. See Gradle dependency verification docs https://docs.gradle.org/current/userguide/dependency_verification.html .
