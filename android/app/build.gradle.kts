import java.security.MessageDigest
import java.util.Base64

plugins {
    id("com.android.application")
}

// ---------------------------------------------------------------------------------------------------------------
// Release identity. Official values live here; the release tool (release/tools/prepare_release.py) overrides them
// only for the isolated update-test builds: -Pnetvoice.versionCode=… -Pnetvoice.versionName=… -Pnetvoice.updateChannel=test
// ---------------------------------------------------------------------------------------------------------------
val officialVersionCode = 11
val officialVersionName = "1.4.0"

val appVersionCode = providers.gradleProperty("netvoice.versionCode").map(String::toInt).getOrElse(officialVersionCode)
val appVersionName = providers.gradleProperty("netvoice.versionName").getOrElse(officialVersionName)
val updateChannel = providers.gradleProperty("netvoice.updateChannel").getOrElse("stable")
require(updateChannel == "stable" || updateChannel == "test") { "netvoice.updateChannel must be 'stable' or 'test'" }
require(Regex("^\\d{1,4}\\.\\d{1,4}\\.\\d{1,4}(-[0-9A-Za-z.]{1,20})?$").matches(appVersionName)) {
    "netvoice.versionName '$appVersionName' is not MAJOR.MINOR.PATCH[-suffix]"
}
require(updateChannel == "test" || !appVersionName.contains('-')) { "Stable builds cannot use a prerelease version name" }

// ---------------------------------------------------------------------------------------------------------------
// Public update trust anchors (release/trust/). Never private keys: only certificate fingerprints and public keys.
// ---------------------------------------------------------------------------------------------------------------
val trustDir = rootDir.parentFile.resolve("release/trust")
val trustProblems = mutableListOf<String>()

fun trustLines(name: String): List<String> {
    val file = trustDir.resolve(name)
    if (!file.isFile) {
        trustProblems += "missing release/trust/$name"
        return emptyList()
    }
    return file.readLines().map { it.substringBefore('#').trim() }.filter { it.isNotEmpty() }
}

val apkCertificates = trustLines("apk-signing-certificates.txt").map { it.lowercase() }.also { certs ->
    if (certs.isEmpty()) trustProblems += "no APK signing certificate fingerprints"
    certs.filterNot { Regex("^[0-9a-f]{64}$").matches(it) }.forEach { trustProblems += "malformed certificate fingerprint '$it'" }
}

val metadataKeys = trustLines("metadata-public-keys.txt").mapNotNull { line ->
    val parts = line.split(Regex("\\s+"))
    val der = try {
        Base64.getDecoder().decode(parts.getOrNull(1) ?: "")
    } catch (e: IllegalArgumentException) {
        null
    }
    val keyId = der?.let { MessageDigest.getInstance("SHA-256").digest(it).joinToString("") { b -> "%02x".format(b) } }
    if (parts.size != 2 || der == null || keyId != parts[0].lowercase()) {
        trustProblems += "metadata key entry does not match its key id: '${parts.firstOrNull()}'"
        null
    } else {
        "$keyId:${parts[1]}"
    }
}.also { if (it.isEmpty()) trustProblems += "no release-metadata public keys" }

// ---------------------------------------------------------------------------------------------------------------
// Production APK signing: read only from the environment of the release tool's Gradle process. Nothing secret is
// stored in the repository, in gradle.properties or on the command line. There is no debug-key fallback.
// ---------------------------------------------------------------------------------------------------------------
val keystorePath = providers.environmentVariable("NETVOICE_KEYSTORE_FILE")
    .getOrElse("${System.getProperty("user.home")}/.netvoice-signing/netvoice-release.jks")
val keystorePassword = providers.environmentVariable("NETVOICE_KEYSTORE_PASSWORD").orNull
val keyAliasName = providers.environmentVariable("NETVOICE_KEY_ALIAS").getOrElse("netvoice")
val keyPasswordValue = providers.environmentVariable("NETVOICE_KEY_PASSWORD").orNull ?: keystorePassword
val releaseSigningProblems = buildList {
    if (!file(keystorePath).isFile) add("production keystore not found at the configured path")
    if (keystorePassword.isNullOrEmpty()) add("NETVOICE_KEYSTORE_PASSWORD is not set (run release/tools/prepare_release.py)")
}

android {
    namespace = "com.netvoice.app"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.netvoice.app"
        minSdk = 26
        targetSdk = 37
        versionCode = appVersionCode
        versionName = appVersionName
        buildConfigField("String", "UPDATE_CHANNEL", "\"$updateChannel\"")
        buildConfigField("String", "UPDATE_METADATA_KEYS", "\"${metadataKeys.joinToString(";")}\"")
        buildConfigField("String", "UPDATE_APK_CERTIFICATES", "\"${apkCertificates.joinToString(";")}\"")
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        create("release") {
            storeFile = file(keystorePath)
            storePassword = keystorePassword
            keyAlias = keyAliasName
            keyPassword = keyPasswordValue
        }
    }

    buildTypes {
        getByName("release") {
            // Official builds are signed only with the production key (see documentation/RELEASE.md). Without the
            // signing environment the release build stops in verifyReleaseConfiguration instead of falling back.
            signingConfig = if (releaseSigningProblems.isEmpty()) signingConfigs.getByName("release") else null
            // Code shrinking stays off to keep behavior identical to the tested builds.
            isMinifyEnabled = false
        }
    }

    testOptions {
        // android.util.Log etc. return defaults in JVM unit tests instead of throwing.
        unitTests.isReturnDefaultValues = true
    }
}

val releaseProblems = releaseSigningProblems + trustProblems
val verifyReleaseConfiguration by tasks.registering {
    description = "Fails a release build when production signing or the update trust anchors are missing."
    doLast {
        if (releaseProblems.isNotEmpty()) {
            throw GradleException("Release build refused:\n  - " + releaseProblems.joinToString("\n  - "))
        }
    }
}
tasks.matching { it.name == "packageRelease" || it.name == "assembleRelease" || it.name == "bundleRelease" }
    .configureEach { dependsOn(verifyReleaseConfiguration) }

dependencies {
    // Background update checks (owner-approved for 1.4.0). WorkManager persists its own schedule internally.
    implementation("androidx.work:work-runtime:2.12.0")

    // Test-only: JUnit runner and the reference org.json implementation (android.jar only has stubs).
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
