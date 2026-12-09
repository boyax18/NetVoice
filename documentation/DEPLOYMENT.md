# Local deployment guide

## What you need

- A Wi-Fi router (2.4 GHz and/or 5 GHz). **It does not need an internet connection.**
- A Windows laptop with Python 3.11 or newer (tested with 3.13.7) connected to that router by Wi-Fi or Ethernet.
- Android phones (Android 8.0 / API 26 or newer) with the NetVoice APK installed.

## 1. Prepare an offline network

1. Power on the router. Leave its WAN/internet port unplugged to prove offline operation.
2. Connect the laptop and every phone to the router's Wi-Fi network.
3. On each phone, turn **mobile data off** (optional but recommended for the offline demonstration). If Android shows "Wi-Fi has no internet access", choose to stay connected.
4. NetVoice binds its sockets to the Wi-Fi network, so a no-internet Wi-Fi still works even if mobile data is on.

### About 2.4 GHz and 5 GHz

NetVoice sends ordinary IP packets. The band is chosen by the router and the phone's Wi-Fi hardware; NetVoice does not generate or control radio frequencies. Phones on the 2.4 GHz band and phones on the 5 GHz band of the same router can talk to each other because the router bridges both bands into one local network. To demonstrate a specific band, connect the phone to that band's SSID and confirm it in the phone's Wi-Fi details. Only claim a band as tested after doing this.

### Interconnected routers

Phones may be on a different subnet from the laptop if the routers route between the subnets and allow TCP 6000 and UDP 6001 to the laptop. Phones behind NAT work as long as they can reach the laptop's address: the server learns each phone's voice endpoint from the phone's own UDP packets. The laptop must not be behind NAT relative to the phones. Cross-router operation has not been physically verified unless `TEST_REPORT.md` says so.

## 2. Start the server

From the NetVoice folder on the laptop:

```powershell
python server\main.py
```

The banner lists the laptop's addresses, for example `Enter one of these laptop addresses in the app: 192.168.1.10, …`. Use the address of the adapter connected to the router (Wi-Fi or Ethernet), not virtual adapters such as WSL, VPN, or `169.254.x.x`. To confirm, run `ipconfig` and read the IPv4 address of that adapter.

Useful options:

| Option | Meaning |
|---|---|
| `--tcp-port 6000` / `--udp-port 6001` | Control and voice ports (these are the defaults; 5000/5001 before 2026-12-09). The app always uses TCP 6000 and learns the UDP port from the server, so change `--tcp-port` only for older 1.0.0 apps (`--tcp-port 5000`) |
| `--groups "General,Faculty,OJT"` | Group channel names (ids 1, 2, 3 … in order) |
| `--floor global` | Only one speaker on the whole server (strict single-channel walkie-talkie) |
| `--max-talk-seconds 60` | Maximum time one person can hold the floor |
| `--verbose` | Debug logging |

Stop the server with **Ctrl+C**. Connected phones show "Reconnecting" and reconnect automatically when the server starts again.

## 3. Windows Firewall

The server must accept inbound TCP 6000 and UDP 6001 (or the ports given with `--tcp-port`/`--udp-port`). When Python first listens, Windows may ask whether to allow it. Allow it **only for the network type you are using** (Private is preferred; mark the router's network as Private in Windows settings).

If phones cannot connect, ask the laptop owner to add narrowly scoped rules rather than disabling the firewall, for example (run as administrator, adjust the program path and subnet):

```powershell
New-NetFirewallRule -DisplayName "NetVoice TCP" -Direction Inbound -Protocol TCP -LocalPort 6000 -Program "C:\Path\To\python.exe" -RemoteAddress LocalSubnet -Action Allow
New-NetFirewallRule -DisplayName "NetVoice UDP" -Direction Inbound -Protocol UDP -LocalPort 6001 -Program "C:\Path\To\python.exe" -RemoteAddress LocalSubnet -Action Allow
```

A rule that only allows `python.exe` on any port already covers 6000/6001. A rule written for the old ports (TCP 5000/UDP 5001, before 2026-12-09) must be updated or replaced; remove rules that are no longer needed.

Never disable Windows Firewall entirely.

## 4. Install the app

The ready-to-install APK is `release/NetVoice.apk` (versionCode 5, versionName 1.2.0: control port TCP 6000 and consent-based private-call invitations). Update **every** phone: 1.0.0 (versionCode 3 or lower) still uses TCP 5000, and apps before 1.2.0 cannot see or answer invitations. Check it against `release/SHA256SUMS.txt` before copying it:

```powershell
Get-FileHash release\NetVoice.apk -Algorithm SHA256
```

Copy `NetVoice.apk` to the phone and open it (allow installation from this source), or with USB/wireless debugging:

```powershell
adb -s <serial> install -r release\NetVoice.apk
```

`-r` updates an existing installation in place and keeps its data. The APK is signed with the development laptop's Android debug certificate (SHA-256 `60afc201…d167`), so it updates builds from that laptop. It cannot update a copy signed with a different key; Android then reports a signature conflict, and the other copy would have to be uninstalled first, which deletes its data. For public distribution, sign with a private release key instead (see `DECISIONS.md`).

On first connection the app asks for **Microphone** (required to talk) and, on Android 17, **local network access** (required to reach the laptop).

## 5. Troubleshooting

| Symptom | Check |
|---|---|
| "Connection refused" | The server is not running, or the wrong IP was entered |
| "No response from …" | Phone and laptop are not on the same network, the IP is wrong, or the firewall blocks TCP 6000 |
| "Local network access was blocked" | Allow the permission in Settings › Apps › NetVoice › Permissions |
| Connected, but "Voice link connecting…" stays | UDP 6001 is blocked by the firewall or router |
| "Username already in use" | Choose another name, or wait 15 s after a phone dropped off |
| Audio choppy | Move closer to the router; reduce other heavy Wi-Fi traffic |

## Diagnostics

- Server statistics are logged every 30 s (`--stats-interval`), including accepted/forwarded audio and rejected packets by reason.
- Phone diagnostics: `adb logcat -s NetVoice:I NetVoiceUdp:W NetVoiceCapture:I` shows connection events and voice counters.
- Wireshark/TShark: display filter `tcp.port == 6000 || udp.port == 6001`. Wireshark registers TCP 6000 as the X11 port, so add Decode As › TCP port 6000 › none/data (TShark: `-d tcp.port==6000,data -d udp.port==6001,data`) to read the NetVoice frames as raw bytes.
