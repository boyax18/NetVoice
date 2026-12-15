# NetVoice 1.4.0 updater tracker (UPD-01 … UPD-13)

This tracker is separate from the original 32-task `IMPLEMENTATION_TRACKER.md`, whose denominator and history are unchanged. The fixed denominator here is **13**. Implementation, automated verification and physical verification are reported separately; source files existing is not counted as proof.

Evidence labels: **[auto]** automated tests (JVM, Python, simulated or throwaway keys), **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

Last updated 2026-12-15. Application 1.4.0 (versionCode 11) and the two update-test builds (9, 10) were built and signed with the production keys by the owner on 2026-12-15 (second run, after the v3 correction described under "Release-signing defect" below). Stable artifacts are committed in `release/`; nothing is published.

| ID | Task | Implementation | Automated verification | Physical verification |
|---|---|---|---|---|
| UPD-01 | Repository inspection and recovery | **Complete.** 13 recovered files preserved (hashed backup) and reviewed; Git state verified; recovered defects fixed (see below) | **Verified [auto]:** baseline revalidated at `2b09082`: 91 Python, 32 Android JVM tests | n/a |
| UPD-02 | Production signing integration | **Complete.** Gradle signs release builds only from the owner's keystore via the release tool, and refuses without it (no debug fallback). Release signing explicitly enables APK Signature Scheme v2 and v3 (v1 and v4 off); a configuration guard and a post-package apksig check refuse any release APK without both. The APK certificate fingerprint and public certificate are in `release/trust/`. The metadata public key (P-256, key id `d1e4547f…8b0c`) was exported by the owner's first `build` run and is committed. `*.p12`/`*.jks`/key files are ignored. **Done:** production build with the corrected configuration (2026-12-15) | **Verified [auto]+[agent]:** all three production APKs verify with v2 and v3, one signer `c7f55711…903c` (RSA 3072), and embed the trusted metadata key id and certificate. An unsigned `assembleRelease` is refused. Disposable-key Gradle release builds verify with v2 and v3; disabling v3 is refused by the configuration guard, and with that guard removed the post-package check fails. The certificate file hashes to the trusted fingerprint; the exported metadata key is a P-256 SubjectPublicKeyInfo whose SHA-256 is its key id. **[owner]+[agent]:** the first production build was signed by `c7f55711…903c` (RSA 3072) but with v2 only | Pending: install of a production-signed build (Manual Task 4) |
| UPD-03 | GitHub release artifacts | **Complete.** `prepare_release.py` produces `netvoice.apk`, `version.json`, `version.json.sig`, `SHA256SUMS.txt`, `RELEASE_NOTES.md` for the 1.4.0 plan (test 9 and 10, stable 11). Production artifacts prepared by the owner on 2026-12-15: stable 1.4.0 in `release/` (committed; APK SHA-256 `8547943a…e123`, 2,281,866 bytes) and test builds in `release/update-test/` (ignored by Git). Not published | **Verified [auto]+[agent]:** independently re-verified all three: `sha256sum -c`, metadata signature with OpenSSL against the committed public key, `apksigner`, `aapt2`, the release tool's `verify`, and the app's own `UpdateChecker` with the committed trust anchors (scratch JVM test); tampered metadata and APK rejected. Earlier throwaway-key tests and golden fixture still pass | n/a until published |
| UPD-04 | Automatic update checking | **Complete.** App start, the connection screen (before connecting), Check for Updates, and periodic background checks. Numeric versionCode; independent of the NetVoice server; validated internet network per request | **Verified [auto]:** `UpdateCheckerTest`, `UpdateHttpTest`, `VersionMetadataTest`, `UrlPolicyTest`, `UpdateConcurrencyTest` (offline, timeouts, 403/429 rate limits, 5xx, missing assets, bad metadata, duplicate requests, channel isolation) | Pending |
| UPD-05 | Background update notifications | **Complete.** WorkManager 2.12.0 unique periodic work (15 min, network constraint, exponential back-off), separate `netvoice_updates` channel, Update Now / Remind Me Later, Android 13+ permission prompt once, user toggle | **Verified [auto]:** `UpdateSchedulerTest`, `UpdateNotificationPolicyTest`, `BackgroundListeningCompatibilityTest`. WorkManager scheduling on a real device is not automatable here | Pending |
| UPD-06 | Secure APK downloading and verification | **Complete.** HTTPS with normal TLS validation, approved GitHub hops only, progress, cancellation, size limits, private storage, `.part` cleanup; signature, key, SHA-256, package, signer (and lineage), versionCode and minSdk checks | **Verified [auto]:** `ApkDownloaderTest`, `ApkVerifierTest`, `TrustAndSignatureTest`, `ReleaseToolFixtureTest` | Pending |
| UPD-07 | In-app update installation | **Complete.** PackageInstaller session with user action required, install-permission flow, result receiver, duplicate-attempt guard, installed-version reconciliation, cleanup; voice-session gate and confirmation | **Verified [auto] within JVM limits:** `ActiveVoiceSessionProtectionTest`, `UpdateStateTest` (outcomes incl. denial and abort). PackageInstaller itself needs a device | Pending |
| UPD-08 | Update UI/UX | **Complete.** Settings › Application Updates panel, connection-screen entry, lobby banner, dialogs and failure/permission/offline states | **Verified [auto] for state mapping:** `UpdateStateTest` (every phase has a summary). Compiles; lint 0 errors. Not visually reviewed on a phone | Pending |
| UPD-09 | Local release preparation and GitHub validation | **Complete.** `prepare_release.py` (`check`, `keys`, `build`, `verify`), plan and notes; a disposable-key signing self-test (`check --signing-selftest`) that `build` runs before asking for passwords; workflows `ci.yml`, `pages.yml` (manual), `release-validation.yml` (read-only), SHA-pinned, least privilege; owner steps in `RELEASE.md` | **Partially verified [auto]:** 39 release-tool tests; the owner's production `build` ran end to end (all three targets); `check` and `check --signing-selftest` pass; password commands refuse without a console. The workflows parse and pins were resolved through the GitHub API, but they have not run (nothing is pushed) | n/a |
| UPD-10 | GitHub Pages download website | **Complete.** `website/` (purpose, developer, latest stable only, no-release state, download, features, requirements, install, notes, security, repository link, printable sheet) | **Verified [auto]+[agent]:** content/CSP/reference tests; rendered in headless Edge at 360, 412 and 1280 px and A4. The live GitHub API returned 404 and the page showed the no-release state. Not deployed | Pending: owner publishes, then live check |
| UPD-11 | Permanent QR code | **Complete.** `release/qr/netvoice-qr.{png,svg,txt}`, website copies, printable sheet | **Verified [auto]:** decoded by zxing-cpp 3.2.2 to exactly `https://boyax18.github.io/NetVoice/` (PNG and SVG); encoder matches ISO/IEC 18004 reference values | Pending: scan a printed copy after publication |
| UPD-12 | Security and regression testing | **Complete** (tests written) | **Verified [auto]:** 91 Python server, 39 release-tool/QR/website (including APK Signature Scheme v2/v3 tests on real signed APKs), 101 Android JVM tests pass; lint 0 errors; secret scan of all files to be committed and of the APK found no keys or passwords | LAN-without-internet check pending (UPD-13) |
| UPD-13 | Physical Android verification | **Not started.** Production test builds are ready (`release/update-test/`); needs a phone, the pushed commits and the owner's `update-test` prerelease | n/a | **Not started** |

## Progress

| Measure | Result |
|---|---|
| Implementation | **12/13** complete (UPD-13 not started: needs phones and the owner's prerelease) |
| Automated verification | **10/13** verified (UPD-01, 02, 03, 04, 05, 06, 07, 08, 11, 12; UPD-07 and UPD-08 within JVM limits), **2/13** partially (UPD-09: workflows not run until pushed; UPD-10: live site not published), UPD-13 not applicable |
| Physical verification | **0/13** |
| Manual preparation (owner) | **3/5**: 1 GitHub CLI authentication, 2 signing keys, 3 backups done; 4 install of the production-signed APK and 5 physical update verification pending |
| Release readiness | **Artifacts ready, release not approved**: production-signed and verified artifacts exist locally; publication should wait for the UPD-13 physical update test. Nothing is pushed or published |

UPD-10 counts as partially verified because its live check depends on publication.

## Recovered-implementation defects fixed during UPD-01/UPD-12

- `consumeAutoInstall` cleared the "install after download" flag while the download was still running, so Update Now never continued into installation.
- Returning to Settings after a failed or denied install did not re-offer the verified file; duplicate install requests during download or verification were not ignored.
- A disconnected user was navigated out of Settings by connection-state rendering.
- Stable metadata accepted prerelease version names; the P-256 key check accepted other 256-bit curves' encodings.
- GitHub rate limits had no back-off for automatic checks.
- PackageInstaller sessions did not explicitly require user action on API 31+.
- Background notifications ignored a disabled update channel.
- Phones with the debug-signed 1.3.0 would download an update Android must reject; they now get "Reinstall from the website" before downloading.
- The background worker read WorkManager's satisfying network on API 26–27, where it is only defined from API 28 (lint `NewApi`).

## Release-signing defect found by the owner's first production build (UPD-02)

- **Symptom [owner]:** `apksigner verify` on the production build reported Verifies, v2 true, **v3 false**, signer `c7f55711…903c`, RSA 3072. The release tool correctly refused it, and no release artifact was kept.
- **Root cause:** in AGP 9.1.1 an unset `enableV3Signing` means *off* (confirmed in the plugin's `SigningConfigImpl`). The release signing configuration left it unset. 1.3.0 had v3 only because it was re-signed by hand with `apksigner`, whose defaults include v3. Earlier automated tests never ran a Gradle release build with a key, so the gap went unnoticed.
- **Fix:** v2 and v3 enabled explicitly (v1 and v4 off), plus two Gradle guards: a configuration check before the build and an apksig check of the packaged APK. A disposable-key Gradle self-test runs before the owner's passwords are requested, and in CI. Release-tool regression tests now sign real APKs with v2+v3, v2 only and v3 only. The trusted keys, the exported metadata key and the release tool's v2+v3 requirement are unchanged (D-UPD-16).

## UPD-13 physical checklist

Record device model, Android version, network (Wi-Fi with internet, LAN-only Wi-Fi, mobile data) and the time of each step. Label results [1-phone] or [N-phone].

| # | Check | Result |
|---|---|---|
| 1 | Uninstall 1.3.0; install 1.4.0-test.1 (production-signed) | Pending |
| 2 | Settings › Application Updates shows installed 1.4.0-test.1, test-channel note | Pending |
| 3 | Manual check without any NetVoice server connection finds 1.4.0-test.2 | Pending |
| 4 | Check over Wi-Fi with internet, and over mobile data with LAN-only Wi-Fi | Pending |
| 5 | Background notification appears (record the delay), Remind Me Later hides it, Update Now opens the flow | Pending |
| 6 | Download with progress; cancel and retry; signature and checksum verification shown | Pending |
| 7 | Install permission prompt; Android confirmation; deny once, then allow | Pending |
| 8 | Install blocked while holding PTT; confirmation while connected or in a private call | Pending |
| 9 | In-place install; installed version 1.4.0-test.2; username, server IP and options preserved | Pending |
| 10 | Group and private voice, invitations, Background Listening after the update | Pending (needs 2+ phones) |
| 11 | LAN voice with internet unavailable and mobile data off | Pending |
| 12 | Stable 1.4.0 installs in place over the test build | Pending |
| 13 | After owner publication: website, QR destination, `releases/latest/download/netvoice.apk`, real stable update path | Pending |
