# Local deployment guide

NetVoice 1.5.0 encrypts all communication: the control channel uses TLS on TCP 6000 and voice uses AES-256-GCM datagrams on UDP 6001 (`SECURITY_ARCHITECTURE.md`). The server therefore needs a certificate, and app and server must be upgraded together (section 5). This is transport encryption: the NetVoice server can decrypt voice. It is not end-to-end encryption.

## What you need

- A Wi-Fi router (2.4 GHz and/or 5 GHz). **It does not need an internet connection.**
- A Windows or Linux host with Python 3.11 or newer and an existing path to the Wi-Fi LAN, with:
  - the pinned `cryptography` package from `server/requirements.txt` (section 2);
  - a **server certificate and private key** issued by the NetVoice Communication CA for the server's IPv4 address (section 3);
  - a Python whose `ssl` module uses a **supported OpenSSL**. OpenSSL 3.0 reached end of life on 2026-09-07 and no longer receives public security fixes. Use OpenSSL 3.5 LTS or newer, or an operating-system package that still receives security fixes. Check with `python -c "import ssl; print(ssl.OPENSSL_VERSION)"`. The development laptop's Python 3.13.7 reports OpenSSL 3.0.16: acceptable for local tests, not for the deployed server.
- Android phones (Android 8.0 / API 26 or newer) with NetVoice **1.5.0**. NetVoice 1.4.0 and earlier cannot use a 1.5.0 server, and 1.5.0 cannot use an older server.

## 1. Use an existing permitted network

Use NetVoice only on a network whose operator permits it. If school policy prohibits NetVoice or local device-to-device traffic, use a separate authorized test LAN for the demonstration.

- **Same router.** Connect each phone to the router's Wi-Fi. The laptop may use Wi-Fi or an Ethernet port bridged to that LAN. Guest networks and client isolation can prevent devices on the same router from reaching each other.
- **Offline.** Use a LAN with no internet uplink for the offline demonstration. Local Wi-Fi and the path to the laptop must stay available. Turn off mobile data on the test phones and choose to stay connected if Android says the Wi-Fi has no internet. NetVoice binds control and voice to Wi-Fi even when mobile data is available. Encryption needs no internet: the phone checks the server certificate against the CA built into the app.
- **Routed.** Phones and the laptop may use different routers or subnets when the existing network permits each phone to reach the laptop on TCP 6000 and exchange UDP with it on port 6001. Clients behind the same NAT can share a source IPv4 address as long as their UDP port mappings are distinct and replies reach each client. The server identifies each client by its registered, authenticated endpoint.
- **Isolated.** When there is no permitted path to the laptop, NetVoice cannot connect. Use an existing permitted Wi-Fi network. Cross-router operation has no physical verification recorded in `TEST_REPORT.md`.

### About 2.4 GHz and 5 GHz

NetVoice uses the Wi-Fi band selected by the phone and router. Phones on 2.4 GHz and 5 GHz can share a NetVoice server when both bands have a permitted path to it. Confirm the band in the phone's Wi-Fi details before recording a band-specific result.

## 2. Install the server dependency

The server needs one third-party package, `cryptography` (with its dependencies `cffi` and `pycparser`), pinned to exact versions in `server/requirements.txt`. Every published file of those versions is hash-locked, so pip refuses anything else. Install it into a virtual environment, never globally:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r server\requirements.txt
```

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r server/requirements.txt
```

pip downloads from PyPI, so this step needs internet once. For a host without internet, download the files on another computer for the host's platform, then install them offline:

```bash
python3 -m pip download --require-hashes -r server/requirements.txt -d wheels --only-binary=:all: \
    --platform manylinux_2_28_x86_64 --platform manylinux_2_17_x86_64 --python-version 3.13 --implementation cp
python3 -m pip install --no-index --find-links wheels --require-hashes -r server/requirements.txt
```

Both `--platform` values are needed: the pinned `cffi` wheel is tagged `manylinux_2_17`, `cryptography` `manylinux_2_28` (a single tag finds no `cffi`; found in the 2026-12-16 rehearsal). The same `wheels` folder serves the offline container build (section 8).

## 3. Certificates

| Kind | Created with | Trusted by |
|---|---|---|
| Development | `server/certificates.py dev --dir .netvoice-dev --ip 127.0.0.1 --ip 10.0.2.2` (disposable CA and server certificate, no password; `.netvoice-dev/` is ignored by Git) | Debug builds configured with `-Pnetvoice.devCommCa=<path>\dev-ca.pem` only. Release builds refuse a development CA |
| Production Communication CA | `server/certificates.py create-ca`, once, by the owner in a local console (the password is typed, never passed on the command line). The key is stored in `C:\Users\ronal\.netvoice-signing\netvoice-comm-ca.p12`, separate from the APK and metadata signing keys; the public certificate is written to `release/trust/netvoice-comm-ca.pem` and committed | Every official 1.5.0 app (compiled in). A release build is refused while it is missing |
| Server certificate | Generated on the server host: `server-request --ip <IPv4> --key <key> --csr <csr>` (the key never leaves the host). The owner issues it on the laptop: `issue --csr <csr> --ip <IPv4> --out <server.pem>`, then copies `server.pem` (public) back. For rehearsal servers: `issue-local` | Phones, when the address they connect to is named in it |

Rules:

- **IP addresses.** The certificate must name every IPv4 address that phones type in. If the server's address changes, issue a new certificate; phones refuse an address that is not in it ("Server identity verification failed: its certificate is not issued for the address …"). The server console marks listed addresses that are missing from the certificate. Inside a container, the container's own address is listed as "not in the TLS certificate"; that is expected, because phones use the host address.
- **Validity.** Server certificates are valid for 1 year by default (at most 825 days) and never outlive the CA (10 years). The server warns 30 days before expiry and refuses to start with an expired certificate. Phones also refuse an expired or not-yet-valid certificate, so a phone whose date is wrong cannot connect until its clock is corrected.
- **Renewal.** Issue a new certificate before expiry and restart the NetVoice process. Phones need no update.
- **Private key protection.** On Linux the server refuses a key that other users can read (`chmod 600`). On Windows, restrict the file to the account that runs NetVoice. Never commit, e-mail or log a private key; never copy it into GitHub Actions.
- **Backup.** The owner backs up `netvoice-comm-ca.p12` offline with the other NetVoice keys. A lost server key needs no backup: issue a new key and certificate.
- **Compromise.** If a server key may be exposed, issue a new key and certificate, then add the old key's value (the `key:` line of `server/certificates.py inspect <old.pem>`) to `release/trust/netvoice-comm-denied-keys.txt` and release a new app version. Phones refuse a listed key once they have updated; until then they still trust it. If the CA key is lost or exposed, create a new CA, ship both CA certificates in an app release, move servers to the new CA, then withdraw the old CA (its `key:` value) or remove it in a later release.
- **Inspect.** `server/certificates.py inspect <certificate.pem>` prints the subject, issuer, validity, IP addresses, the certificate's SHA-256 fingerprint and the public-key value.

## 4. Start the server

From the NetVoice folder:

```powershell
.venv\Scripts\python server\main.py --tls-cert <server.pem> --tls-key <server.key>
```

The server refuses to start without a certificate and key, with a key that does not match the certificate, with an expired certificate, with a certificate that does not name the address given with `--host`, or (Linux) with a key readable by other users. A successful start prints, for example:

```text
NetVoice server 1.5.0 ready: TCP 6000 (TLS), UDP 6001 (AES-256-GCM), floor=session, groups: 1=General, 2=Staff, 3=Trainees
TLS certificate for 192.168.3.32; issuer CN=NetVoice Communication CA,O=NetVoice; valid until 2027-12-20 UTC; SHA-256 …
```

The Windows console labels active physical **Wi-Fi** and **Ethernet** IPv4 addresses. It lists virtual, software and link-local addresses separately from the addresses recommended for phones, and marks addresses that the certificate does not name. Use a Wi-Fi or Ethernet address that is reachable from the phones and named in the certificate. The list refreshes when IPv4 addresses change, usually within two seconds. For a read-only cross-check, run `ipconfig`.

By default the server listens on all IPv4 interfaces. A specific `--host` pins the listeners to that IP, which must be in the certificate.

Useful options:

| Option | Meaning |
|---|---|
| `--tls-cert <file>` / `--tls-key <file>` | Server certificate (PEM) issued by the NetVoice Communication CA, and its private key. Required |
| `--tcp-port 6000` / `--udp-port 6001` | Control and voice ports (the defaults). The app always uses TCP 6000 and learns the UDP port from the server |
| `--groups "General,Faculty,OJT"` | Group channel names (ids 1, 2, 3 … in order) |
| `--floor global` | Only one speaker on the whole server (strict single-channel walkie-talkie) |
| `--max-talk-seconds 60` | Maximum time one person can hold the floor |
| `--max-clients <n>` | Connected-user limit |
| `--stats-interval 30` | Seconds between statistics log lines (0 turns them off) |
| `--verbose` | Debug logging (never includes keys or session tokens) |

Stop the server with **Ctrl+C**. Connected phones return to the connection form and retry the saved IP. This deployment requires an existing policy that permits the two ports. If reachability depends on a policy decision, ask the network administrator which existing network is approved for the test.

**Check a running server** from any computer on the LAN with the CA certificate (this sends no audio and joins no channel):

```powershell
.venv\Scripts\python server\sim_client.py --server 192.168.3.32 --ca release\trust\netvoice-comm-ca.pem --name ReadinessCheck
```

A ready 1.5.0 server answers:

```text
secure connection: TLSv1.3, server identity verified for 192.168.3.32
server: netvoice-server/1.5.0
connected as ReadinessCheck (client 1), floor=session
UDP voice endpoint registered
```

Any failure ends with exit code 1 and "Nothing was sent". `server identity verification failed …` means the certificate is not from that CA or does not name that address. A server that does not answer with TLS (1.3.0 or older) gives `secure connection could not be established (WRONG_VERSION_NUMBER); the server may be an older version without encryption.` `python server\main.py --version` checks the files on disk.

### Existing Linux Docker deployment

Use the deployment tool of section 8: it changes only the NetVoice container and keeps its port mappings. Other containers on the host must not be touched. For reference, NetVoice 1.5.0 needs only these NetVoice-specific changes to its own container:

1. **Base image:** a Python 3.11+ image whose OpenSSL is supported (section "What you need"). Record `python3 -c "import ssl; print(ssl.OPENSSL_VERSION)"` from inside the container.
2. **Dependency:** install `server/requirements.txt` with `--require-hashes` when the image is built, so the running container needs no internet.
3. **Certificate and key:** mount the server certificate and key read-only (for example `/etc/netvoice/tls/server.pem` and `/etc/netvoice/tls/server.key`), with the key readable only by the user that runs NetVoice (`chmod 600`).
4. **Command:** `python3 server/main.py --tls-cert /etc/netvoice/tls/server.pem --tls-key /etc/netvoice/tls/server.key` with the default IPv4 bind.
5. **Ports:** unchanged, the existing mappings for **6000/tcp** and **6001/udp**. No new port is exposed.

Phones use the Docker host's LAN address, which the certificate must name (192.168.3.32 for the school server). Resource use: one AES-GCM operation per listener per 20 ms voice frame and a TLS handshake per connection (measured in ENC-14 before deployment).

## 5. Upgrading from 1.4.0 (coordinated cutover)

| App \ server | Server 1.3.0 (unencrypted, deployed today) | Server 1.5.0 (encrypted) |
|---|---|---|
| App 1.3.0 and earlier | Works, unencrypted | Refused: "This app version does not match the server version." |
| App 1.4.0 | Works, unencrypted | Refused with the same message; the app stops retrying. Users update from Settings › Application Updates or the website |
| App 1.5.0 | Refused by the app: "Incompatible server version" (no plaintext fallback) | Works, encrypted |

There is no mixed mode: the server and the apps change in one approved maintenance window (owner decision D5). **Publishing 1.5.0 before the server is upgraded is not an acceptable deployment strategy:** every phone that installs the update would lose NetVoice until the server is upgraded, and Android cannot go back to 1.4.0.

**Preparation (no interruption):**

1. The owner creates the Communication CA (section 3), commits `release/trust/netvoice-comm-ca.pem`, and builds and signs 1.5.0 locally without publishing it (`RELEASE.md`).
2. The school administrator generates the server key and certificate request on the server host; the owner issues the certificate for 192.168.3.32.
3. Prepare the 1.5.0 server next to the running deployment: on a Docker host, `netvoice_deploy.py request`, `preflight` and `build` (section 8.3), which change no container. The running 1.3.0 container is kept as the backup during the upgrade.
4. Rehearse locally first: the same steps on a laptop or WSL2 with a rehearsal certificate, a 1.5.0 phone or emulator, and a 1.4.0 phone that must show the version message.

**Maintenance window** (authorized by the owner and the school administrator):

5. Announce the interruption. On a Docker host run `netvoice_deploy.py upgrade` (section 8.4), which stops only the NetVoice container and starts 1.5.0 with the certificate; elsewhere stop only the NetVoice process and start 1.5.0. Measured in the local rehearsal: 13–15 s from a 1.3.0 container, plus the readiness check. All phones disconnect; 1.4.0 phones show "This app version does not match the server version."
6. Verify: the startup lines (version, TLS certificate for 192.168.3.32, expiry), the readiness check above with the production CA, and a 1.5.0 phone (installed from the locally built, production-signed APK) that connects, shows "Secure connection established", talks and listens.
7. Only then does the owner publish 1.5.0 (`RELEASE.md`). 1.4.0 users update when they have internet (about a minute); until then they see the version message.

**Rollback:**

- Before step 7, if the 1.5.0 server fails verification: stop it and restart the saved 1.3.0 deployment. 1.4.0 phones work again; nothing else changes.
- After step 7, the server must not return to 1.3.0, because 1.5.0 phones never fall back to plaintext. Fix forward: restore the previous working 1.5.0 files, image or configuration, or issue a new certificate if the certificate is the problem. A faulty app release is corrected with a newer version (higher versionCode, same signing key).

## 6. Install the app

The official APK is **`netvoice.apk`**, signed with the NetVoice production key (certificate SHA-256 `c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c`). Version 1.5.0 needs a 1.5.0 server (section 5).

- **Phones with internet:** open https://boyax18.github.io/NetVoice/ (or scan the printed QR code, `website/print.html`) and tap **Download netvoice.apk**. Allow the browser to install unknown apps when Android asks. The page and QR code work once the owner has published them (`RELEASE.md`).
- **Phones without internet, or with USB/wireless debugging:** use the committed copy, after checking it against `release/SHA256SUMS.txt`:

```powershell
Get-FileHash release\netvoice.apk -Algorithm SHA256
adb -s <serial> install -r release\netvoice.apk
```

`-r` updates an existing production-signed installation in place and keeps its data. From 1.4.0, NetVoice updates itself: it checks GitHub when internet is available and asks before installing a new version (Settings › Application Updates). 1.4.0 updates to 1.5.0 in place and keeps the username, server address and options, including Background Listening.

**Phones running 1.3.0 or earlier.** Those builds were signed with the development laptop's Android debug certificate (`60afc201…d167`; archived in `release/archive/1.3.0/`). Android refuses to replace them with a production-signed APK ("App not installed" or a signature conflict). Uninstall NetVoice once, then install the current version. The uninstall deletes the saved username, server address and options (Background Listening returns to OFF), so note them first. This is needed only once (`DECISIONS.md`, D-UPD-02).

Confirm the installed version in NetVoice under Settings › Application Updates, or in Android's App info.

Updates need internet (Wi-Fi with internet or mobile data); the LAN used for voice may stay offline. No firewall or router change is needed for updates: phones make ordinary outgoing HTTPS requests to GitHub.

On first connection the app asks for **Microphone** (required to talk) and, on Android 17, **local network access** (required to reach the server). Enable **Background Listening** in the connect or channels screen for hands-free reception. On Android 13 or later, allow **Notifications** to use the status and invitation actions outside the app.

### Rollback

The server keeps its working state in memory. To roll back on an authorized host, restore the previously deployed server files or container image, then restart and verify the reported version, the TLS certificate and both ports. After 1.5.0 has been published, roll back only to another 1.5.0 build (section 5). Android cannot downgrade in place: correct a faulty app release by publishing a newer version with a higher versionCode, signed with the same production key. Release rollback and key recovery are described in `RELEASE.md`.

## 7. Troubleshooting

| Symptom | Check |
|---|---|
| "Waiting for Wi-Fi with an IPv4 address" | Check that the phone has joined the intended Wi-Fi and received a usable IPv4 address |
| "Connection refused" | Confirm the IP in the server console and that NetVoice is listening on TCP 6000 |
| "No response from …" | Confirm the latest server IP, Wi-Fi connection, and permitted path to the server. A timeout alone cannot identify the cause |
| "Server identity verification failed: …" | The reason follows the colon. Wrong address: use an address named in the server certificate, or issue a new certificate. Expired or not yet valid: check the phone's date and time, then the certificate's validity (`certificates.py inspect`). Not trusted or withdrawn: the server certificate is not from the NetVoice Communication CA in this app. Never bypass the check |
| "Incompatible server version: …" | The server does not use the encrypted protocol (1.3.0 or older). Upgrade the server (section 5) |
| "This app version does not match the server version." | The phone has 1.4.0 or older and the server runs 1.5.0. Update the app |
| "Encryption establishment failed …" | TLS could not be negotiated. Check that the server runs 1.5.0 with a valid certificate; reconnection retries automatically |
| "Local network access was denied" | Check the app's permission in Settings › Apps › NetVoice › Permissions |
| Control is connected, but there is no voice reply | Confirm that the server is listening on the advertised UDP port (default 6001) and that UDP can travel in both directions on the same path |
| No background notification controls | Check NetVoice notification permission and channels in Android Settings, then open NetVoice to manage the session or invitation |
| "Username already in use" | Choose another name, or wait 15 s after a phone dropped off |
| Audio choppy | Move closer to the router; reduce other heavy Wi-Fi traffic |
| "App not installed" when installing | The phone still has the debug-signed 1.3.0 or earlier; uninstall it once, then install `netvoice.apk` |
| Update check: "No internet connection" or "secure connection" error | The phone needs Wi-Fi with internet or mobile data; sign in to any captive portal. Voice on the LAN is not affected |

## Diagnostics

- Server statistics are logged every 30 s (`--stats-interval`), including accepted and forwarded audio and rejected packets by reason (for example authentication failures and replays). Keys and session tokens are never logged.
- Phone diagnostics: `adb logcat -s NetVoice:I NetVoiceUdp:W NetVoiceCapture:I` shows connection events and voice counters, including `auth_failed`, `replay` and the key epoch.
- Wireshark/TShark: display filter `tcp.port == 6000 or udp.port == 6001`, on locally controlled networks only. Wireshark registers TCP 6000 as the X11 port; use Decode As › TCP port 6000 › TLS to see the TLS handshake and encrypted records. UDP 6001 datagrams show only the 16-byte header (magic `4e56`, version 2, type, key id, packet number) in clear; the rest is AES-GCM ciphertext and tag (`protocol/README.md`).

## 8. Production deployment on a Docker host (`server/deploy/netvoice_deploy.py`)

**Authorization first.** Deploying to the school server needs the owner's and the school administrator's authorization and an approved maintenance window. The administrator runs these commands on the server host; nobody else needs access to it. The tool was rehearsed only locally (WSL2 Docker, `TEST_REPORT.md`); it has not been run on the school server.

### 8.1 What the tool changes, and what it never touches

It works on **one** container, the existing NetVoice container named with `--container`, and only after recognising it: that container must publish 6000/tcp and 6001/udp (or use the host network and run `main.py`).

| It does | It never does |
|---|---|
| Builds an image `netvoice-server:1.5.0-<time>` from `server/` and `server/deploy/Dockerfile` | Remove, stop or change any other container, image, volume or network |
| Checks Python, OpenSSL, the pinned `cryptography`, the certificate (addresses, CA, validity, key) inside that image, in a throwaway container without network | Touch firewall, iptables, routes, DNS or host network settings; use `sudo`. (Docker itself moves the old container's port-forwarding rules for 6000/6001 to the new container when it starts; no other rule changes) |
| Saves the old container's configuration (`old-container.json`) and commits it to `netvoice-server-backup:<time>` | Publish a port that the old container did not publish |
| Sets the old container's restart policy to `no`, stops it, renames it `<name>-backup-<time>` and **keeps** it | Delete the old container or its image; delete anything at all |
| Creates the new container under the old name with **exactly** the old port mappings, network, restart policy and log settings; certificate, key and CA mounted read-only; read-only file system, `--init`, no capabilities, running as the key's owner | Carry over unknown options: only `--groups`, `--floor`, `--max-talk-seconds`, `--max-clients`, `--stats-interval` (others with `--server-arg`) |
| Runs the readiness check (TLS identity, version, UDP registration) and restores the old container automatically if it fails | Roll back to an unencrypted server without `--before-publication` |

Every Docker command is written to `<backup-dir>/<name>-<time>/deploy.log`, with `record.json` (what was changed, for rollback). A container managed by Docker Compose or Swarm is refused (section 8.6).

### 8.2 Requirements

- A Linux Docker host (rehearsed with Docker 29.6.1) and `python3` there (the tool uses the standard library only; rehearsed with Python 3.14). The account must be allowed to use Docker.
- A copy of this repository at the release commit, including `release/trust/netvoice-comm-ca.pem` (the production CA compiled into the app). Without internet, copy it by USB.
- The base image `python:3.13-slim-trixie` (Debian 13, OpenSSL 3.5 LTS; the rehearsal found OpenSSL 3.5.9). Without internet: `docker save python:3.13-slim-trixie -o base.tar` on a connected machine, then `docker load -i base.tar` on the host, and the wheels folder of section 2 with `--wheels`.
- The name of the existing NetVoice container (`docker ps`).

### 8.3 Preparation (no interruption)

All of these leave every container running as it is.

1. **Key and certificate request on the host** (the key never leaves it):

   ```bash
   cd <NetVoice checkout>
   python3 server/deploy/netvoice_deploy.py request --ip 192.168.3.32 --out-dir /etc/netvoice/tls
   ```

   This builds the image, checks its runtime, and writes `server.key` (mode 600) and `server.csr` with the image's `certificates.py`. Run it as the account that should own the key: the server container runs as that account. Send only `server.csr` to the owner.
2. **The owner issues the certificate** on the laptop (CA password typed in the console) and returns `server.pem`:

   ```powershell
   .venv\Scripts\python server\certificates.py issue --csr server.csr --ip 192.168.3.32 --out server.pem
   .venv\Scripts\python server\certificates.py inspect server.pem
   ```

   The administrator saves it as `/etc/netvoice/tls/server.pem`.
3. **Preflight** (read-only; prints the exact plan):

   ```bash
   python3 server/deploy/netvoice_deploy.py preflight --container <netvoice container> \
       --tls-cert /etc/netvoice/tls/server.pem --tls-key /etc/netvoice/tls/server.key --public-ip 192.168.3.32
   ```

4. **Build and check** (adds an image only; reuse the image tag that `request` printed with `--image`, or add `--wheels <dir>` for an offline build):

   ```bash
   python3 server/deploy/netvoice_deploy.py build --container <netvoice container> \
       --tls-cert /etc/netvoice/tls/server.pem --tls-key /etc/netvoice/tls/server.key --public-ip 192.168.3.32
   ```

   It must end with `BUILD PASSED`. A Python or OpenSSL line past its upstream support is refused; `--accept-distribution-openssl "<vendor and support end>"` accepts one only when the operating-system vendor still ships its security fixes.

### 8.4 Maintenance window

```bash
python3 server/deploy/netvoice_deploy.py upgrade --container <netvoice container> --confirm <netvoice container> \
    --tls-cert /etc/netvoice/tls/server.pem --tls-key /etc/netvoice/tls/server.key --public-ip 192.168.3.32 \
    --image <tag printed by build> --backup-dir /var/backups/netvoice
```

It ends with `DEPLOYED` (and the interruption time) or `ROLLED BACK`. The readiness check runs from inside the container through 192.168.3.32, so it crosses the host's published ports (rehearsed through the Docker bridge address). If the host does not let a container reach its own published ports, the check fails with a connection error (not an identity error) and the tool rolls back although the server may be healthy. In that case run `upgrade` again with `--no-rollback`, run the LAN check below at once, and roll back with the command the tool prints (section 8.5) if that check fails too.

Then, from a computer on the LAN with the repository:

```powershell
.venv\Scripts\python server\sim_client.py --server 192.168.3.32 --ca release\trust\netvoice-comm-ca.pem --name ReadinessCheck
```

and a 1.5.0 phone must show "Secure connection established", talk and listen (section 5, step 6). Only then may the owner publish 1.5.0.

Expected interruption (local rehearsal): 13–15 s when the old container runs 1.3.0, because that server ignores Docker's stop signal and is ended after the 10 s `--stop-timeout`; about 3 s between 1.5.0 containers.

### 8.5 Rollback

- **Automatic:** if the new server does not start steadily or fails the readiness check, the tool restores the old container under its name (rehearsal: 7 s after the failure).
- **Manual, before 1.5.0 is published:**

  ```bash
  python3 server/deploy/netvoice_deploy.py rollback --record /var/backups/netvoice/<name>-<time>/record.json \
      --confirm <netvoice container> --before-publication
  ```

  `--before-publication` is required to return to an unencrypted server. After publication, 1.5.0 phones never fall back to it: roll back only to an earlier 1.5.0 container (the record of a 1.5.0 → 1.5.0 upgrade needs no flag), or fix forward.
- The replaced containers stay stopped (`<name>-backup-<time>`, `-rolledback-`, `-failed-`) with the image `netvoice-server-backup:<time>`. When 1.5.0 is accepted, the administrator may remove them by hand (`docker rm <container>`, `docker rmi <image>`); the tool never removes anything.

### 8.6 Compose-managed and non-Docker deployments

- **Docker Compose.** The tool refuses a Compose-managed container, because the next `docker compose up` would recreate it from the old definition, possibly back to 1.3.0. Change only the NetVoice service in the compose file instead, keeping its `ports:` exactly as they are, then run `docker compose up -d <netvoice service>`:

  ```yaml
    netvoice:
      image: <tag printed by build>
      init: true
      read_only: true
      tmpfs: [/tmp]
      user: "<uid>:<gid> of server.key"
      cap_drop: [ALL]
      security_opt: [no-new-privileges:true]
      volumes:
        - /etc/netvoice/tls/server.pem:/etc/netvoice/tls/server.pem:ro
        - /etc/netvoice/tls/server.key:/etc/netvoice/tls/server.key:ro
        - /opt/netvoice/release/trust/netvoice-comm-ca.pem:/etc/netvoice/tls/ca.pem:ro
      command: ["--tls-cert", "/etc/netvoice/tls/server.pem", "--tls-key", "/etc/netvoice/tls/server.key"]
      # ports: unchanged ("6000:6000/tcp", "6001:6001/udp")
  ```

  Keep a copy of the old compose file for rollback, and run `netvoice_deploy.py readiness --container <name> --check-address 192.168.3.32` afterwards. `--allow-compose-managed` lets the tool replace the container anyway; the compose file must then be updated in the same window.
- **Plain process (no Docker).** Install the dependency into a virtual environment (section 2), run `python -m netvoice.deploycheck --tls-cert … --tls-key … --ca release/trust/netvoice-comm-ca.pem --public-ip 192.168.3.32` from `server/`, keep the old server folder, stop only the old NetVoice process, start 1.5.0 (section 4), and run the readiness check. Rollback before publication: stop 1.5.0 and start the kept 1.3.0 folder.
