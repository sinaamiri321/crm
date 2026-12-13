plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// مقدار از -Pname=... یا متغیر محیطی خوانده می‌شود، وگرنه پیش‌فرض
fun setting(name: String, default: String): String =
    (project.findProperty(name) as String?)?.takeIf { it.isNotBlank() }
        ?: System.getenv(name)?.takeIf { it.isNotBlank() }
        ?: default

val apiBaseUrl = setting("API_BASE_URL", "https://crm-chat-4821.enzonic.dev/").trimEnd('/') + "/"
// کلید عمومی RSA بازار (تستی). کلید عمومی است و راز نیست؛ برای انتشار نهایی از پنل بازار جایگزین کنید.
val bazaarRsaKey = setting(
    "BAZAAR_RSA_KEY",
    "MIHNMA0GCSqGSIb3DQEBAQUAA4G7ADCBtwKBrwC0l4oRF1ylw7U/L9dMlUBGWvlrjHS7Arw0H9POimUUpTr/e2ukH7+sya3/3hJ6Nqtmy35yMaJyFXgfCyQTxovNVos6BcU/lc9Nv8G6g1wGiPgO6BxtBFG0RvBScO5aK3FgAy2dN9aEjZCOwUqtdocurtaBLzdkHEPESjfzDJV7gNe0frrywEmbAgRy4mff58uHlC51h552ELdQog5eoxKUTPsFaopZpFMq2PGVrJUCAwEAAQ=="
)
val bazaarDynamicKey = setting("BAZAAR_DYNAMIC_KEY", "-NV1ZoUy1rdE9tWR9k33HfjjEezYd64zos5QJm5lg74")

val keystoreFile = rootProject.file(setting("KEYSTORE_FILE", "release-key.jks"))
val hasKeystore = keystoreFile.exists()

android {
    namespace = "com.crm.messenger"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.crm.messenger"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
        buildConfigField("String", "API_BASE_URL", "\"$apiBaseUrl\"")
        buildConfigField("String", "BAZAAR_RSA_KEY", "\"$bazaarRsaKey\"")
        buildConfigField("String", "BAZAAR_DYNAMIC_KEY", "\"$bazaarDynamicKey\"")
    }
    signingConfigs {
        if (hasKeystore) {
            create("release") {
                storeFile = keystoreFile
                storePassword = setting("KEYSTORE_PASSWORD", "crmtest123")
                keyAlias = setting("KEY_ALIAS", "crm-test")
                keyPassword = setting("KEY_PASSWORD", setting("KEYSTORE_PASSWORD", "crmtest123"))
            }
        }
    }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
            // اگر keystore نبود، با کلید دیباگ امضا می‌شود تا بیلد نشکند (برای بازار کافی نیست)
            signingConfig = signingConfigs.getByName(if (hasKeystore) "release" else "debug")
        }
    }
    buildFeatures { buildConfig = true }
    lint { abortOnError = false; checkReleaseBuilds = false }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    // پرداخت درون‌برنامه‌ای کافه‌بازار (از JitPack)
    implementation("com.github.cafebazaar.Poolakey:poolakey:2.2.0")
}
