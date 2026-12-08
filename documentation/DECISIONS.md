# Technical decisions

## ENV-03

| Decision | Rationale |
|---|---|
| Initialize an independent Git repository at the NetVoice workspace root | Explicitly authorized; prevents staging or committing the unrelated parent repository's existing personal changes. No remote is configured. |
| Use AGP 9.1.1 with Gradle Wrapper 9.3.1 | AGP 9.1.1 officially supports API 37 and requires Gradle 9.3.1 or newer. This stable pairing supports the installed SDK while avoiding unnecessary SDK installs. |
| Use existing Java 25.0.4.1 | Gradle 9.3.1 explicitly supports Java 25 as a runtime. No JDK downgrade or extra JDK is needed. |
| Use AGP built-in Kotlin (KGP runtime minimum 2.2.10) | AGP 9 enables built-in Kotlin and carries its Kotlin Gradle plugin runtime dependency. Applying the separate Kotlin Android plugin is incompatible with AGP 9's new DSL and unnecessary. |
| Compile and target API 37; minimum API 26 | Use the installed, metadata-verified API 37 platform and the connected API 37 device; retain a practical lower app baseline without needing more SDK packages. |
| Keep the starter activity platform-native and dependency-free | ENV-03 requires only a launchable name display. No UI, networking, or audio framework is needed. |
| Keep the Python entry point inert | Provide a successful executable foundation without implementing TCP or UDP services before authorization. |

## Scope boundary

The current task ends at ENV-03. TCP/UDP protocol design belongs to ENV-04; networking, audio, monitoring, and the full interface are not implemented here.
