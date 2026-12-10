plugins {
    id("muxtv.android.application")
}

android {
    namespace = "app.muxtv.phone"
    defaultConfig {
        applicationId = "app.muxtv.phone"
        versionCode = 1
        versionName = "0.1.0-dev"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
}

dependencies {
    constraints {
        implementation(libs.guava.android) {
            because("Guava Android security remediation: GHSA-xxph-c9ww-hj94 and upstream 33.8.0 hash-flooding hardening")
        }
    }

    implementation(project(":local-control:qr-public"))
    implementation(project(":local-control:enrollment"))
    implementation(project(":local-control:phone-flow"))
    implementation(project(":local-control:native-transport"))
    implementation(project(":local-control:mxh1-lan"))
    implementation(project(":local-control:mxh1-session-lab"))
    implementation(libs.activity.compose)
    implementation(libs.camera.camera2)
    implementation(libs.camera.lifecycle)
    implementation(libs.camera.view)
    implementation(libs.zxing.core)
    testImplementation(libs.junit)
    testImplementation(libs.truth)
    // Only for an on-emulator, REAL selected-Network/TV-owner six-frame test.
    androidTestImplementation(project(":local-control:tv-qr"))
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.core)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.truth)
}
