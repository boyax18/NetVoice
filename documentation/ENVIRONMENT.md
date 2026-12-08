# Environment and compatibility

## Owner-supplied verification

The project owner reported Windows 11 26H2; Python 3.13.7; Git 2.52.0; OpenJDK 25.0.4.1; Android Studio 2026.2.3.6; SDK platform android-37.0; Build-Tools 36.0.0; ADB 37.0.3; Wireshark/TShark 4.6.8; and Npcap 1.88. The owner also reported successful wireless ADB pairing/connectivity and successful Wi-Fi packet capture (541 packets in 30 seconds).

Owner-reported device: Samsung Galaxy A17 (SM-A176B), Android 17/API 37, wireless ADB endpoint `192.168.100.64:34621`; laptop Wi-Fi `192.168.100.46`. These addresses and the ADB endpoint are transient.

## Agent revalidation

Read-only inspection in the development session confirmed:

- Workspace: `C:\Users\ronal\Documents\NetVoice`; initially empty.
- Python: 3.13.7 at `C:\Users\ronal\AppData\Local\Programs\Python\Python313\python.exe`.
- Git: 2.52.0.windows.1.
- Java: OpenJDK 25.0.4.1 at Android Studio's bundled JBR. `JAVA_HOME` is persisted for the user, although it was not present in the initial process environment.
- SDK root: `C:\Users\ronal\AppData\Local\Android\Sdk`, available through persisted user `ANDROID_HOME`.
- `platforms\android-37.0\source.properties`: `Pkg.Revision=2`, `AndroidVersion.ApiLevel=37.0`, and `android.jar` exists.
- `build-tools\36.0.0\source.properties`: `Pkg.Revision=36.0.0`.
- ADB 37.0.3 reports `192.168.100.64:34621` as connected, model `SM_A176B`; `adb shell` reports phone Wi-Fi `192.168.100.64/24`.
- Active laptop Wi-Fi address: `192.168.100.46`; TShark 4.6.8 is installed.
- ADB, SDK manager, Java, and TShark are installed at their explicit paths. Their executables were not initially available on this process's `PATH`; relevant Android/Java/Wireshark paths exist in the persisted user `PATH`. No global environment settings were changed.

## Selected Android toolchain

| Component | Selected version/configuration | Compatibility evidence |
|---|---|---|
| Android Gradle Plugin | 9.1.1 | Official AGP 9.1 compatibility notes state API 37 support, Gradle 9.3.1 minimum/default, Build-Tools 36.0.0 minimum/default, JDK 17 minimum, and KGP 2.2.10 minimum. |
| Gradle Wrapper | 9.3.1 | Meets AGP 9.1's documented minimum. Gradle 9.3.1 compatibility matrix explicitly supports Java 25 for running Gradle. |
| Kotlin | AGP built-in Kotlin, KGP runtime minimum 2.2.10 | AGP 9 enables built-in Kotlin and documents its runtime dependency on KGP 2.2.10. The incompatible separate `org.jetbrains.kotlin.android` plugin is not applied. |
| Java runtime | Existing OpenJDK 25.0.4.1 | Supported by Gradle 9.3.1; no extra JDK is needed. |
| Compile SDK / target SDK | 37 / 37 | The installed platform metadata confirms API 37.0; AGP 9.1.1 supports API 37. |
| Minimum SDK | 26 | Deliberate app baseline; does not require installing an additional SDK platform to compile against SDK 37. |
| Build-Tools | 36.0.0 | Already installed and is AGP 9.1's documented default/minimum. |

No additional Android SDK component or JDK was required or installed. Gradle distributions and build dependencies are project build prerequisites fetched by the wrapper/build, not global tool installations.

## Official compatibility references

- [Android Gradle Plugin 9.1 release notes](https://developer.android.com/build/releases/agp-9-1-0-release-notes)
- [Android Gradle Plugin 9.0 built-in Kotlin and runtime KGP notes](https://developer.android.com/build/releases/agp-9-0-0-release-notes)
- [Gradle 9.3.1 compatibility matrix](https://docs.gradle.org/9.3.1/userguide/compatibility.html)

## Device and network caveats

Recheck the ADB serial and Wi-Fi addresses immediately before any deployment. Use an explicit `adb -s <serial>` selector. Do not uninstall or clear application data. One physical phone has been verified; a second physical phone is needed for subsequent two-phone end-to-end testing.
