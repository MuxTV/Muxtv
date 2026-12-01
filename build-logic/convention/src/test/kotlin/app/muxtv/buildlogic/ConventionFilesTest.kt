package app.muxtv.buildlogic

import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ConventionFilesTest {
    private val repositoryRoot = File(System.getProperty("user.dir")).parentFile.parentFile

    @Test
    fun `version catalog contains the reviewed dependency pins`() {
        val catalog = repositoryRoot.resolve("gradle/libs.versions.toml").readText()
        listOf(
            "agp = \"9.5.1\"",
            "kotlin = \"2.4.21\"",
            "ksp = \"2.3.14\"",
            "compose-bom = \"2026.06.00\"",
            "tv-material = \"1.1.0\"",
            "tv-foundation = \"1.0.0\"",
            "navigation3 = \"1.1.7\"",
            "media3 = \"1.11.1\"",
            "room3 = \"3.0.0\"",
            "dagger-hilt = \"2.60.1\"",
            "work = \"2.11.2\"",
            "datastore = \"1.2.1\"",
            "tracing = \"2.0.1\"",
            "guava-android = \"33.8.0-android\"",
        ).forEach { expected -> assertContains(catalog, expected) }
    }

    @Test
    fun `Guava security constraint is limited to the Android applications`() {
        val catalog = repositoryRoot.resolve("gradle/libs.versions.toml").readText()
        assertContains(catalog, "guava-android = { module = \"com.google.guava:guava\", version.ref = \"guava-android\" }")
        val constraint = """
                constraints {
                    implementation(libs.guava.android) {
                        because("Guava Android security remediation: GHSA-xxph-c9ww-hj94 and upstream 33.8.0 hash-flooding hardening")
                    }
                }
        """.trimIndent().prependIndent("    ")
        listOf("app/tv/build.gradle.kts", "app/phone/build.gradle.kts").forEach { path ->
            val script = repositoryRoot.resolve(path).readText().replace("\r\n", "\n")
            assertContains(script, "dependencies {\n" + constraint, message = path)
            assertEquals(1, script.countLiteral("libs.guava.android"), path)
        }
    }

    @Test
    fun `included build toolchain agrees with reviewed catalog pins`() {
        val convention = repositoryRoot.resolve("build-logic/convention/build.gradle.kts").readText()
        assertContains(convention, "implementation(\"com.android.tools.build:gradle:9.5.1\")")
        assertContains(convention, "implementation(\"org.jetbrains.kotlin:kotlin-gradle-plugin:2.4.21\")")
    }

    @Test
    fun `three convention plugin sources exist`() {
        val sourceRoot = repositoryRoot.resolve("build-logic/convention/src/main/kotlin/app/muxtv/buildlogic")
        listOf(
            "AndroidApplicationConventionPlugin.kt",
            "AndroidLibraryConventionPlugin.kt",
            "KotlinLibraryConventionPlugin.kt",
        ).forEach { name ->
            assertTrue(sourceRoot.resolve(name).isFile, "Missing convention plugin source: $name")
        }
    }

    @Test
    fun `tracing instruments accepted search and player adapter boundaries`() {
        val searchRepository = repositoryRoot.resolve(
            "core/database/src/main/kotlin/app/muxtv/database/RoomChannelSearchRepository.kt",
        ).readText()
        val playbackService = repositoryRoot.resolve(
            "player/media3/src/main/kotlin/app/muxtv/player/media3/MuxTvPlaybackService.kt",
        ).readText()

        assertContains(
            searchRepository,
            "MuxTvTrace.global.coroutineSection(MuxTvTraceSection.SEARCH) {",
        )
        assertEquals(
            2,
            playbackService.countLiteral(
                "MuxTvTrace.global.section(MuxTvTraceSection.PLAYER_PREPARE) {",
            ),
            "Internal and external player prepare paths must share the same bounded trace taxonomy.",
        )
        assertEquals(
            2,
            playbackService.countLiteral(
                "MuxTvTrace.global.section(MuxTvTraceSection.FIRST_FRAME) {",
            ),
            "Internal and external first-frame callbacks must emit the same bounded trace slice.",
        )
    }

    @Test
    fun `catchup initial media position reaches the service owned Media3 install`() {
        val playbackCatalogApi = repositoryRoot.resolve(
            "catalog/api/src/main/kotlin/app/muxtv/catalog/PlaybackCatalog.kt",
        ).readText()
        val roomPlaybackCatalog = repositoryRoot.resolve(
            "core/database/src/main/kotlin/app/muxtv/database/RoomPlaybackCatalog.kt",
        ).readText()
        val playbackSessionRequest = repositoryRoot.resolve(
            "player/media3/src/main/kotlin/app/muxtv/player/media3/PlaybackSessionRequest.kt",
        ).readText()
        val playbackService = repositoryRoot.resolve(
            "player/media3/src/main/kotlin/app/muxtv/player/media3/MuxTvPlaybackService.kt",
        ).readText()

        assertContains(playbackCatalogApi, "val initialMediaPositionMillis: Long = 0L,")
        assertContains(roomPlaybackCatalog, "initialMediaPositionMillis = archive.initialMediaPositionMillis,")
        assertContains(playbackSessionRequest, "val initialMediaPositionMillis: Long = 0L,")
        assertContains(playbackService, "initialMediaPositionMillis = resolved.initialMediaPositionMillis,")
        assertContains(
            playbackService,
            "sessionRequest.initialMediaPositionMillis.takeIf { it > 0L } ?: C.TIME_UNSET",
        )
        assertContains(playbackService, "startPositionMillis,")
    }
}

private fun String.countLiteral(value: String): Int =
    windowed(value.length, step = 1, partialWindows = false).count { it == value }
