plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
@@PLUGIN_PLUGINS@@}

android {
    namespace = "dev.plugtest.plugin"
    compileSdk = 34

    defaultConfig {
        minSdk = 26
        consumerProguardFiles("consumer-rules.pro")
@@PLUGIN_DEFAULT_CONFIG@@    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
        javaParameters = true
    }
@@PLUGIN_ANDROID@@}

tasks.withType<JavaCompile>().configureEach {
    options.compilerArgs.add("-parameters")
}

dependencies {
@@PLUGIN_DEPS@@}
@@PLUGIN_TAIL@@