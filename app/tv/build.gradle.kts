import org.cyclonedx.Version
import org.cyclonedx.gradle.CyclonedxDirectTask
import org.cyclonedx.model.Component

plugins {
    id("muxtv.android.application")
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.hilt)
    alias(libs.plugins.ksp)
    alias(libs.plugins.androidx.baselineprofile)
    alias(libs.plugins.cyclonedx.bom)
}

android {
    namespace = "app.muxtv"
    defaultConfig {
        applicationId = "app.muxtv.tv"
        versionCode = 1001
        versionName = "0.1.0-alpha.1"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes {
        debug { applicationIdSuffix = ".debug" }
        release {
            optimization {
                enable = true
            }
        }
    }
    buildFeatures { compose = true }
}

dependencies {
    constraints {
        implementation(libs.guava.android) {
            because("Guava Android security remediation: GHSA-xxph-c9ww-hj94 and upstream 33.8.0 hash-flooding hardening")
        }
    }

    implementation(project(":catalog:api"))
    implementation(project(":catalog:importer"))
    implementation(project(":catalog:ingest"))
    implementation(project(":catalog:refresh"))
    implementation(project(":catalog:sync"))
    implementation(project(":catalog:onboarding"))
    implementation(project(":core:credentials"))
    implementation(project(":local-control:server"))
    implementation(project(":local-control:tv-qr"))
    implementation(project(":local-control:native-transport"))
    implementation(project(":local-control:mxh1-lan"))
    implementation(project(":local-control:onboarding"))
    implementation(project(":local-control:enrollment"))
    implementation(project(":core:database"))
    implementation(project(":core:designsystem"))
    implementation(project(":core:network"))
    implementation(project(":core:ui"))
    implementation(project(":feature:home"))
    implementation(project(":feature:channels"))
    implementation(project(":feature:guide"))
    implementation(project(":feature:search"))
    implementation(project(":feature:player"))
    implementation(project(":feature:sources"))
    implementation(project(":feature:doctor"))
    implementation(project(":feature:settings"))
    implementation(project(":player:media3"))
    implementation(project(":player:api"))
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.foundation)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.runtime.compose)
    implementation(libs.lifecycle.viewmodel.navigation3)
    implementation(libs.navigation3.runtime)
    implementation(libs.navigation3.ui)
    implementation(libs.kotlinx.serialization.core)
    implementation(libs.tv.material)
    implementation(libs.media3.ui.compose)
    implementation(libs.coroutines.android)
    implementation(libs.hilt.android)
    implementation(libs.androidx.hilt.work)
    implementation(libs.work.runtime)
    implementation(libs.profileinstaller)
    implementation(libs.zxing.core)
    baselineProfile(project(":benchmark:macrobenchmark"))
    ksp(libs.hilt.compiler)
    ksp(libs.androidx.hilt.compiler)
    testImplementation(libs.junit)
    testImplementation(libs.truth)
    // Production adapter + ORIGINAL F6-bound encrypted record bridge JVM evidence.
    // All lab-only components stay in test scope, never phone/TV runtime.
    testImplementation(project(":local-control:mxh1-session-lab"))
    testImplementation(project(":local-control:qr-public"))
    testImplementation(project(":local-control:source-aead"))
    testImplementation(project(":local-control:source-command-wire"))
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.core)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.espresso.core)
    androidTestImplementation(libs.truth)
    androidTestImplementation(platform(libs.okhttp.bom))
    androidTestImplementation(libs.mockwebserver3)
    androidTestImplementation(project(":core:testing"))
    // TV-only Android proof: original F6 -> production Room catalog import.
    androidTestImplementation(project(":local-control:mxh1-session-lab"))
    androidTestImplementation(project(":local-control:qr-public"))
    androidTestImplementation(project(":local-control:source-aead"))
    androidTestImplementation(project(":local-control:source-command-wire"))
    androidTestImplementation(platform(libs.compose.bom))
    androidTestImplementation(libs.compose.ui.test.junit4)
    debugImplementation(libs.compose.ui.test.manifest)
}

// The Baseline Profile plugin creates benchmarkRelease after the Android DSL is evaluated.
// Keep tracing-wire ONLY in that evidence variant, and enabled by default for
// the dedicated in-process trace CI. The standalone cold-start comparison opts
// out: it measures real Perfetto startup timings and ART compilation modes,
// not an in-process trace flush which can fail on Android TV API36 emulators.
// This flag never changes normal release/debug app dependencies.
val inProcessTraceFlag = providers.gradleProperty("muxtvBenchmarkInProcessTracing").orNull
require(inProcessTraceFlag == null || inProcessTraceFlag == "true" || inProcessTraceFlag == "false") {
    "muxtvBenchmarkInProcessTracing must be true or false."
}
configurations.configureEach {
    if (name == "benchmarkReleaseImplementation" && inProcessTraceFlag != "false") {
        dependencies.add(project.dependencies.create(libs.androidx.tracing.wire.get()))
    }
}

baselineProfile {
    automaticGenerationDuringBuild = false
    saveInSrc = true
}

tasks.named<CyclonedxDirectTask>("cyclonedxDirectBom") {
    projectType = Component.Type.APPLICATION
    schemaVersion = Version.VERSION_16
    componentName = "app.muxtv.tv"
    componentVersion = android.defaultConfig.versionName ?: error("MuxTV release versionName must be defined for SBOM generation.")
    includeConfigs = listOf("releaseRuntimeClasspath")
    testConfigs = emptyList()
    includeBuildEnvironment = false
    includeBomSerialNumber = false
    includeBuildSystem = false
    jsonOutput.set(layout.buildDirectory.file("reports/sbom/muxtv-tv-release.cdx.json"))
    xmlOutput.unsetConvention()
}
