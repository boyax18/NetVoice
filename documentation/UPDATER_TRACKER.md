# NetVoice 1.4.0 updater tracker (UPD-01 … UPD-13)

This tracker is separate from the original 32-task `IMPLEMENTATION_TRACKER.md`, whose denominator and history are unchanged. The fixed denominator here is **13**. Implementation, automated verification and physical verification are reported separately; source files existing is not counted as proof.

Evidence labels: **[auto]** automated tests (JVM, Python, simulated or disposable keys), **[emulator]** an Android virtual device, **[1-phone]** one physical phone, **[N-phone]** several physical phones, **[owner]** owner-supplied, **[agent]** checked by the agent on this laptop.

Last updated 2026-12-15. **Task 1 (NetVoice 1.4.0) was accepted by the owner under the revised acceptance criteria** (section below). 1.4.0 (versionCode 11) is published as the latest GitHub release, the website is live, and mandatory CI and public release validation passed. Physical automatic-update testing remains deferred, and end-to-end automatic update delivery through the live GitHub release has not been demonstrated on a physical phone.

| ID | Task | Implementation | Automated verification | Physical verification |
|---|---|---|---|---|
| UPD-01 | Repository inspection and recovery | **Complete.** 13 recovered files preserved (hashed backup) and reviewed; Git state verified; recovered defects fixed (see below) | **Verified [auto]:** baseline revalidated at `2b09082`: 91 Python, 32 Android JVM tests | n/a |
| UPD-02 | Production signing integration | **Complete.** Gradle signs release builds only from the owner's keystore via the release tool, and refuses without it (no debug fallback). Release signing explicitly enables APK Signature Scheme v2 and v3 (v1 and v4 off); a configuration guard and a post-package apksig check refuse any release APK without both. The APK certificate fingerprint and public certificate are in `release/trust/`. The metadata public key (P-256, key id `d1e4547f…8b0c`) was exported by the owner's first `build` run and is committed. `*.p12`/`*.jks`/key files are ignored. **Done:** production build with the corrected configuration (2026-12-15) | **Verified [auto]+[agent]:** all three production APKs verify with v2 and v3, one signer `c7f55711…903c` (RSA 3072), and embed the trusted metadata key id and certificate. An unsigned `assembleRelease` is refused. Disposable-key Gradle release builds verify with v2 and v3; disabling v3 is refused by the configuration guard, and with that guard removed the post-package check fails. The certificate file hashes to the trusted fingerprint; the exported metadata key is a P-256 SubjectPublicKeyInfo whose SHA-256 is its key id. **[owner]+[agent]:** the first production build was signed by `c7f55711…903c` (RSA 3072) but with v2 only | **Verified [owner][1-phone]:** the public production-signed `netvoice.apk` was downloaded and installed on a classmate's physical Android phone (model and Android version not recorded) |
| UPD-03 | GitHub release artifacts | **Complete.** `prepare_release.py` produces `netvoice.apk`, `version.json`, `version.json.sig`, `SHA256SUMS.txt`, `RELEASE_NOTES.md` for the 1.4.0 plan (test 9 and 10, stable 11). Production artifacts prepared by the owner on 2026-12-15: stable 1.4.0 in `release/` (committed; APK SHA-256 `8547943a…e123`, 2,281,866 bytes) and test builds in `release/update-test/` (ignored by Git). **Published by the owner** as `v1.4.0` (Latest) on 2026-12-15T09:52:14Z; the published asset digests equal the committed checksums [agent]. The update-test prerelease was not published | **Verified [auto]+[agent]:** independently re-verified all three: `sha256sum -c`, metadata signature with OpenSSL against the committed public key, `apksigner`, `aapt2`, the release tool's `verify`, and the app's own `UpdateChecker` with the committed trust anchors (scratch JVM test); tampered metadata and APK rejected. Earlier throwaway-key tests and golden fixture still pass | n/a until published |
| UPD-04 | Automatic update checking | **Complete.** App start, the connection screen (before connecting), Check for Updates, and periodic background checks. Numeric versionCode; independent of the NetVoice server; validated internet network per request | **Verified [auto]+[emulator]:** JVM network and policy tests; Android's shared checker detected a signed update over loopback TLS and reported up to date at the same version. Startup and WorkManager timing were outside the emulator test | Deferred |
| UPD-05 | Background update notifications | **Complete.** WorkManager 2.12.0 unique periodic work (15 min, network constraint, exponential back-off), separate `netvoice_updates` channel, Update Now / Remind Me Later, Android 13+ permission prompt once, user toggle | **Verified [auto]:** `UpdateSchedulerTest`, `UpdateNotificationPolicyTest`, `BackgroundListeningCompatibilityTest`. WorkManager scheduling on a real device is not automatable here | Pending |
| UPD-06 | Secure APK downloading and verification | **Complete.** HTTPS with normal TLS validation, approved GitHub hops only, progress, cancellation, size limits, private storage, `.part` cleanup; signature, key, SHA-256, package, signer (and lineage), versionCode and minSdk checks | **Verified [auto]+[emulator]:** JVM downloader/signature tests and Android HTTPS fixture download. Tampered metadata and APK rejected; valid archive inspected and verified with Android's package manager | Deferred |
| UPD-07 | In-app update installation | **Complete.** PackageInstaller session with user action required, install-permission flow, result receiver, duplicate-attempt guard, installed-version reconciliation, cleanup; voice-session gate and confirmation | **Verified [auto]+[emulator]:** JVM voice gate and outcome tests. Android 17 required user confirmation, installed versionCode 10 over 9, and retained the saved username and server address | Deferred |
| UPD-08 | Update UI/UX | **Complete.** Settings › Application Updates panel, connection-screen entry, lobby banner, dialogs and failure/permission/offline states | **Verified [auto] for state mapping:** `UpdateStateTest` (every phase has a summary). Compiles; lint 0 errors. Not visually reviewed on a phone | Pending |
| UPD-09 | Local release preparation and GitHub validation | **Complete.** Release tooling, stable assets, mandatory CI and owner procedure are ready. The hosted emulator runs separately as a diagnostic. Pages deployment is manual and release validation is read-only | **Verified [auto]+[emulator]+[agent]:** both mandatory jobs passed on the publication commit `478c0c1` (run `49500426547`), and the read-only "Validate published release" run `49513704908` passed. The owner accepted the native Windows emulator run as the emulator evidence. The separate hosted emulator diagnostic still fails (`49500426644`: `INSTRUMENTATION_ABORTED: System has crashed` before installer confirmation); it is not a release gate | n/a |
| UPD-10 | GitHub Pages download website | **Complete.** Static site and printable sheet ready under `website/`; owner deployment procedure in `RELEASE.md` | **Verified [auto]+[agent]:** local content, CSP, reference and JavaScript checks passed; Edge rendering checks passed. Deployed by the owner (run `49510632553` success); `https://boyax18.github.io/NetVoice/` returned 200 on 2026-12-15 | Download from the public release succeeded on a classmate's phone [owner][1-phone] |
| UPD-11 | Permanent QR code | **Complete.** `release/qr/netvoice-qr.{png,svg,txt}`, website copies, printable sheet | **Verified [auto]:** zxing-cpp 3.2.2 decoded the release and website PNGs and rasterized SVGs to exactly `https://boyax18.github.io/NetVoice/`. The destination is live (200) [agent] | Printed scan deferred |
| UPD-12 | Security and regression testing | **Complete.** Release compatibility and emulator regressions added | **Verified [auto]:** 91 Python server, 40 release-tool/QR/website and 101 Android JVM tests. The release suite verifies real v2/v3 APKs with disposable keys and rejects APKs missing either required scheme. See `TEST_REPORT.md` | LAN-without-internet check deferred (UPD-13) |
| UPD-13 | Physical Android verification | **Partially performed.** Public download and installation on one physical phone [owner]. Physical automatic-update checks deferred by the owner; both production test builds remain under `release/update-test/` | n/a | **Partially verified [owner][1-phone]:** checklist item 13 (public download and installation). Items 1–12 not performed |

## Progress

| Measure | Result |
|---|---|
| Implementation | **12/13 (92.3%)** complete. UPD-13 (a verification task) partially performed |
| Automated verification | **12/13 (92.3%)** verified (UPD-01 … UPD-12). UPD-13 is physical |
| Physical verification | **1/13 (7.7%)** verified (UPD-02: production-signed install [owner][1-phone]); **1/13** partially verified (UPD-13); physical automatic-update testing deferred |
| Manual preparation (owner) | **4/5 (80%)**. GitHub CLI authentication, signing keys, backups and a physical production installation complete. Physical update verification deferred |
| Release readiness | **Released.** 1.4.0 is the latest GitHub release; website and QR destination are live; public validation passed |

## Task 1 acceptance (2026-12-15)

The owner accepted NetVoice 1.4.0 under the revised acceptance criteria: mandatory CI and the native Windows emulator update test replace the hosted emulator as the release gate, and physical update testing is deferred.

| Accepted on this evidence | Source |
|---|---|
| 1.4.0 published; production APK v2+v3 signatures and signed metadata verified | [agent] `gh release view`, `prepare_release.py verify` |
| 232 local regression tests (91 server, 101 Android JVM, 40 release tooling and website) | [agent] rerun at `478c0c1` |
| Mandatory GitHub CI, Pages deployment and public release validation | [agent] runs `49500426547`, `49510632553`, `49513704908` |
| Public download and installation on a classmate's physical phone | [owner] |
| Automatic update installation (9 → 10, confirmation, settings kept) on the native Windows emulator with an isolated signed HTTPS feed | [emulator], `TEST_REPORT.md` |

Not passed and not claimed: the hosted emulator diagnostic (Android crashed before installer confirmation), physical automatic-update testing (deferred), and end-to-end automatic update delivery from the live GitHub release to a physical phone (not yet demonstrated; it needs a newer published version). The 1.4.0 functionality and security requirements are preserved unchanged by NetVoice 1.5.0 work (`ENCRYPTION_TRACKER.md`).

**Effect of 1.5.0 on the updater.** The update path is unchanged: same signing key, same metadata key, same feed, versionCode 12 above 11. 1.5.0 will therefore update 1.4.0 in place and keep its settings. One difference matters for publication: a 1.4.0 phone that installs 1.5.0 before the school server runs 1.5.0 shows "Incompatible server version" and cannot talk. That is why 1.5.0 is published only after the server cutover (`DEPLOYMENT.md` §5, `RELEASE.md`). The first 1.4.0 → 1.5.0 update on a physical phone would also be the first end-to-end demonstration of delivery through the live GitHub release (UPD-13).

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

The owner deferred the physical checks. The final live website and release check awaits publication.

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
| 13 | After owner publication: website, QR destination, `releases/latest/download/netvoice.apk`, real stable update path | **Partially passed:** website and `latest` redirect live [agent]; public download and installation on a classmate's phone [owner]. Real stable update path not demonstrated (no newer release yet) |
