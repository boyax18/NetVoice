# Releasing NetVoice (owner procedure)

Official releases are **prepared locally and published manually by the owner**. CI uses disposable signing
keys for tests and reads the committed production assets for verification. `pages.yml` deploys the website
when the owner starts it. `release-validation.yml` checks public assets after the owner publishes them.

| Item | Value |
| --- | --- |
| Official APK file name | `netvoice.apk` (lowercase) |
| Permanent APK link | https://github.com/boyax18/NetVoice/releases/latest/download/netvoice.apk |
| Permanent release page | https://github.com/boyax18/NetVoice/releases/latest |
| Permanent website / QR target | https://boyax18.github.io/NetVoice/ |
| Release assets | `netvoice.apk`, `version.json`, `version.json.sig`, `SHA256SUMS.txt`, `RELEASE_NOTES.md` |
| APK signing key | `C:\Users\ronal\.netvoice-signing\netvoice-release.jks`, alias `netvoice` (RSA 3072) |
| Metadata signing key | `C:\Users\ronal\.netvoice-signing\netvoice-metadata.p12`, alias `netvoice-metadata` (EC P-256) |
| Trusted APK certificate (SHA-256) | `c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c` |

The private keys and their passwords never enter the repository, a release, a log or a command line. Only public
material is committed, in `release/trust/`.

## How the app decides that an update is genuine

1. A stable app downloads `version.json` from `/releases/latest/download/` (GitHub never serves a draft or a
   prerelease there), follows redirects only on `github.com/boyax18/NetVoice/releases/…` and GitHub's release-asset
   host, and reads the release tag from the redirect.
2. It downloads `version.json.sig` **from that same tag** and verifies the ECDSA P-256 signature against the public
   key compiled into the app (`release/trust/metadata-public-keys.txt` → `BuildConfig`).
3. It checks the metadata: package `com.netvoice.app`, channel, a version name without a prerelease suffix on the
   stable channel, a higher `version_code`, `min_sdk` against the phone, a trusted signing certificate, and an
   `apk_url` that is this repository's version-specific `netvoice.apk`.
4. It downloads the APK over HTTPS (normal certificate validation), checks its size and SHA-256, and parses it with
   Android's package manager: same package, same version, signed by exactly the trusted certificate.
5. Android's own installer shows a confirmation; NetVoice cannot install silently.

## 1. Prepare the artifacts (owner, local)

Open **PowerShell or Command Prompt** (not Git Bash: password input needs a real console) in
`C:\Users\ronal\Documents\NetVoice`.

```powershell
python release\tools\prepare_release.py check --plan release\plans\1.4.0.json
python release\tools\prepare_release.py build --plan release\plans\1.4.0.json
```

`check` needs no passwords (`check --signing-selftest` also runs the signing self-test below). `build` first runs a
**signing self-test**: it builds the release variant with a disposable key (random password, deleted afterwards)
and stops unless the APK verifies with APK Signature Scheme **v2 and v3**. Only then does it ask, with hidden
input, for the APK keystore password, the APK key password (Enter if it is the same) and the metadata keystore
password. It then:

1. Confirms the APK keystore holds the trusted certificate. On the **first** run it exports the metadata **public**
   key to `release/trust/metadata-public-keys.txt` and `release/trust/netvoice-metadata-public-key.pem`. These
   two public files are compiled into the app and must be committed. (Done on 2026-12-15: key id
   `d1e4547f39862eef085a81d56639281cf7eff3c9d8594ba6a0cbeb9a35aa8b0c`; later runs only check it.)
2. Runs the Python server tests, the release-tool tests and the Android JVM tests.
3. For each target in the plan, builds with Gradle (`--no-daemon`; passwords go only to the Gradle and Java child
   processes through their environment). Gradle itself refuses a release signing configuration without v2 and v3
   and verifies the packaged APK with `apksig` (`verifyReleaseApkSignatures`). The tool then checks the APK with `apksigner` (v2 + v3, single trusted signer) and
   `aapt2` (package, versionCode, versionName, minSdk), writes and signs `version.json`, writes
   `RELEASE_NOTES.md` and `SHA256SUMS.txt`, re-verifies everything from disk, and scans the artifacts and the APK
   contents for the typed passwords and for any private-key material.

| Plan target | Version | versionCode | Channel / tag | Output (not published by the tool) |
| --- | --- | --- | --- | --- |
| `test-1` | 1.4.0-test.1 | 9 | test / `update-test` | `release\update-test\1.4.0-test.1\` (ignored by Git) |
| `test-2` | 1.4.0-test.2 | 10 | test / `update-test` | `release\update-test\1.4.0-test.2\` (ignored by Git) |
| `stable` | 1.4.0 | 11 | stable / `v1.4.0` | `release\` (committed) |

If a run stops after the passwords were entered (for example the 2026-12-15 run that found a v2-only APK), nothing
is published or committed. An APK that fails its signing checks is never copied to a release folder; any folder
left incomplete by a later failure is replaced by the next run. Fix the cause and run `build` again. The exported
metadata public key is kept and reused.

Each output folder also gets `release-report.txt` (local record; not a release asset). Re-check any folder without
passwords at any time:

```powershell
python release\tools\prepare_release.py verify release --channel stable --tag v1.4.0
python release\tools\prepare_release.py verify release\update-test\1.4.0-test.2 --channel test --tag update-test
```

**Prepared 2026-12-15** (second run, after the v3 correction): stable 1.4.0 (versionCode 11) in `release\`, APK
SHA-256 `8547943a080b52c77b51edfb3ecd350517bd597266ac4d0d84fdf583e461e123`, and both test builds in
`release\update-test\`. All three were re-verified independently (`TEST_REPORT.md`). Keep the `update-test` folder
until UPD-13 is done: it is not in Git, and rebuilding the test builds needs the passwords again.

The public trust files and stable artifacts were committed on 2026-12-15:
`release/trust/metadata-public-keys.txt`, `release/trust/netvoice-metadata-public-key.pem`, `release/netvoice.apk`,
`release/version.json`, `release/version.json.sig`, `release/SHA256SUMS.txt`, `release/RELEASE_NOTES.md`,
`release/release-report.txt`. `.gitattributes` keeps these byte-exact on Windows checkouts.

## 2. Physical update test with an isolated prerelease (UPD-13)

The owner deferred physical verification for 1.4.0. The checklist is retained in `UPDATER_TRACKER.md`.
The CI emulator job uses a private loopback HTTPS feed shaped like GitHub's release endpoint. It checks signed
update detection, downloads, tamper rejection, Android's installer confirmation and an in-place update with
saved settings. It uses a fresh Android 17 emulator, disposable keys and debug builds. It leaves the real
GitHub endpoint, startup and WorkManager timing, mobile data, LAN and voice behavior for separate verification.

The test builds use the `test` channel, which reads only the `update-test` prerelease. Stable phones never see it,
and GitHub never serves a prerelease at `/releases/latest`.

1. Push the local commits (section 4, step 1) so that the commit with the trust files exists on GitHub.
2. On the test phone, uninstall NetVoice 1.3.0 (debug-signed, see "Upgrading from 1.3.0"), then install test-1:
   `adb install release\update-test\1.4.0-test.1\netvoice.apk`. Set a username, server IP and options to check
   that they survive the update.
3. Publish **only** test-2 as the prerelease:

   ```powershell
   $d = "release\update-test\1.4.0-test.2"
   gh release create update-test --repo boyax18/NetVoice --target main --prerelease --latest=false `
     --title "NetVoice update test (not a stable release)" --notes-file "$d\RELEASE_NOTES.md" `
     "$d\netvoice.apk" "$d\version.json" "$d\version.json.sig" "$d\SHA256SUMS.txt" "$d\RELEASE_NOTES.md"
   ```

4. Optional: Actions → **Validate published release** → tag `update-test`, channel `test`.
5. On the phone, work through the checklist in `UPDATER_TRACKER.md` (UPD-13): manual check, check without a server
   connection, Wi-Fi internet and mobile data, background notification and its actions, download, verification,
   Android's confirmation, in-place install, preserved settings, then voice, invitations, Background Listening and
   offline LAN use on the updated app.
6. Remove the test prerelease afterwards: `gh release delete update-test --repo boyax18/NetVoice --cleanup-tag --yes`.
7. Move the test phone to stable by installing the stable `netvoice.apk` (versionCode 11 is above both test
   builds and uses the same key, so it installs in place).

## 3. Enable and deploy the website (owner)

1. GitHub → repository **Settings → Pages → Build and deployment → Source: GitHub Actions**.
2. **Actions → Deploy download website → Run workflow** (branch `main`).
3. Open https://boyax18.github.io/NetVoice/. The PNG and SVG QR files resolve to that address. Before a stable
   release exists the page says that no stable release has been published yet; afterwards it shows the latest
   stable version, its notes and the download button.

The website reads only `api.github.com/repos/boyax18/NetVoice/releases/latest` and accepts only a `vX.Y.Z` tag
with a `netvoice.apk` asset. Re-run the workflow only when the website itself changes; new releases appear
automatically.

## 4. Publish the stable release (owner)

```powershell
git log --oneline origin/main..main          # review what will be pushed
git push origin main
```

Wait for **CI** on the pushed commit, including **Android emulator updater and installer**. Run the local
artifact check before creating or pushing the stable tag. Tag the same commit that passed CI.

```powershell
python release\tools\prepare_release.py verify release --channel stable --tag v1.4.0
git tag -a v1.4.0 -m "NetVoice 1.4.0" main
git push origin v1.4.0
gh release create v1.4.0 --repo boyax18/NetVoice --verify-tag --draft --title "NetVoice 1.4.0" `
  --notes-file release\RELEASE_NOTES.md `
  release\netvoice.apk release\version.json release\version.json.sig release\SHA256SUMS.txt release\RELEASE_NOTES.md
```

Review the draft on GitHub (five assets, exact names), then publish it:

```powershell
gh release edit v1.4.0 --repo boyax18/NetVoice --draft=false --latest
```

After publishing the release and deploying Pages, run **Validate published release** with `tag=v1.4.0`,
`channel=stable`, and **Also verify the public download site and its QR files** enabled. The job checks that
GitHub's `latest` endpoint selects `v1.4.0`, downloads the five public assets through the permanent links,
verifies the APK and signed metadata, and compares the website and QR bytes to the repository copies.

Open the Pages URL and confirm that the browser displays 1.4.0, its release notes and the APK link. Decode the
deployed QR and confirm that it opens the same Pages URL. Record the live results in `TEST_REPORT.md`.

Never replace single assets of a published release. A changed APK needs a new version (higher versionCode),
new metadata and a new signature.

## Later releases

1. Increase `officialVersionCode` / `officialVersionName` in `android/app/build.gradle.kts`.
2. Add `release/notes/<version>.md` and a plan `release/plans/<version>.json` (copy `1.4.0.json`; a plan may
   contain only the stable target).
3. Run `check` and `build`, commit, then follow section 4 with the new tag.

## Upgrading from 1.3.0

NetVoice 1.3.0 and earlier were signed with the Android debug certificate
`60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167`. Android refuses to replace an app with one
signed by a different key, so each 1.3.0 phone needs a **one-time uninstall and install** from the website. The
uninstall removes the saved username, server address and options. From 1.4.0 onwards, updates install in place
and keep them. (Rotating from the debug key was rejected: the debug key is not a protected secret, so a lineage
from it would make it a permanent trusted signer. See `DECISIONS.md`, D-UPD-02.)

## Rollback and recovery

| Situation | Action |
| --- | --- |
| A published release is faulty | **Fix forward**: publish a corrected version with a higher versionCode. Android cannot downgrade an installed app in place, and the updater rejects older versions by design. |
| Stop a faulty release from spreading | `gh release edit vX.Y.Z --draft=true` (or delete it). `/releases/latest`, the website and update checks fall back to the previous stable release; phones already on the faulty version see "up to date" until a higher version is published. With no other stable release, the website shows its "no stable release" message and the app reports that none is published. |
| Faulty website | Revert the website change on `main`, push, and run **Deploy download website** again. |
| Local commits not wanted | Before pushing: `git reset --hard origin/main` discards them (destructive: check `git log origin/main..main` first). After pushing: `git revert <commit>`. |
| A test prerelease left behind | `gh release delete update-test --cleanup-tag --yes`. |
| Previous version needed for reference | `release/archive/1.3.0/` (debug-signed, superseded) and every GitHub release's own assets. |

## Signing key backup and recovery

Backups exist (owner-confirmed 2026-12-15). Keep them that way:

- Keep both files from `C:\Users\ronal\.netvoice-signing\` in at least two offline locations (for example an
  encrypted USB drive and a second encrypted drive), and the passwords in a password manager, never next to the
  files.
- To check backup copies without building anything, run (in PowerShell or Command Prompt; it prompts for the
  passwords with hidden input):
  `python release\tools\prepare_release.py keys --keystore <backup>\netvoice-release.jks --metadata-keystore <backup>\netvoice-metadata.p12`.
  It confirms that the copies hold the trusted APK certificate and the trusted metadata key. Alternatively,
  `keytool -list -v -keystore <backup>\netvoice-release.jks` must show the SHA-256 fingerprint in
  `release/trust/apk-signing-certificates.txt`.
- To restore, copy the files back to `C:\Users\ronal\.netvoice-signing\` (or pass `--keystore` /
  `--metadata-keystore` to `prepare_release.py`).

| Loss or compromise | Consequence and recovery |
| --- | --- |
| APK key lost, no backup | Installed copies can never be updated in place. A new key needs a new trusted fingerprint in `release/trust/`, and every phone must uninstall and reinstall. |
| APK key compromised | Generate a new key and publish an update signed with **key rotation** (APK Signature Scheme v3.1 lineage from the old key, `apksigner rotate`), and add the new fingerprint; then stop using the old key. Requires a separate, reviewed change. |
| Metadata key lost | Automatic updates stop (the app cannot verify new metadata). Add a new P-256 public key to `release/trust/metadata-public-keys.txt` and publish the next version; users install it manually from the website (same APK key, so it installs in place and keeps settings). Automatic updates then resume. |
| Metadata key compromised | As above, and remove the old key's line so later versions no longer trust it. Releases signed with the APK key remain protected by the APK certificate check. |

Never regenerate or replace either key as a routine step: the app's trust anchors are tied to them.
