plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.plugtest.harness"
    compileSdk = 34

    defaultConfig {
        applicationId = "@@APP_ID@@"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"
@@HARNESS_DEFAULT_CONFIG@@    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation(project(":plugin"))
@@HARNESS_DEPS@@}
