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
        versionCode = 2
        versionName = "1.0.0"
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
