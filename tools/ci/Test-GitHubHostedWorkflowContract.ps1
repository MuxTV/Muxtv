[CmdletBinding()]
param(
    [string]$RepositoryRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RepositoryRoot)) {
    $RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
} else {
    $RepositoryRoot = (Resolve-Path $RepositoryRoot).Path
}

$workflowRoot = Join-Path $RepositoryRoot ".github/workflows"
$jdkActionPath = Join-Path $RepositoryRoot ".github/actions/setup-muxtv-jdks/action.yml"

$supportedWorkflows = @(
    "dependency-verification-bootstrap.yml",
    "android-tv-focused-device.yml",
    "android-tv-product-device-matrix.yml",
    "app-tv-lint.yml",
    "benchmark-foundation.yml",
    "c364-production-room-adaptation.yml",
    "database-migration-device-matrix.yml",
    "focused-m3u-evidence.yml",
    "integration-gate.yml",
    "m0-catalog-measurement-correctness.yml",
    "measurement-variance-smoke.yml",
    "media3-lint.yml",
    "phase00-red.yml",
    "self-hosted-validation.yml"
)

$dualJdkWorkflows = @(
    "dependency-verification-bootstrap.yml",
    "android-tv-focused-device.yml",
    "android-tv-product-device-matrix.yml",
    "app-tv-lint.yml",
    "benchmark-foundation.yml",
    "c364-production-room-adaptation.yml",
    "database-migration-device-matrix.yml",
    "focused-m3u-evidence.yml",
    "integration-gate.yml",
    "m0-catalog-measurement-correctness.yml",
    "measurement-variance-smoke.yml",
    "media3-lint.yml",
    "self-hosted-validation.yml"
)

$forbiddenPatterns = [ordered]@{
    "self-hosted runner label" = '(?im)^\s*runs-on\s*:\s*.*self-hosted.*$'
    "self-hosted preflight helper" = 'Assert-SelfHostedRunnerPreflight\.ps1'
    "persistent runner reset helper" = 'Reset-SelfHostedAndroidState\.ps1'
}

$violations = [System.Collections.Generic.List[string]]::new()

foreach ($workflow in $supportedWorkflows) {
    $path = Join-Path $workflowRoot $workflow
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $violations.Add("${workflow}: supported workflow file is missing")
        continue
    }

    $content = Get-Content -LiteralPath $path -Raw
    foreach ($entry in $forbiddenPatterns.GetEnumerator()) {
        if ($content -match $entry.Value) {
            $violations.Add("${workflow}: $($entry.Key)")
        }
    }

    if ($workflow -in $dualJdkWorkflows) {
        if ($content.IndexOf('uses: ./.github/actions/setup-muxtv-jdks', [System.StringComparison]::Ordinal) -lt 0) {
            $violations.Add("${workflow}: missing repository dual-JDK setup action")
        }
        if ($content -match '(?m)^\s*uses:\s*actions/setup-java@') {
            $violations.Add("${workflow}: bypasses repository dual-JDK setup with direct setup-java")
        }
    }
}

$c364WorkflowPath = Join-Path $workflowRoot "c364-production-room-adaptation.yml"
$c364SmokeRunnerPath = Join-Path $RepositoryRoot "tools/ci/Run-HostedC364ProductionRoomSmoke.sh"
$c364SmokeTestPath = Join-Path $RepositoryRoot "core/database/src/androidTest/kotlin/app/muxtv/database/C03ProductionRoomMeasurementTest.kt"

if (-not (Test-Path -LiteralPath $c364SmokeTestPath -PathType Leaf)) {
    $violations.Add("C03ProductionRoomMeasurementTest.kt: focused smoke test is missing")
} else {
    $c364SmokeTest = Get-Content -LiteralPath $c364SmokeTestPath -Raw
    if ($c364SmokeTest.IndexOf("@CatalogDatabaseMeasurement", [System.StringComparison]::Ordinal) -lt 0) {
        $violations.Add("C03ProductionRoomMeasurementTest.kt: measurement annotation is required to keep C03 out of ordinary device matrices")
    }
}

if (-not (Test-Path -LiteralPath $c364SmokeRunnerPath -PathType Leaf)) {
    $violations.Add("c364-production-room-adaptation.yml: missing focused C364 smoke runner")
} elseif (Test-Path -LiteralPath $c364WorkflowPath -PathType Leaf) {
    $c364Workflow = Get-Content -LiteralPath $c364WorkflowPath -Raw
    foreach ($requiredToken in @(
        "Run-HostedC364ProductionRoomSmoke.sh",
        "api_level: 26",
        "arch: x86",
        "ram: 1536M",
        "avd_name: MuxTV_TV_OLD_API26",
        "api_level: 36",
        "arch: x86_64",
        "ram: 2048M",
        "avd_name: MuxTV_TV_CURRENT_API36",
        "script: bash ./tools/ci/Run-HostedC364ProductionRoomSmoke.sh"
    )) {
        if ($c364Workflow.IndexOf($requiredToken, [System.StringComparison]::Ordinal) -lt 0) {
            $violations.Add("c364-production-room-adaptation.yml: missing C364 smoke contract token: $requiredToken")
        }
    }

    $c364SmokeRunner = Get-Content -LiteralPath $c364SmokeRunnerPath -Raw
    foreach ($requiredToken in @(
        "set -euo pipefail",
        "-PcatalogMeasurements=true",
        "C03ProductionRoomMeasurementTest"
    )) {
        if ($c364SmokeRunner.IndexOf($requiredToken, [System.StringComparison]::Ordinal) -lt 0) {
            $violations.Add("Run-HostedC364ProductionRoomSmoke.sh: missing focused smoke token: $requiredToken")
        }
    }
    if ($c364Workflow -match '(?ms)script:\s*\|\s*\r?\n\s*set -euo pipefail') {
        $violations.Add("c364-production-room-adaptation.yml: multiline emulator script must not rely on /bin/sh pipefail")
    }
}

if (-not (Test-Path -LiteralPath $jdkActionPath -PathType Leaf)) {
    $violations.Add("setup-muxtv-jdks: composite action is missing")
} else {
    $jdkAction = Get-Content -LiteralPath $jdkActionPath -Raw
    foreach ($requiredToken in @(
        'Assert-GradleWrapperIntegrity.ps1',
        'actions/setup-java@b6effb05e454b25005698d916606bdc6ffcbf961',
        "java-version: '17'",
        'set-default: false',
        "java-version: '25'",
        'org.gradle.java.installations.fromEnv=JAVA_HOME_17_X64,JAVA_HOME_25_X64'
    )) {
        if ($jdkAction.IndexOf($requiredToken, [System.StringComparison]::Ordinal) -lt 0) {
            $violations.Add("setup-muxtv-jdks: missing toolchain contract token: $requiredToken")
        }
    }
}

# Dependency qualification must not silently skip a specialized lane when only
# the wrapper, convention build, or another central toolchain input changes.
# Read only the pull_request paths block, not comments, jobs or dispatch paths.
$toolchainQualificationWorkflows = @(
    "c364-production-room-adaptation.yml",
    "database-migration-device-matrix.yml",
    "m0-catalog-measurement-correctness.yml",
    "local-control-phone-qr.yml",
    "local-control-android-crypto-compat.yml",
    "release-r8-config-analyzer.yml",
    "release-artifact-provenance.yml",
    "release-sbom-evidence.yml",
    "benchmark-in-process-tracing.yml",
    "hosted-ci-contract.yml",
    "dependency-inventory.yml",
    "media3-lint.yml",
    "app-tv-lint.yml",
    "android-tv-product-device-matrix.yml",
    "lc04-phone-native-proof-device-matrix.yml",
    "ksp-regeneration-evidence.yml"
)
$toolchainInputs = @(
    "gradle/libs.versions.toml",
    "gradle/wrapper/**",
    "gradlew",
    "gradlew.bat",
    "gradle.properties",
    "build-logic/**",
    "settings.gradle.kts",
    "build.gradle.kts"
)

foreach ($workflow in $toolchainQualificationWorkflows) {
    $path = Join-Path $workflowRoot $workflow
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $violations.Add("${workflow}: toolchain qualification workflow is missing")
        continue
    }

    $content = Get-Content -LiteralPath $path -Raw
    $prBlock = [regex]::Match($content, '(?ms)^  pull_request:[ \t]*\r?\n(?<body>.*?)(?=^  \S|^\S|\z)')
    $pathBlock = [regex]::Match($prBlock.Groups["body"].Value, '(?m)^    paths:[ \t]*\r?\n(?<paths>(?:^      - [^\r\n]+\r?\n?)+)')
    if (-not $prBlock.Success -or -not $pathBlock.Success) {
        $violations.Add("${workflow}: missing explicit pull_request toolchain path filters")
        continue
    }

    $paths = @([regex]::Matches($pathBlock.Groups["paths"].Value, '(?m)^      - (?<path>[^\r\n]+)') | ForEach-Object {
        $_.Groups["path"].Value.Trim().Trim([char[]]@([char]39, [char]34))
    })
    if (@($paths | Where-Object { $_.StartsWith("!", [System.StringComparison]::Ordinal) }).Count -gt 0) {
        $violations.Add("${workflow}: negative path filters require explicit routing review")
    }
    foreach ($inputPath in $toolchainInputs) {
        if ($inputPath -cin $paths) { continue }
        if ($inputPath.StartsWith("gradle/", [System.StringComparison]::Ordinal) -and "gradle/**" -cin $paths) { continue }
        $violations.Add("${workflow}: missing toolchain path filter: $inputPath")
    }
}

# Full hosted validation intentionally has no PR path filtering.
$hostedValidation = Get-Content -LiteralPath (Join-Path $workflowRoot "self-hosted-validation.yml") -Raw
$fullPr = [regex]::Match($hostedValidation, '(?ms)^  pull_request:[ \t]*\r?\n(?<body>.*?)(?=^  \S|^\S|\z)')
if (-not $fullPr.Success -or $fullPr.Groups["body"].Value -match '(?m)^    paths(?:-ignore)?:') {
    $violations.Add("self-hosted-validation.yml: full hosted PR validation must remain path-unfiltered")
}

if ($violations.Count -gt 0) {
    $message = @(
        "GitHub-hosted workflow contract failed."
        "Public-repository CI must not depend on the removed private self-hosted runner and must expose all required JDK toolchains."
        "Violations:"
        ($violations | ForEach-Object { "  - $_" })
    ) -join [Environment]::NewLine
    throw $message
}

Write-Host "GitHub-hosted workflow contract passed for $($supportedWorkflows.Count) supported workflows with dual-JDK discovery where required."
