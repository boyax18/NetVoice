# NetVoice user manual

NetVoice turns your Android phone into a walkie-talkie that works over an approved local Wi-Fi network, **without internet or mobile data**.

## Install NetVoice

1. On the phone, open **https://boyax18.github.io/NetVoice/** or scan the NetVoice QR code with the camera.
2. Tap **Download netvoice.apk** and open the downloaded file.
3. If Android asks, allow your browser to **install unknown apps**, then tap **Install**.

Requirements: Android 8.0 or newer. Downloading needs internet once; talking does not.

**If you have NetVoice 1.3.0 or older:** Android cannot update it to 1.4.0 directly. Write down your username and the server IP address, **uninstall NetVoice**, then install it from the website. You only need to do this once; later versions update in place and keep your settings.

After reinstalling from 1.3.0, turn **Background Listening** on again; the uninstall resets it to off.

**NetVoice 1.5.0 encrypts your conversations** and works only with a NetVoice 1.5.0 server. The coordinator updates the server first; then update the app (section 6). An older app connected to an updated server shows "This app version does not match the server version": update the app, and it connects again. Your settings are kept.

## Before you start

- Connect to the Wi-Fi that can reach the NetVoice laptop. A permitted route can also reach a server on another local network.
- Ask the coordinator for the current **server IP address** shown in the laptop's console.
- By default, NetVoice pauses when you leave the app and reconnects when you come back. Enable **Background Listening** if you want to keep hearing the conversation while you use another app or lock the screen.

## 1. Connect

1. Open **NetVoice**.
2. Enter your **Username** (1–24 letters, digits, spaces, `.`, `_` or `-`). Everyone sees this name.
3. Enter the **Server IP address**.
4. Tap **Connect**. Allow **Microphone** access so you can talk. On Android 17, also allow **local network** access.
5. The app shows **Connecting…**, then **Establishing secure connection…**, then **● Secure connection established** once it has checked that the server is the genuine NetVoice server for that address. Your username is sent only after that check. **Encrypted voice link ready** means voice is protected too.

The app remembers your username and server address next time.

If the laptop's IP changes, replace the saved **Server IP address** with the current one from the server console, then tap **Connect** or **Connect now**. During automatic retries, the app shows this form so you can change the IP immediately. **Cancel reconnect** stops the retries.

## 2. Choose who to talk to

After connecting you see two lists:

- **Group channels** — tap a group (for example *General*, *Staff*, *Trainees*) to join it. Everyone in the group hears whoever is speaking.
- **People** — tap a person to request a **private call**. A call to someone marked **Idle · online** starts immediately when your channel is clear. Someone in a group or private call receives an invitation.
  - While the invitation is pending, each person stays in their current conversation. The caller can use **Cancel invitation**. The receiver can use **Accept** or **Decline**. An unanswered invitation expires after 30 s.
  - If the receiver accepts while someone is speaking in an affected session, the app waits for speech to finish. If the switch times out after 60 s, both users stay where they are.
  - When a private call ends or someone switches away, the other person returns to their original group or lobby and sees that the call ended. The user who switches keeps their original return destination for when the new call ends.

You can stay online in the lobby without joining a channel. You still appear in **People** and can start or receive private calls. If you tap **Leave channel** while someone is inviting you, that invitation closes. Their next call can reach you immediately. A red dot means someone is speaking, and an amber dot marks a pending invitation.

You can be in one group or one private call at a time. End your private call before joining a group directly.

## 3. Talk

On the talk screen:

1. **Press and hold** the round button. It turns amber (**WAITING…**) while the server checks the channel, then red (**TALKING**) and the phone vibrates. Speak normally, 10–20 cm from the phone.
2. **Release** the button to stop and listen.

Only one person can talk at a time in a channel. If someone else is talking, the button shows **BUSY** and the screen shows who is speaking; wait for "Channel clear". Each turn is limited (60 s by default).

Incoming voice plays from the loudspeaker. Use the phone's **volume buttons** to adjust it.

## 4. Listen in the background

Turn on **Background Listening** on the Connect or Channels screen. On Android 13 and later, allow notifications to use the controls outside the app. With a working LAN connection, the service can receive live voice with NetVoice minimized, another app open, or the screen locked.

- The ongoing NetVoice notification shows the connection, current group or private call, and whether playback is muted. **Mute** silences playback while keeping the connection. **Unmute** resumes live reception. Use **Open NetVoice** to talk and **Disconnect** to sign out and stop background listening.
- An incoming invitation displays the caller's name and **Accept** and **Decline** where Android permits. Idle receivers connect directly. Exit the app or lock the screen to listen without leaving the microphone active.
- A lost connection ends the current private call. NetVoice can reconnect and rejoin your prior group or lobby when the Wi-Fi and server come back. Android battery restrictions can interrupt reception. A force-stopped or completely powered-off phone cannot receive live voice.

## 5. Leave or disconnect

- **Leave channel** returns you to the lobby, where you stay online. **End private call** restores each person's previous channel or lobby state.
- **◀ Channels** shows the lists. The current channel card means you are still in that channel. Tap **Leave channel** to become idle.
- **Disconnect** signs you out.

## 6. Keep NetVoice up to date

Open **Settings and application updates** on the Connect screen, or tap **⚙** on the Channels screen, to see **Application Updates**:

- **Installed version**, **Latest available** and **Last successful check**.
- **Check for Updates** checks the official NetVoice release page now. It needs Wi-Fi with internet or mobile data; it does not need the NetVoice server.
- **Automatic update notifications** (on by default) checks about every 15 minutes while the phone has internet. Android may delay these checks to save battery, so a notice can arrive later. On Android 13 and later, tap **Allow notifications** if asked.
- When a new version is available, read its notes and tap **Update Now**. NetVoice downloads it (you can keep using the app or tap **Cancel download**) and checks it before installing.
- The first time, Android asks you to **allow installs from NetVoice**. Then Android shows its own install screen; tap **Install** (or **Update**).
- NetVoice never installs while you are talking. If you are connected or in a private call, it asks first, because installing briefly disconnects you. You can also finish your conversation and update later.
- **Remind Me Later** (in the app or on the **NetVoice Update Available** notification) hides that version for one day.

Your username, server address and options are kept during an update. If a check or download fails, the screen explains why (for example no internet, or a file that failed verification and was deleted). NetVoice installs only updates signed by the NetVoice developer; anything else is rejected.

## Messages you may see

| Message | Meaning |
|---|---|
| Establishing secure connection… | NetVoice is setting up encryption and checking the server's identity |
| ● Secure connection established | The server's identity was verified and the connection is encrypted. NetVoice shows this only after every check has passed |
| Server identity verification failed: … | NetVoice could not confirm that this is the genuine NetVoice server for the address you typed, so it sent nothing. Check the server IP address. If the message mentions the date and time, correct the phone's date and time. Otherwise tell the NetVoice administrator; do not keep retrying, and there is no way to skip this check |
| Encryption establishment failed … | A secure connection could not be agreed with the server, so nothing was sent. NetVoice tries again while reconnecting; tell the administrator if it continues |
| Incompatible server version: … | The server is older than your app and does not encrypt. The coordinator must update the server to NetVoice 1.5.0. NetVoice never falls back to an unencrypted connection |
| This app version does not match the server version | Your app is older than the server (for example 1.4.0 with a 1.5.0 server). Update the app (section 6) |
| Connection lost. … Retrying (attempt …) | The connection dropped; the app reconnects securely when the Wi-Fi and server are back |
| Waiting for Wi-Fi with an IPv4 address | Join the intended Wi-Fi. NetVoice resumes its connection attempt when Wi-Fi has an IPv4 address |
| Retrying (attempt …) | The app retries the saved IP. Replace it if the server console shows a different one. On reconnection to the saved IP, the app rejoins your group |
| Voice link connecting… | Control is connected while NetVoice waits for a reply from the server's voice port |
| X is speaking | Wait until the channel is clear |
| Talk time limit reached | Release and press again to continue |
| Microphone permission denied | You can listen but not talk; allow the microphone in Settings |
| X declined the private call / X did not answer | Your invitation ended, and your current session continues |
| You missed a private call invitation from X | An invitation expired after 30 s without an answer |
| X is speaking; try again when they finish | Wait for the current speaker to finish before retrying an immediate call or ending a private session |
| A private call is waiting for the channel to clear | Finish the current transmission. The accepted call switches when the affected floors are free |
| Answer or cancel the current private call invitation first | Only one invitation at a time |
| Private call ended · back in General | The call ended and you returned to your previous group |
| NetVoice is up to date | You have the latest stable version |
| Internet unavailable / No internet connection | Update checks need Wi-Fi with internet or mobile data. Talking on the local Wi-Fi still works |
| Reinstall from the website to get updates | This copy was signed with a different key (for example 1.3.0). Uninstall it and install from the website once |
| Update verification failed | The download did not match the official release and was deleted. Try again later |
| Installation permission required | Allow NetVoice to install apps, then tap **Install update** |

## Privacy notice

From version 1.5.0, NetVoice **encrypts** your voice and its control messages (names, calls, invitations) between your phone and the NetVoice server, and checks the server's identity before sending anything. This protects against other people on the same Wi-Fi listening in or changing what is sent. Keep in mind:

- **It is not end-to-end encryption.** The NetVoice server decrypts voice to pass it on, so whoever runs the server could listen.
- **Usernames are not verified.** Anyone with the app on the network can choose any free name. Recognise colleagues by voice, not only by name.
- **Some information stays visible on the network:** that a phone is using NetVoice, the server's address, and when and for how long someone talks.
- **NetVoice 1.4.0 and earlier are not encrypted.** Update to 1.5.0.

Do not use NetVoice for highly confidential information. NetVoice does not record or store voice messages.

Update checks contact only GitHub (the official NetVoice release page) over HTTPS. They send no username, server address or voice data; GitHub sees the phone's internet address like any website visit.
