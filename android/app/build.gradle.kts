import com.android.apksig.ApkVerifier
import com.android.build.api.artifact.SingleArtifact
import java.io.File
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.Base64
import java.util.Date

plugins {
    id("com.android.application")
}

// ---------------------------------------------------------------------------------------------------------------
// Release identity. Official values live here; the release tool (release/tools/prepare_release.py) overrides them
// only for the isolated update-test builds: -Pnetvoice.versionCode=… -Pnetvoice.versionName=… -Pnetvoice.updateChannel=test
// ---------------------------------------------------------------------------------------------------------------
val officialVersionCode = 12
val officialVersionName = "1.5.0"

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
// Communication trust anchor (NetVoice 1.5.0): the public certificate of the NetVoice Communication CA, the only CA
// the app trusts for the encrypted control channel (documentation/SECURITY_ARCHITECTURE.md). It is separate from
// the APK and metadata signing keys and is never a private key. Release builds use release/trust/netvoice-comm-ca.pem
// (the release tool's disposable-key self-test passes -Pnetvoice.commCaFile=… instead). Debug builds may instead
// trust a local development CA with -Pnetvoice.devCommCa=… (server/certificates.py dev); release builds refuse it.
// ---------------------------------------------------------------------------------------------------------------
class CommunicationCa(val field: String, val subjects: List<String>, val problems: List<String>)

fun communicationCa(file: File, label: String): CommunicationCa {
    if (!file.isFile) return CommunicationCa("", emptyList(), listOf("$label not found: ${file.path} (owner: server/certificates.py create-ca)"))
    val text = file.readText()
    if ("PRIVATE KEY" in text) return CommunicationCa("", emptyList(), listOf("$label ${file.name} contains a private key; only the CA certificate belongs there"))
    val certificates = try {
        file.inputStream().use { input -> CertificateFactory.getInstance("X.509").generateCertificates(input).map { it as X509Certificate } }
    } catch (e: Exception) {
        return CommunicationCa("", emptyList(), listOf("$label ${file.name} is not a PEM X.509 certificate"))
    }
    val problems = buildList {
        if (certificates.isEmpty()) add("$label ${file.name} holds no certificate")
        for (certificate in certificates) {
            val name = certificate.subjectX500Principal.name
            if (certificate.basicConstraints < 0) add("$label '$name' is not a CA certificate")
            if (certificate.notAfter.before(Date())) add("$label '$name' has expired")
        }
    }
    // Re-encoded from the parsed certificates, so nothing but certificate bytes can reach the APK.
    return CommunicationCa(certificates.joinToString(";") { Base64.getEncoder().encodeToString(it.encoded) },
        certificates.map { it.subjectX500Principal.name }, problems)
}

val releaseCommCaFile = providers.gradleProperty("netvoice.commCaFile").map { File(it) }
    .getOrElse(trustDir.resolve("netvoice-comm-ca.pem"))
val releaseCommCa = communicationCa(releaseCommCaFile, "Communication CA")
val devCommCaPath = providers.gradleProperty("netvoice.devCommCa").orNull
val debugCommCa = devCommCaPath?.let { path ->
    communicationCa(File(path), "Development communication CA").also {
        require(it.problems.isEmpty()) { it.problems.joinToString("; ") }
    }
} ?: releaseCommCa
// Withdrawn communication keys (SECURITY_ARCHITECTURE.md §8): optional release/trust/netvoice-comm-denied-keys.txt,
// one lowercase hex SHA-256 of a DER SubjectPublicKeyInfo per line ('#' starts a comment), as printed by
// server/certificates.py inspect. The app refuses a server whose key is listed and drops a listed CA from its trust
// anchors. A malformed line stops every build, because a mistyped value would silently leave a key trusted.
val commDeniedFile = trustDir.resolve("netvoice-comm-denied-keys.txt")
val commDeniedKeys: List<String> = if (!commDeniedFile.isFile) emptyList() else {
    val hex = Regex("[0-9a-f]{64}")
    commDeniedFile.readLines().mapIndexedNotNull { index, line ->
        val value = line.substringBefore('#').trim()
        when {
            value.isEmpty() -> null
            hex.matches(value) -> value
            else -> throw GradleException("${commDeniedFile.name} line ${index + 1} is not a lowercase 64-digit " +
                "hexadecimal SHA-256 value (server/certificates.py inspect prints it)")
        }
    }.distinct()
}
val commCaProblems = releaseCommCa.problems +
    releaseCommCa.subjects.filter { "DEVELOPMENT" in it.uppercase() }.map { "the release Communication CA '$it' is a development CA" } +
    listOfNotNull(devCommCaPath?.let { "netvoice.devCommCa is for debug builds only; remove it for a release build" })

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
        testInstrumentationRunner = "com.netvoice.app.update.EmulatorUpdateInstrumentation"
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
            // Official APKs carry APK Signature Scheme v2 and v3. AGP 9.1.1 adds v3 only when enableV3Signing is
            // set (its default is false) and derives v2 from minSdk, so both are explicit. v3 is the scheme that
            // allows a future signing-key rotation. v1 (JAR signing) is unnecessary from API 24, and v4 needs a
            // separate .idsig file for incremental installs, so both stay off. Checked after packaging below.
            enableV1Signing = false
            enableV2Signing = true
            enableV3Signing = true
            enableV4Signing = false
        }
    }

    buildTypes {
        getByName("debug") {
            buildConfigField("String", "COMM_CA_CERTIFICATES", "\"${debugCommCa.field}\"")
            buildConfigField("String", "COMM_DENIED_KEYS", "\"${commDeniedKeys.joinToString(";")}\"")
        }
        getByName("release") {
            buildConfigField("String", "COMM_CA_CERTIFICATES", "\"${releaseCommCa.field}\"")
            buildConfigField("String", "COMM_DENIED_KEYS", "\"${commDeniedKeys.joinToString(";")}\"")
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

val releaseSchemeProblems = android.signingConfigs.getByName("release").let { config ->
    buildList {
        if (config.enableV2Signing != true) add("release signing must enable APK Signature Scheme v2")
        if (config.enableV3Signing != true) add("release signing must enable APK Signature Scheme v3")
    }
}
val releaseProblems = releaseSigningProblems + trustProblems + commCaProblems + releaseSchemeProblems
val verifyReleaseConfiguration by tasks.registering {
    description = "Fails a release build when production signing, the update trust anchors or the Communication CA are missing."
    doLast {
        if (releaseProblems.isNotEmpty()) {
            throw GradleException("Release build refused:\n  - " + releaseProblems.joinToString("\n  - "))
        }
    }
}
tasks.matching { it.name == "packageRelease" || it.name == "assembleRelease" || it.name == "bundleRelease" }
    .configureEach { dependsOn(verifyReleaseConfiguration) }

// After packaging, verify the release APK itself with AGP's own apksig library: a release build that is not
// verified with both v2 and v3 fails here, whatever the DSL or a future AGP default says.
androidComponents {
    onVariants(selector().withBuildType("release")) { variant ->
        val apkFolder = variant.artifacts.get(SingleArtifact.APK)
        val loader = variant.artifacts.getBuiltArtifactsLoader()
        val verifyApkSignatures = tasks.register("verify${variant.name.replaceFirstChar(Char::titlecase)}ApkSignatures") {
            description = "Fails unless every ${variant.name} APK verifies with APK Signature Scheme v2 and v3."
            inputs.files(apkFolder)
            doLast {
                val apks = loader.load(apkFolder.get())?.elements?.map { File(it.outputFile) }.orEmpty()
                if (apks.isEmpty()) throw GradleException("No ${variant.name} APK was produced to verify")
                for (apk in apks) {
                    val result = ApkVerifier.Builder(apk).build().verify()
                    val missing = buildList {
                        if (!result.isVerified) add("verification")
                        if (!result.isVerifiedUsingV2Scheme) add("v2")
                        if (!result.isVerifiedUsingV3Scheme) add("v3")
                    }
                    if (missing.isNotEmpty()) {
                        val errors = result.errors.joinToString { it.toString() }
                        throw GradleException("${apk.name} failed APK signature checks: ${missing.joinToString()}" +
                            if (errors.isEmpty()) "" else " (errors: $errors)")
                    }
                    logger.lifecycle("${apk.name}: APK Signature Scheme v2 and v3 verified")
                }
            }
        }
        tasks.matching { it.name == "assemble${variant.name.replaceFirstChar(Char::titlecase)}" }
            .configureEach { dependsOn(verifyApkSignatures) }
    }
}

dependencies {
    // Background update checks (owner-approved for 1.4.0). WorkManager persists its own schedule internally.
    implementation("androidx.work:work-runtime:2.12.0")

    // Test-only: JUnit runner and the reference org.json implementation (android.jar only has stubs).
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
