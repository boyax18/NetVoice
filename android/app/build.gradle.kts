plugins {
    id("com.android.application")
}

android {
    namespace = "com.netvoice.app"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.netvoice.app"
        minSdk = 26
        targetSdk = 37
        versionCode = 5
        versionName = "1.2.0"
    }

    buildTypes {
        getByName("release") {
            // Local demonstration build: signed with the machine's debug key so it installs as an in-place
            // update over the debug build (same signature) without creating or storing a release keystore.
            // Not suitable for store distribution. Code shrinking is off to keep behavior identical to tested builds.
            signingConfig = signingConfigs.getByName("debug")
            isMinifyEnabled = false
        }
    }

    testOptions {
        // android.util.Log etc. return defaults in JVM unit tests instead of throwing.
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    // Test-only: JUnit runner and the reference org.json implementation (android.jar only has stubs).
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
