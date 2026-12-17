plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val buildNumber = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

android {
    namespace = "com.poodingcake.lotteschedule"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.poodingcake.lotteschedule"
        minSdk = 26
        targetSdk = 34
        versionCode = buildNumber
        versionName = "1.0.$buildNumber"
    }

    // 개인용 앱: 업데이트 설치가 되도록 항상 같은 키로 서명한다 (키는 첫 빌드 때 GitHub이 생성).
    signingConfigs {
        create("release") {
            storeFile = file("lotte.keystore")
            storePassword = "lotte-schedule"
            keyAlias = "lotte"
            keyPassword = "lotte-schedule"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("com.google.code.gson:gson:2.11.0")
    testImplementation("junit:junit:4.13.2")
}
