# Local deployment guide

## What you need

- A Wi-Fi router (2.4 GHz and/or 5 GHz). **It does not need an internet connection.**
- A Windows or Linux host with Python 3.11 or newer and an existing path to the Wi-Fi LAN. Automated 1.3.0 results are recorded in `TEST_REPORT.md`.
- Android phones (Android 8.0 / API 26 or newer) with the NetVoice APK installed.

## 1. Use an existing permitted network

Use NetVoice only on a network whose operator permits it. If school policy prohibits NetVoice or local device-to-device traffic, use a separate authorized test LAN for the demonstration.

- **Same router.** Connect each phone to the router's Wi-Fi. The laptop may use Wi-Fi or an Ethernet port bridged to that LAN. Guest networks and client isolation can prevent devices on the same router from reaching each other.
- **Offline.** Use a LAN with no internet uplink for the offline demonstration. Local Wi-Fi and the path to the laptop must stay available. Turn off mobile data on the test phones and choose to stay connected if Android says the Wi-Fi has no internet. NetVoice binds control and voice to Wi-Fi even when mobile data is available.
- **Routed.** Phones and the laptop may use different routers or subnets when the existing network permits each phone to reach the laptop on TCP 6000 and exchange UDP with it on port 6001. Clients behind the same NAT can share a source IPv4 address as long as their UDP port mappings are distinct and replies reach each client. The server identifies each client by its registered endpoint.
- **Isolated.** When there is no permitted path to the laptop, NetVoice cannot connect. Use an existing permitted Wi-Fi network. Cross-router operation has no physical verification recorded in `TEST_REPORT.md`.

### About 2.4 GHz and 5 GHz

NetVoice uses the Wi-Fi band selected by the phone and router. Phones on 2.4 GHz and 5 GHz can share a NetVoice server when both bands have a permitted path to it. Confirm the band in the phone's Wi-Fi details before recording a band-specific result.

## 2. Start the server

From the NetVoice folder on the laptop:

```powershell
python server\main.py
```

The Windows console labels active physical **Wi-Fi** and **Ethernet** IPv4 addresses. It lists virtual, software and link-local addresses separately from the addresses recommended for phones. Use the Wi-Fi or Ethernet address reachable from the phones. The list refreshes when IPv4 addresses change, usually within two seconds. For a read-only cross-check, run `ipconfig` and find the IPv4 address of the adapter connected to your LAN.

By default the server listens on all IPv4 interfaces and can accept connections on a newly assigned address without restarting. A specific `--host` pins the listeners to that IP. If it disappears, restart with the current address or the default wildcard bind. On the phone, replace an outdated IP in the connection form and tap **Connect** or **Connect now**.

Useful options:

| Option | Meaning |
|---|---|
| `--tcp-port 6000` / `--udp-port 6001` | Control and voice ports (these are the defaults; 5000/5001 before 2026-12-09). The app always uses TCP 6000 and learns the UDP port from the server, so change `--tcp-port` only for older 1.0.0 apps (`--tcp-port 5000`) |
| `--groups "General,Faculty,OJT"` | Group channel names (ids 1, 2, 3 … in order) |
| `--floor global` | Only one speaker on the whole server (strict single-channel walkie-talkie) |
| `--max-talk-seconds 60` | Maximum time one person can hold the floor |
| `--verbose` | Debug logging |

Stop the server with **Ctrl+C**. Connected phones return to the connection form and retry the saved IP. This deployment requires an existing policy that permits the two ports. If reachability depends on a policy decision, ask the network administrator which existing network is approved for the test.

After updating the server files, restart the running NetVoice process. Check the version in its `ready` line. For a server already running on this laptop, the simulator can check the live version and UDP registration without joining a channel:

```powershell
python server\sim_client.py --server 127.0.0.1 --name VersionCheck
```

Look for `server: netvoice-server/1.3.0`. Running `python server\main.py --version` checks the files on disk. If startup fails with “address already in use,” check the existing process before testing on phones.

### Existing Linux Docker deployment

Run `python3 server/main.py` from the NetVoice directory inside the container with the default IPv4 bind. Use an existing permitted host mapping for **6000/tcp** and **6001/udp**. Phones use the Docker host's reachable LAN IPv4 address. With the default mapping, UDP 6001 advertised in `welcome` is also the LAN-facing voice port. NetVoice 1.3.0 passed tests on container loopback using Docker on Ubuntu WSL2. The repository has no container definition. Host port publishing and phone-to-container reachability still need verification on the intended host.

## 3. Install the app

From 1.4.0 the official APK is **`netvoice.apk`**, signed with the NetVoice production key (certificate SHA-256 `c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c`). It works with server 1.3.0; the server and protocol did not change.

- **Phones with internet:** open https://boyax18.github.io/NetVoice/ (or scan the printed QR code, `website/print.html`) and tap **Download netvoice.apk**. Allow the browser to install unknown apps when Android asks. The page and QR code work once the owner has published them (`RELEASE.md`).
- **Phones without internet, or with USB/wireless debugging:** use the committed copy, after checking it against `release/SHA256SUMS.txt`:

```powershell
Get-FileHash release\netvoice.apk -Algorithm SHA256
adb -s <serial> install -r release\netvoice.apk
```

`-r` updates an existing production-signed installation in place and keeps its data. After installation, NetVoice updates itself: it checks GitHub when internet is available and asks before installing a new version (Settings › Application Updates).

**Phones running 1.3.0 or earlier.** Those builds were signed with the development laptop's Android debug certificate (`60afc201…d167`; archived in `release/archive/1.3.0/`). Android refuses to replace them with a production-signed APK ("App not installed" or a signature conflict). Uninstall NetVoice once, then install 1.4.0. The uninstall deletes the saved username, server address and options, so note them first. This is needed only once (`DECISIONS.md`, D-UPD-02).

Confirm the installed version in NetVoice under Settings › Application Updates, or in Android's App info. Version 1.0.0 (versionCode 3 or lower) used TCP 5000, and apps before 1.2.0 lack invitation controls.

Updates need internet (Wi-Fi with internet or mobile data); the LAN used for voice may stay offline. No firewall or router change is needed for updates: phones make ordinary outgoing HTTPS requests to GitHub.

On first connection the app asks for **Microphone** (required to talk) and, on Android 17, **local network access** (required to reach the laptop). Enable **Background Listening** in the connect or channels screen for hands-free reception. On Android 13 or later, allow **Notifications** to use the status and invitation actions outside the app.

### Rollback

The server keeps its working state in memory. To roll back on an authorized host, restore the previously deployed server files or container image, then restart and verify the reported version and both ports. Git commit `e3848f2` contains server 1.2.3 and APK 1.2.2. Android cannot downgrade in place: correct a faulty app release by publishing a newer version with a higher versionCode, signed with the same production key. Release rollback and key recovery are described in `RELEASE.md`.

## 4. Troubleshooting

| Symptom | Check |
|---|---|
| "Waiting for Wi-Fi with an IPv4 address" | Check that the phone has joined the intended Wi-Fi and received a usable IPv4 address |
| "Connection refused" | Confirm the IP in the server console and that NetVoice is listening on TCP 6000 |
| "No response from …" | Confirm the latest server IP, Wi-Fi connection, and permitted path to the laptop. A timeout alone cannot identify the cause |
| "Local network access was denied" | Check the app's permission in Settings › Apps › NetVoice › Permissions |
| Control is connected, but there is no voice reply | Confirm that the server is listening on the advertised UDP port (default 6001) and that UDP can travel in both directions on the same path |
| No background notification controls | Check NetVoice notification permission and channels in Android Settings, then open NetVoice to manage the session or invitation |
| "Username already in use" | Choose another name, or wait 15 s after a phone dropped off |
| Audio choppy | Move closer to the router; reduce other heavy Wi-Fi traffic |
| "App not installed" when installing 1.4.0 | The phone still has the debug-signed 1.3.0 or earlier; uninstall it once, then install `netvoice.apk` |
| Update check: "No internet connection" or "secure connection" error | The phone needs Wi-Fi with internet or mobile data; sign in to any captive portal. Voice on the LAN is not affected |

## Diagnostics

- Server statistics are logged every 30 s (`--stats-interval`), including accepted/forwarded audio and rejected packets by reason.
- Phone diagnostics: `adb logcat -s NetVoice:I NetVoiceUdp:W NetVoiceCapture:I` shows connection events and voice counters.
- Wireshark/TShark: display filter `tcp.port == 6000 || udp.port == 6001`. Wireshark registers TCP 6000 as the X11 port, so add Decode As › TCP port 6000 › none/data (TShark: `-d tcp.port==6000,data -d udp.port==6001,data`) to read the NetVoice frames as raw bytes.
