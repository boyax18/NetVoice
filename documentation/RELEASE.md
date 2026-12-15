# Releasing NetVoice (owner procedure)

Official releases are **prepared locally and published manually by the owner**. CI uses disposable signing
keys for tests and reads the committed production assets for verification. `ci.yml` contains the mandatory
release checks. `emulator-diagnostic.yml` runs independently and reports its own pass or failure. `pages.yml`
deploys the website when the owner starts it. `release-validation.yml` checks public assets after publication.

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

## NetVoice 1.5.0 (encrypted communication)

NetVoice 1.5.0 works only with NetVoice server 1.5.0, and 1.4.0 cannot use the 1.5.0 server
(`DEPLOYMENT.md`, section 5). **Do not publish 1.5.0, push its tag or upload its assets until the school server
runs 1.5.0 and has passed its post-deployment checks** in a maintenance window approved by the school
administrator. Publishing first would cut off every phone that installs the update, and Android cannot go back.

Use the project's virtual environment for every command: the release tool runs the server tests, which need the
pinned `cryptography` package (`.venv\Scripts\python -m pip install --require-hashes -r server\requirements.txt`).
Use PowerShell or Command Prompt (password prompts need a real console).

1. **Create the Communication CA (once).** It is separate from the APK and metadata signing keys.

   ```powershell
   .venv\Scripts\python server\certificates.py create-ca
   ```

   Type a new password when asked (hidden input). The key goes to `C:\Users\ronal\.netvoice-signing\netvoice-comm-ca.p12`;
   back it up offline with the other keys. Commit only the public certificate `release/trust/netvoice-comm-ca.pem`.
   A release build is refused while this file is missing, holds a private key, or holds a development CA.
2. **Build the candidate** (nothing is published; the output folder is ignored by Git):

   ```powershell
   .venv\Scripts\python release\tools\prepare_release.py check --plan release\plans\1.5.0.json
   .venv\Scripts\python release\tools\prepare_release.py build --plan release\plans\1.5.0.json
   .venv\Scripts\python release\tools\prepare_release.py verify release\candidate\1.5.0 --channel stable --tag v1.5.0
   ```

   Besides the checks in section 1, `build` confirms that the APK trusts exactly `netvoice-comm-ca.pem` and
   withdraws exactly the keys in `release/trust/netvoice-comm-denied-keys.txt` (none unless a key was compromised).
3. **Rehearse and test** with the candidate: `adb -s <serial> install -r release\candidate\1.5.0\netvoice.apk`
   updates a 1.4.0 test phone in place. It can connect only to a 1.5.0 server whose certificate comes from this CA.
4. **Deploy the server** in the approved window and verify it (`DEPLOYMENT.md`, sections 5 and 8: the school
   administrator runs `server/deploy/netvoice_deploy.py`), including the readiness check with the production CA:

   ```powershell
   .venv\Scripts\python server\sim_client.py --server 192.168.3.32 --ca release\trust\netvoice-comm-ca.pem --name ReadinessCheck
   ```

   It must print `server identity verified for 192.168.3.32`, `server: netvoice-server/1.5.0` and `UDP voice
   endpoint registered`. If it does not, stop: roll the server back to 1.3.0 and do not publish.
5. **Publish** only after step 4 passes. Copy the candidate into `release/` (the 1.4.0 assets stay in the
   `v1.4.0` GitHub release and in Git history):

   ```powershell
   Copy-Item release\candidate\1.5.0\* release\ -Force
   .venv\Scripts\python release\tools\prepare_release.py verify release --channel stable --tag v1.5.0
   ```

   Commit `release/`, then follow sections 3, 4 (redeploy the website: its security text was updated for 1.5.0 and
   must match the repository for the validation in section 6), 5 and 6 with `v1.5.0` in place of `v1.4.0`. The permanent links and QR code do not change.

### 1.5.0 owner commands, in order

Every command below is run by the owner in a local PowerShell window, from `C:\Users\ronal\Documents\NetVoice`, on a
clean `main` checkout. Passwords are typed only at the hidden prompts, never in a command line. Stop at the first
failure. Phases A–D publish nothing; phase E pushes commits only (no tag, no release); phase G publishes.

**A. Communication CA (once).** Separate from `netvoice-release.jks` and `netvoice-metadata.p12`.

```powershell
Set-Location 'C:\Users\ronal\Documents\NetVoice'
.venv\Scripts\python server\certificates.py create-ca
.venv\Scripts\python server\certificates.py inspect release\trust\netvoice-comm-ca.pem
git add release\trust\netvoice-comm-ca.pem
git commit -m "Add the NetVoice Communication CA certificate (public)"
```

Back up `C:\Users\ronal\.netvoice-signing\netvoice-comm-ca.p12` offline with the other keys. Never commit or upload it.

**B. School server certificate** (with the administrator, `DEPLOYMENT.md` §8.3). The administrator sends `server.csr`; the
owner returns `server.pem`:

```powershell
.venv\Scripts\python server\certificates.py issue --csr server.csr --ip 192.168.3.32 --out server.pem
.venv\Scripts\python server\certificates.py inspect server.pem
```

**C. Build, sign and verify the 1.5.0 candidate** (signing passwords at the prompts; output in the ignored
`release\candidate\1.5.0`):

```powershell
.venv\Scripts\python release\tools\prepare_release.py check --plan release\plans\1.5.0.json
.venv\Scripts\python release\tools\prepare_release.py build --plan release\plans\1.5.0.json
.venv\Scripts\python release\tools\prepare_release.py verify release\candidate\1.5.0 --channel stable --tag v1.5.0
```

`verify` checks APK Signature Schemes v2 and v3 with the production certificate `c7f55711…cb903c`, versionCode 12,
the compiled Communication CA and the signed `version.json`.

**D. Update compatibility on the emulator** (no publication): a phone with the published 1.4.0 must update in place
to the candidate and keep its settings.

```powershell
adb -s emulator-5590 uninstall com.netvoice.app   # only if a debug build is installed: different signer
adb -s emulator-5590 install release\netvoice.apk
# open NetVoice once, set a username and server address, turn Background Listening on
adb -s emulator-5590 install -r release\candidate\1.5.0\netvoice.apk
adb -s emulator-5590 shell dumpsys package com.netvoice.app | Select-String versionCode
```

It must report versionCode 12 without uninstalling, and the settings must still be there.

**E. Push and mandatory CI** (commits only; nothing is published). `release\` still holds 1.4.0 at this point.

```powershell
$ReleaseRepo = 'boyax18/NetVoice'
if ((git branch --show-current) -ne 'main' -or (git status --porcelain)) { throw 'Use a clean main checkout.' }
$ReleaseCommit = (git rev-parse HEAD).Trim()
git log --oneline origin/main..HEAD
git push origin main
if ($LASTEXITCODE -ne 0) { throw 'Push failed.' }
$CiRun = gh run list --repo $ReleaseRepo --workflow ci.yml --branch main --event push --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $CiRun) { throw 'Wait for the mandatory CI run and query again.' }
gh run watch $CiRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Mandatory CI must pass.' }
```

**F. School server deployment** in the authorized window (administrator, `DEPLOYMENT.md` §8.4), then the readiness
check from the laptop on the LAN and a 1.5.0 phone:

```powershell
.venv\Scripts\python server\sim_client.py --server 192.168.3.32 --ca release\trust\netvoice-comm-ca.pem --name ReadinessCheck
```

If it fails, the administrator rolls back (`DEPLOYMENT.md` §8.5) and nothing is published.

**G. Publish 1.5.0** (only after F passed). Run each block separately; a block that stops with "query again"
is simply run again after a few seconds.

```powershell
$ReleaseRepo = 'boyax18/NetVoice'
Copy-Item release\candidate\1.5.0\* release\ -Force
.venv\Scripts\python release\tools\prepare_release.py verify release --channel stable --tag v1.5.0
if ($LASTEXITCODE -ne 0) { throw 'Local verification failed.' }
git status --short
git add release\netvoice.apk release\version.json release\version.json.sig release\SHA256SUMS.txt release\RELEASE_NOTES.md release\release-report.txt
git commit -m "Release NetVoice 1.5.0"
$ReleaseCommit = (git rev-parse HEAD).Trim()
git push origin main
if ($LASTEXITCODE -ne 0) { throw 'Push failed.' }
```

```powershell
$CiRun = gh run list --repo $ReleaseRepo --workflow ci.yml --branch main --event push --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $CiRun) { throw 'Wait for the mandatory CI run and query again.' }
gh run watch $CiRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Mandatory CI must pass before publication.' }
```

```powershell
$PagesHead = gh api "repos/$ReleaseRepo/commits/main" --jq .sha
if ($LASTEXITCODE -ne 0 -or $PagesHead -ne $ReleaseCommit) { throw 'Pages must deploy the commit that passed CI.' }
gh workflow run pages.yml --repo $ReleaseRepo --ref main
if ($LASTEXITCODE -ne 0) { throw 'Pages dispatch failed.' }
```

```powershell
$PagesRun = gh run list --repo $ReleaseRepo --workflow pages.yml --branch main --event workflow_dispatch --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $PagesRun) { throw 'Wait for the Pages run and query again.' }
gh run watch $PagesRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Pages deployment failed.' }
```

```powershell
git tag -a v1.5.0 -m 'NetVoice 1.5.0' $ReleaseCommit
if ($LASTEXITCODE -ne 0) { throw 'Stable tag creation failed.' }
git push origin v1.5.0
if ($LASTEXITCODE -ne 0) { throw 'Stable tag push failed.' }
gh release create v1.5.0 --repo $ReleaseRepo --verify-tag --draft --title 'NetVoice 1.5.0' `
  --notes-file release\RELEASE_NOTES.md `
  release\netvoice.apk release\version.json release\version.json.sig release\SHA256SUMS.txt release\RELEASE_NOTES.md
if ($LASTEXITCODE -ne 0) { throw 'Draft creation failed.' }
gh release view v1.5.0 --repo $ReleaseRepo --json tagName,isDraft,isPrerelease,assets,url
```

Review the draft (five assets), then publish and validate:

```powershell
gh release edit v1.5.0 --repo $ReleaseRepo --draft=false --latest
if ($LASTEXITCODE -ne 0) { throw 'Stable release publication failed.' }
gh workflow run release-validation.yml --repo $ReleaseRepo --ref v1.5.0 -f tag=v1.5.0 -f channel=stable -f check_pages=true
if ($LASTEXITCODE -ne 0) { throw 'Published release validation dispatch failed.' }
```

```powershell
$ValidationRun = gh run list --repo $ReleaseRepo --workflow release-validation.yml --event workflow_dispatch --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $ValidationRun) { throw 'Wait for the validation run and query again.' }
gh run watch $ValidationRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Published release or Pages verification failed.' }
```

Physical-phone tests follow in actual use (`verification/PHYSICAL_TEST_CHECKLIST.md`); they are deferred, not passed.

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

The production-signed 1.4.0 artifacts are already prepared. For this publication, verify them in section 3.
The commands below apply when preparing artifacts from source.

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

## 2. Approve the emulator evidence (owner)

Before publishing 1.4.0, the owner must confirm approval to use the successful native Windows AOSP Android 17
emulator run as the alternative emulator acceptance evidence. It covered signed update detection, TLS download,
tamper rejection, Android's installer confirmation, and an in-place update from versionCode 9 to 10 with the
saved username and server address retained. It used disposable keys, debug builds, and a loopback HTTPS feed.

The hosted emulator run remains failed. Android reported a guest system crash before installer confirmation,
after detection, download, and signature checks. [Hosted emulator job](https://github.com/boyax18/NetVoice/actions/runs/49497974032/job/152380824733)

Future hosted results appear in **Android emulator diagnostic**. The release gate is a
successful **CI** run and the owner's approval of the native result. Physical verification (UPD-13) remains
deferred. The live GitHub delivery path is verified after publication in section 6.

### Physical test procedure if UPD-13 resumes

The test builds use the `test` channel, which reads only the `update-test` prerelease. Stable phones never see it,
and GitHub never serves a prerelease at `/releases/latest`.

1. Push the local commit with the trust files to `main` as shown in section 3.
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

## 3. Verify the release candidate and run mandatory CI (owner)

Use the same PowerShell session for sections 3–6. Wait for a successful `ci.yml` run on the exact commit to
be tagged. Both the Python and Android jobs must pass. They cover server regression, release-tool and website
tests, committed production APK and metadata verification, Android JVM tests and debug build, the unsigned
release guard, and the disposable-key APK Signature Scheme v2/v3 self-test.

```powershell
Set-Location 'C:\Users\ronal\Documents\NetVoice'
$ReleaseRepo = 'boyax18/NetVoice'
if ((git branch --show-current) -ne 'main' -or (git status --porcelain)) { throw 'Use a clean main checkout.' }
$ReleaseCommit = (git rev-parse HEAD).Trim()
git log --oneline origin/main..HEAD
python release\tools\prepare_release.py verify release --channel stable --tag v1.4.0
if ($LASTEXITCODE -ne 0) { throw 'Local verification failed.' }
git push origin main
if ($LASTEXITCODE -ne 0) { throw 'Push failed.' }
```

GitHub may take a moment to create the run. If a run query returns no ID, wait briefly and repeat the query.

```powershell
$CiRun = gh run list --repo $ReleaseRepo --workflow ci.yml --branch main --event push --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $CiRun) { throw 'Wait for the mandatory CI run and query again.' }
gh run watch $CiRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Mandatory CI must pass before deployment and publication.' }
```

## 4. Enable and deploy the website (owner)

If Pages is disabled, create the site with GitHub Actions as its build source. This is a one-time repository
setting. The equivalent UI is **Settings → Pages → Build and deployment → Source → GitHub Actions**.
[GitHub Pages API](https://docs.github.com/en/rest/pages/pages#create-a-github-pages-site)

```powershell
gh api --method POST "repos/$ReleaseRepo/pages" -f build_type=workflow
if ($LASTEXITCODE -ne 0) { throw 'Pages setup failed. Check the repository Pages settings.' }
```

```powershell
$PagesHead = gh api "repos/$ReleaseRepo/commits/main" --jq .sha
if ($LASTEXITCODE -ne 0 -or $PagesHead -ne $ReleaseCommit) { throw 'Pages must deploy the commit that passed CI.' }
gh workflow run pages.yml --repo $ReleaseRepo --ref main
if ($LASTEXITCODE -ne 0) { throw 'Pages dispatch failed.' }
```

```powershell
$PagesRun = gh run list --repo $ReleaseRepo --workflow pages.yml --branch main --event workflow_dispatch --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $PagesRun) { throw 'Wait for the Pages run and query again.' }
gh run watch $PagesRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Pages deployment failed.' }
```

Open https://boyax18.github.io/NetVoice/. The PNG and SVG QR files point to that address. Before the stable
release is published the site shows its no-release message. It shows the latest stable version, release notes,
and download button after publication.

The website reads only `api.github.com/repos/boyax18/NetVoice/releases/latest` and accepts only a `vX.Y.Z` tag
with a `netvoice.apk` asset. Re-run the workflow only when the website itself changes; new releases appear
automatically.

## 5. Publish the stable release (owner)

Create the stable tag on the exact commit that passed mandatory CI. Use the five previously verified assets
from `release/`.

```powershell
git tag -a v1.4.0 -m 'NetVoice 1.4.0' $ReleaseCommit
if ($LASTEXITCODE -ne 0) { throw 'Stable tag creation failed.' }
git push origin v1.4.0
if ($LASTEXITCODE -ne 0) { throw 'Stable tag push failed.' }
gh release create v1.4.0 --repo $ReleaseRepo --verify-tag --draft --title 'NetVoice 1.4.0' `
  --notes-file release\RELEASE_NOTES.md `
  release\netvoice.apk release\version.json release\version.json.sig release\SHA256SUMS.txt release\RELEASE_NOTES.md
if ($LASTEXITCODE -ne 0) { throw 'Draft creation failed.' }
gh release view v1.4.0 --repo $ReleaseRepo --json tagName,isDraft,isPrerelease,assets,url
```

Review the draft on GitHub. Confirm the five asset names, then publish it.

```powershell
gh release edit v1.4.0 --repo $ReleaseRepo --draft=false --latest
if ($LASTEXITCODE -ne 0) { throw 'Stable release publication failed.' }
```

## 6. Verify the published release and website (owner)

After publishing the release and deploying Pages, run the read-only validator. It checks that GitHub's `latest`
endpoint selects `v1.4.0`, downloads the five public assets through the permanent links, verifies the APK and
signed metadata, and compares the website and QR bytes to the repository copies.

```powershell
gh workflow run release-validation.yml --repo $ReleaseRepo --ref v1.4.0 -f tag=v1.4.0 -f channel=stable -f check_pages=true
if ($LASTEXITCODE -ne 0) { throw 'Published release validation dispatch failed.' }
```

```powershell
$ValidationRun = gh run list --repo $ReleaseRepo --workflow release-validation.yml --event workflow_dispatch --commit $ReleaseCommit --limit 1 --json databaseId --jq '.[0].databaseId // empty'
if ($LASTEXITCODE -ne 0 -or -not $ValidationRun) { throw 'Wait for the validation run and query again.' }
gh run watch $ValidationRun --repo $ReleaseRepo --exit-status
if ($LASTEXITCODE -ne 0) { throw 'Published release or Pages verification failed.' }
```

Open the Pages URL and confirm that the browser displays 1.4.0, its release notes and the APK link. Decode the
deployed QR and confirm that it opens the same Pages URL. Record the live results in `TEST_REPORT.md`.

Never replace single assets of a published release. A changed APK needs a new version (higher versionCode),
new metadata and a new signature.

## Later releases

1. Increase `officialVersionCode` / `officialVersionName` in `android/app/build.gradle.kts`.
2. Add `release/notes/<version>.md` and a plan `release/plans/<version>.json` (copy `1.4.0.json`; a plan may
   contain only the stable target).
3. Run `check` and `build`, commit, then follow the release procedure with the new tag.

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
| 1.5.0 published while the server still runs 1.3.0 | Not an acceptable deployment order (section "NetVoice 1.5.0"). Upgrade the server to 1.5.0 as soon as an authorized window allows; updated phones show "Incompatible server version" until then. Putting the release back to draft only stops further updates. |
| Communication CA or server key lost or exposed | `DEPLOYMENT.md`, section 3 (new certificate; withdrawn-key list `release/trust/netvoice-comm-denied-keys.txt`; new CA shipped in an app release). |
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
